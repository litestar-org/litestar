# pyright: reportUnnecessaryTypeIgnoreComment=false

"""A large part of the tests in this file were adapted from:

https://github.com/encode/starlette/blob/master/tests/test_responses.py And are meant to ensure our compatibility with
their API.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from itertools import cycle
from typing import TYPE_CHECKING

import anyio
import pytest

from litestar import asgi, get
from litestar.background_tasks import BackgroundTask
from litestar.response.streaming import ASGIStreamingResponse
from litestar.testing import create_test_client

if TYPE_CHECKING:
    from litestar.types import Message, Receive, Scope, Send


def test_streaming_response_unknown_size() -> None:
    @get("/")
    async def handler() -> ASGIStreamingResponse:
        return ASGIStreamingResponse(iterator=iter(["hello", "world"]))

    with create_test_client(handler) as client:
        response = client.get("/")

    assert "content-length" not in response.headers


def test_streaming_response_known_size() -> None:
    @get("/")
    async def handler() -> ASGIStreamingResponse:
        return ASGIStreamingResponse(iterator=iter(["hello", "world"]), headers={"content-length": "10"})

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.headers["content-length"] == "10"


def test_streaming_response_headers_from_iterable() -> None:
    response = ASGIStreamingResponse(iterator=iter(["foo"]), headers=[("x-foo", "1"), ("x-foo", "2")])

    assert response.headers.getall("x-foo") == ["1", "2"]


async def test_streaming_response_stops_if_receiving_http_disconnect_with_async_iterator(anyio_backend: str) -> None:
    streamed = 0

    disconnected = anyio.Event()

    async def receive_disconnect() -> dict:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        nonlocal streamed
        if message["type"] == "http.response.body":
            streamed += len(message.get("body", b""))
            # Simulate disconnection after download has started
            if streamed >= 16:
                disconnected.set()

    async def stream_indefinitely() -> AsyncIterator[bytes]:
        while True:
            # Need a sleep for the event loop to switch to another task
            await anyio.sleep(0)
            yield b"chunk "

    response = ASGIStreamingResponse(iterator=stream_indefinitely())

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]
    assert not cancel_scope.cancel_called, "Content streaming should stop itself."


async def test_streaming_response_async_generator_can_clean_up_on_http_disconnect() -> None:
    started = anyio.Event()
    cleaned_up = False

    async def receive_disconnect() -> dict:
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        pass

    async def stream_until_disconnect() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"chunk"
            started.set()
            await anyio.sleep_forever()
        finally:
            await anyio.sleep(0)
            cleaned_up = True

    response = ASGIStreamingResponse(iterator=stream_until_disconnect())

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]

    assert not cancel_scope.cancel_called, "Content streaming should stop itself."
    assert cleaned_up


async def test_streaming_response_closes_async_generator_suspended_at_yield_on_http_disconnect() -> None:
    sending = anyio.Event()
    cleaned_up = False

    async def receive_disconnect() -> dict:
        await sending.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        if message["type"] == "http.response.body":
            sending.set()
            await anyio.sleep_forever()

    async def stream() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"chunk"
        finally:
            await anyio.sleep(0)
            cleaned_up = True

    response = ASGIStreamingResponse(iterator=stream())

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]

    assert not cancel_scope.cancel_called, "Content streaming should stop itself."
    assert cleaned_up


async def test_streaming_response_closes_async_iterable_suspended_at_yield_on_http_disconnect() -> None:
    sending = anyio.Event()
    cleaned_up = False

    async def receive_disconnect() -> dict:
        await sending.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        if message["type"] == "http.response.body":
            sending.set()
            await anyio.sleep_forever()

    class Content:
        async def __aiter__(self) -> AsyncIterator[bytes]:
            nonlocal cleaned_up
            try:
                yield b"chunk"
            finally:
                await anyio.sleep(0.01)
                cleaned_up = True

    response = ASGIStreamingResponse(iterator=Content())

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]

    assert not cancel_scope.cancel_called, "Content streaming should stop itself."
    assert cleaned_up


async def test_streaming_response_raises_error_of_iterator() -> None:
    async def receive() -> dict:
        await anyio.sleep_forever()
        return {}

    async def send(message: "Message") -> None:
        pass

    async def stream() -> AsyncIterator[bytes]:
        yield b"chunk"
        raise ValueError("foo")

    response = ASGIStreamingResponse(iterator=stream())

    with pytest.raises(ValueError, match="foo"):
        await response({}, receive, send)  # type: ignore[arg-type]


async def test_streaming_response_stops_if_async_generator_ignores_cancellation() -> None:
    started = anyio.Event()
    sent: list[bytes] = []

    async def receive_disconnect() -> dict:
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        await anyio.sleep(0)
        if message["type"] == "http.response.body":
            sent.append(message["body"])

    async def stream_ignoring_cancellation() -> AsyncIterator[bytes]:
        yield b"first"
        started.set()
        try:
            await anyio.sleep_forever()
        except asyncio.CancelledError:
            pass
        while True:
            yield b"more"

    response = ASGIStreamingResponse(iterator=stream_ignoring_cancellation())

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]

    assert not cancel_scope.cancel_called, "Content streaming should stop itself."
    assert sent == [b"first"]


async def test_streaming_response_raises_error_of_receive() -> None:
    async def receive() -> dict:
        raise ValueError("foo")

    async def send(message: "Message") -> None:
        pass

    async def stream() -> AsyncIterator[bytes]:
        yield b"chunk"
        await anyio.sleep_forever()

    response = ASGIStreamingResponse(iterator=stream())

    with pytest.raises(ValueError, match="foo"):
        await response({}, receive, send)  # type: ignore[arg-type]


async def test_streaming_response_stops_if_receiving_http_disconnect_with_sync_iterator(anyio_backend: str) -> None:
    streamed = 0

    disconnected = anyio.Event()

    async def receive_disconnect() -> dict:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: "Message") -> None:
        nonlocal streamed
        if message["type"] == "http.response.body":
            streamed += len(message.get("body", b""))
            # Simulate disconnection after download has started
            if streamed >= 16:
                disconnected.set()

    response = ASGIStreamingResponse(iterator=cycle(["1", "2", "3"]))

    with anyio.move_on_after(1) as cancel_scope:
        await response({}, receive_disconnect, send)  # type: ignore[arg-type]
    assert not cancel_scope.cancel_called, "Content streaming should stop itself."


def test_streaming_response() -> None:
    filled_by_bg_task = ""

    @asgi("/")
    async def handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        async def numbers(minimum: int, maximum: int) -> AsyncIterator[str]:
            for i in range(minimum, maximum + 1):
                yield str(i)
                if i != maximum:
                    yield ", "
                await anyio.sleep(0)

        async def numbers_for_cleanup(start: int = 1, stop: int = 5) -> None:
            nonlocal filled_by_bg_task
            async for thing in numbers(start, stop):
                filled_by_bg_task += thing

        cleanup_task = BackgroundTask(numbers_for_cleanup, start=6, stop=9)
        generator = numbers(1, 5)
        response = ASGIStreamingResponse(iterator=generator, media_type="text/plain", background=cleanup_task)
        await response(scope, receive, send)

    assert not filled_by_bg_task
    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.text == "1, 2, 3, 4, 5"
        assert filled_by_bg_task == "6, 7, 8, 9"  # type: ignore[comparison-overlap]


def test_streaming_response_custom_iterator() -> None:
    @asgi("/")
    async def handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        class CustomAsyncIterator:
            def __init__(self) -> None:
                self._called = 0

            def __aiter__(self) -> "CustomAsyncIterator":
                return self

            async def __anext__(self) -> str:
                if self._called == 5:
                    raise StopAsyncIteration()
                self._called += 1
                return str(self._called)

        response = ASGIStreamingResponse(iterator=CustomAsyncIterator(), media_type="text/plain")
        await response(scope, receive, send)

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.text == "12345"


def test_streaming_response_custom_iterable() -> None:
    @asgi("/")
    async def handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        class CustomAsyncIterable:
            async def __aiter__(self) -> AsyncIterator[str]:
                for i in range(5):
                    yield str(i + 1)

        response = ASGIStreamingResponse(iterator=CustomAsyncIterable(), media_type="text/plain")
        await response(scope, receive, send)

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.text == "12345"


def test_sync_streaming_response() -> None:
    @asgi("/")
    async def handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        def numbers(minimum: int, maximum: int) -> Iterator[str]:
            for i in range(minimum, maximum + 1):
                yield str(i)
                if i != maximum:
                    yield ", "

        generator = numbers(1, 5)
        response = ASGIStreamingResponse(iterator=generator, media_type="text/plain")
        await response(scope, receive, send)

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.text == "1, 2, 3, 4, 5"
