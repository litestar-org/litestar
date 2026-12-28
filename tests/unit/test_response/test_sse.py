from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING, Any

import anyio
import pytest
from httpx_sse import ServerSentEvent as HTTPXServerSentEvent
from httpx_sse import aconnect_sse, connect_sse

from litestar import Litestar, get
from litestar.exceptions import ImproperlyConfiguredException
from litestar.response import ServerSentEvent
from litestar.response.sse import ASGIStreamingSSEResponse, ServerSentEventMessage, _ServerSentEventIterator
from litestar.testing import create_async_test_client, create_test_client
from litestar.types import SSEData

if TYPE_CHECKING:
    from litestar.types.asgi_types import HTTPDisconnectEvent, Message


async def test_sse_steaming_response() -> None:
    @get(
        path="/test",
    )
    def handler() -> ServerSentEvent:
        def numbers(minimum: int, maximum: int) -> Iterator[str]:
            for i in range(minimum, maximum + 1):
                yield str(i)

        generator = numbers(1, 5)

        return ServerSentEvent(content=generator, event_id="123", event_type="special", retry_duration=1000)

    async with create_async_test_client(handler) as client:
        async with aconnect_sse(client, "GET", f"{client.base_url}/test") as event_source:
            events = [sse async for sse in event_source.aiter_sse()]
            assert len(events) == 5
            for idx, sse in enumerate(events, start=1):
                assert sse.event == "special"
                assert sse.data == str(idx)
                assert sse.id == "123"
                assert sse.retry == 1000


@pytest.mark.parametrize(
    "input,expected_events",
    [
        ("string", [HTTPXServerSentEvent(event="special", data=str(i), id="123", retry=1000) for i in range(1, 6)]),
        ("bytes", [HTTPXServerSentEvent(event="special", data=str(i), id="123", retry=1000) for i in range(1, 6)]),
        ("integer", [HTTPXServerSentEvent(event="special", data=str(i), id="123", retry=1000) for i in range(1, 6)]),
        ("dict1", [HTTPXServerSentEvent(event="special", data=str(i), id="123", retry=1000) for i in range(1, 6)]),
        (
            "dict2",
            [
                HTTPXServerSentEvent(
                    event=e, data=str(i) if e == "event1" else str(2 * i), id="123", retry=1000 if e == "event1" else 10
                )
                for i in range(1, 6)
                for e in ["event1", "event2"]
            ],
        ),
        ("obj", [HTTPXServerSentEvent(event="special", data=str(i), id="123", retry=1000) for i in range(1, 6)]),
        ("empty", [HTTPXServerSentEvent(event="something-empty", id="123", retry=1000) for i in range(1, 6)]),
        ("comment", [HTTPXServerSentEvent(event="something-with-comment", id="123", retry=1000) for i in range(1, 6)]),
    ],
)
async def test_various_sse_inputs(input: str, expected_events: list[HTTPXServerSentEvent]) -> None:
    @get("/testme")
    async def handler() -> ServerSentEvent:
        async def numbers() -> AsyncIterator[SSEData]:
            for i in range(1, 6):
                await anyio.sleep(0.001)
                if input == "integer":
                    yield i
                elif input == "string":
                    yield str(i)
                elif input == "bytes":
                    yield str(i).encode("utf-8")
                elif input == "dict1":
                    yield {"data": i, "event": "special", "retry": 1000}
                elif input == "dict2":
                    yield {"data": i, "event": "event1", "retry": 1000}
                    yield {"data": 2 * i, "event": "event2", "retry": 10}
                elif input == "obj":
                    yield ServerSentEventMessage(data=i, event="special", retry=1000)
                elif input == "empty":
                    yield ServerSentEventMessage(event="something-empty", retry=1000)
                elif input == "comment":
                    yield ServerSentEventMessage(event="something-with-comment", retry=1000, comment="some comment")

        return ServerSentEvent(numbers(), event_type="special", event_id="123", retry_duration=1000)

    async with create_async_test_client(handler) as client:
        async with aconnect_sse(client, "GET", f"{client.base_url}/testme") as event_source:
            events = [sse async for sse in event_source.aiter_sse()]
            assert len(events) == len(expected_events)
            for i in range(len(expected_events)):
                assert events[i].event == expected_events[i].event
                assert events[i].data == expected_events[i].data
                assert events[i].id == expected_events[i].id
                assert events[i].retry == expected_events[i].retry


def test_sse_streaming_response_sync_client() -> None:
    @get("/test")
    def handler() -> ServerSentEvent:
        return ServerSentEvent(content=["1", "2", "3"], event_id="123", event_type="special", retry_duration=1000)

    with create_test_client(handler) as client, connect_sse(client, "GET", f"{client.base_url}/test") as event_source:
        events = list(event_source.iter_sse())

    assert [(e.event, e.data, e.id, e.retry) for e in events] == [("special", str(i), "123", 1000) for i in range(1, 4)]


def test_invalid_content_type_raises() -> None:
    with pytest.raises(ImproperlyConfiguredException):
        ServerSentEvent(content=object())  # type: ignore[arg-type]


async def test_sse_without_ping_interval_works_unchanged() -> None:
    """Regression test: SSE without ping_interval behaves exactly as before."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            for i in range(3):
                yield str(i)

        return ServerSentEvent(gen())

    async with create_async_test_client(handler) as client:
        async with aconnect_sse(client, "GET", f"{client.base_url}/test") as event_source:
            events = [sse async for sse in event_source.aiter_sse()]
            assert len(events) == 3
            for idx, sse in enumerate(events):
                assert sse.data == str(idx)


async def test_sse_ping_interval_sends_keepalive_comments() -> None:
    """SSE with ping_interval sends keepalive comments during idle periods."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            await anyio.sleep(0.35)
            yield "done"

        return ServerSentEvent(gen(), ping_interval=0.1)

    async with create_async_test_client(handler) as client:
        response = await client.get("/test")
        body = response.content.decode()
        # Should contain at least one ping comment
        assert ": ping\r\n\r\n" in body
        # Should also contain the actual data
        assert "data: done" in body


async def test_sse_ping_uses_comments_not_events() -> None:
    """Pings must be SSE comments (start with ':'), not 'event: ping'."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            await anyio.sleep(0.25)
            yield "data"

        return ServerSentEvent(gen(), ping_interval=0.1)

    async with create_async_test_client(handler) as client:
        response = await client.get("/test")
        body = response.content.decode()
        assert ": ping\r\n" in body
        assert "event: ping" not in body


async def test_sse_ping_stops_when_stream_ends() -> None:
    """Ping task should stop cleanly when the stream ends without task leaks."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            yield "hello"
            yield "world"

        return ServerSentEvent(gen(), ping_interval=0.1)

    async with create_async_test_client(handler) as client:
        async with aconnect_sse(client, "GET", f"{client.base_url}/test") as event_source:
            events = [sse async for sse in event_source.aiter_sse()]
            assert len(events) == 2
            assert events[0].data == "hello"
            assert events[1].data == "world"


async def test_sse_concurrent_ping_and_data() -> None:
    """Rapid data emission with short ping interval should not corrupt the response."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            for i in range(20):
                await anyio.sleep(0.02)
                yield str(i)

        return ServerSentEvent(gen(), ping_interval=0.05)

    async with create_async_test_client(handler) as client:
        response = await client.get("/test")
        body = response.content.decode()
        # All 20 data events should be present
        for i in range(20):
            assert f"data: {i}\r\n" in body


def test_sse_ping_interval_rejects_zero() -> None:
    """ping_interval=0 should raise ImproperlyConfiguredException."""

    async def gen() -> AsyncIterator[str]:
        yield "data"

    with pytest.raises(ImproperlyConfiguredException, match="ping_interval must be a positive number"):
        ServerSentEvent(gen(), ping_interval=0)


def test_sse_ping_interval_rejects_negative() -> None:
    """ping_interval=-1 should raise ImproperlyConfiguredException."""

    async def gen() -> AsyncIterator[str]:
        yield "data"

    with pytest.raises(ImproperlyConfiguredException, match="ping_interval must be a positive number"):
        ServerSentEvent(gen(), ping_interval=-1)


async def test_sse_ping_with_empty_generator() -> None:
    """Ping task shuts down cleanly when generator yields nothing."""

    async def empty_gen() -> AsyncIterator[str]:
        return
        yield  # make it an async generator

    @get("/test")
    async def handler() -> ServerSentEvent:
        return ServerSentEvent(empty_gen(), ping_interval=1)

    async with create_async_test_client(handler) as client:
        response = await client.get("/test")
        assert response.status_code == 200


async def test_sse_large_ping_interval_no_pings_sent() -> None:
    """With a very large ping_interval, no pings should be sent for a short-lived stream."""

    @get("/test")
    async def handler() -> ServerSentEvent:
        async def gen() -> AsyncIterator[str]:
            yield "data1"
            yield "data2"

        return ServerSentEvent(gen(), ping_interval=99999)

    async with create_async_test_client(handler) as client:
        response = await client.get("/test")
        assert response.status_code == 200
        assert b": ping" not in response.content
        assert b"data: data1" in response.content
        assert b"data: data2" in response.content


async def test_sse_ping_with_str_chunks() -> None:
    """ASGIStreamingSSEResponse handles str chunks correctly when ping is enabled."""

    async def str_iterator() -> AsyncIterator[str]:
        yield "hello"
        yield "world"

    response = ASGIStreamingSSEResponse(
        iterator=str_iterator(),
        ping_interval=0.1,
        media_type="text/event-stream",
        status_code=200,
    )

    received: list[bytes] = []

    async def mock_send(message: Message) -> None:
        if message.get("type") == "http.response.body":
            body = message.get("body", b"")
            received.append(body if isinstance(body, bytes) else b"")

    async def mock_receive() -> HTTPDisconnectEvent:
        await anyio.sleep(10)
        return {"type": "http.disconnect"}

    await response.send_body(mock_send, mock_receive)

    body = b"".join(received).decode()
    assert "hello" in body
    assert "world" in body


async def test_sse_send_raises_without_ping_interval() -> None:
    """_send requires a lock (and therefore ping_interval); RuntimeError if missing."""

    async def empty() -> AsyncIterator[str]:
        return
        yield

    response = ASGIStreamingSSEResponse(
        iterator=empty(),
        media_type="text/event-stream",
        status_code=200,
    )

    async def mock_send(message: Message) -> None:
        pass

    with pytest.raises(RuntimeError, match="_send called without a send lock"):
        await response._send(mock_send, b"data")


async def test_sse_ping_raises_without_ping_interval() -> None:
    """_ping requires ping_interval; RuntimeError if called without one."""

    async def empty() -> AsyncIterator[str]:
        return
        yield

    response = ASGIStreamingSSEResponse(
        iterator=empty(),
        media_type="text/event-stream",
        status_code=200,
    )

    async def mock_send(message: Message) -> None:
        pass

    with pytest.raises(RuntimeError, match="_ping called without a ping interval"):
        await response._ping(mock_send, anyio.Event())


async def test_sse_send_body_delegates_to_parent_without_ping() -> None:
    """Without ping_interval, send_body falls through to the parent (no lock, no task group)."""

    async def gen() -> AsyncIterator[str]:
        yield "chunk1"
        yield "chunk2"

    response = ASGIStreamingSSEResponse(
        iterator=gen(),
        media_type="text/event-stream",
        status_code=200,
    )

    received: list[bytes] = []

    async def mock_send(message: Message) -> None:
        if message.get("type") == "http.response.body":
            body = message.get("body", b"")
            received.append(body if isinstance(body, bytes) else b"")

    async def mock_receive() -> HTTPDisconnectEvent:
        await anyio.sleep(10)
        return {"type": "http.disconnect"}

    await response.send_body(mock_send, mock_receive)

    body = b"".join(received).decode()
    assert "chunk1" in body
    assert "chunk2" in body
    assert ": ping" not in body


@pytest.mark.parametrize("ping_interval", [None, 0.01])
async def test_sse_generator_can_clean_up_on_http_disconnect(ping_interval: float | None) -> None:
    started = anyio.Event()
    cleaned_up = False

    async def receive() -> Any:
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        pass

    async def gen() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"data: foo\r\n\r\n"
            started.set()
            await anyio.sleep_forever()
        finally:
            await anyio.sleep(0)
            cleaned_up = True

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=ping_interval)

    with anyio.move_on_after(1) as cancel_scope:
        await response.send_body(send, receive)

    assert not cancel_scope.cancel_called
    assert cleaned_up


@pytest.mark.parametrize("ping_interval", [None, 10])
@pytest.mark.parametrize("as_iterable", [False, True])
async def test_sse_closes_generator_suspended_at_yield_on_http_disconnect(
    ping_interval: float | None, as_iterable: bool
) -> None:
    sending = anyio.Event()
    cleaned_up = False

    async def receive() -> Any:
        await sending.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        if message["type"] == "http.response.body":
            sending.set()
            await anyio.sleep_forever()

    async def gen() -> AsyncIterator[str]:
        nonlocal cleaned_up
        try:
            yield "foo"
        finally:
            await anyio.sleep(0.01)
            cleaned_up = True

    class Content:
        def __aiter__(self) -> AsyncIterator[str]:
            return gen()

    @get("/")
    async def handler() -> ServerSentEvent:
        return ServerSentEvent(Content() if as_iterable else gen(), ping_interval=ping_interval)

    app = Litestar([handler])
    scope = {"type": "http", "method": "GET", "path": "/", "raw_path": b"/", "query_string": b"", "headers": []}

    async with app.lifespan():
        with anyio.move_on_after(1) as cancel_scope:
            await app(scope, receive, send)  # type: ignore[arg-type]

    assert not cancel_scope.cancel_called
    assert cleaned_up


async def test_sse_with_ping_stops_pinging_before_generator_cleanup() -> None:
    started = anyio.Event()
    sent_during_cleanup: list[Any] = []
    cleaning_up = False

    async def receive() -> Any:
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        if cleaning_up:
            sent_during_cleanup.append(message)

    async def gen() -> AsyncIterator[bytes]:
        nonlocal cleaning_up
        try:
            yield b"data: foo\r\n\r\n"
            started.set()
            await anyio.sleep_forever()
        finally:
            cleaning_up = True
            await anyio.sleep(0.05)

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=0.01)
    await response.send_body(send, receive)

    assert sent_during_cleanup == []


async def test_sse_with_ping_raises_error_of_generator() -> None:
    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        pass

    async def gen() -> AsyncIterator[bytes]:
        yield b"data: foo\r\n\r\n"
        raise ValueError("foo")

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=1)

    with pytest.raises(ValueError, match="foo"):
        await response.send_body(send, receive)


async def test_sse_with_ping_stops_if_generator_ignores_cancellation() -> None:
    started = anyio.Event()
    sent: list[bytes] = []

    async def receive() -> Any:
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        await anyio.sleep(0)
        sent.append(message["body"])

    async def gen() -> AsyncIterator[bytes]:
        yield b"first"
        started.set()
        try:
            await anyio.sleep_forever()
        except asyncio.CancelledError:
            pass
        while True:
            yield b"more"

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=10)

    with anyio.move_on_after(1) as cancel_scope:
        await response.send_body(send, receive)

    assert not cancel_scope.cancel_called
    assert sent == [b"first"]


@pytest.mark.parametrize("as_iterable", [False, True])
async def test_sse_with_ping_closes_generator_suspended_at_yield_on_http_disconnect(as_iterable: bool) -> None:
    sending = anyio.Event()
    cleaned_up = False

    async def receive() -> Any:
        await sending.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sending.set()
        await anyio.sleep_forever()

    async def gen() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"first"
        finally:
            await anyio.sleep(0.01)
            cleaned_up = True

    class Content:
        def __aiter__(self) -> AsyncIterator[bytes]:
            return gen()

    response = ASGIStreamingSSEResponse(iterator=Content() if as_iterable else gen(), ping_interval=10)

    with anyio.move_on_after(1) as cancel_scope:
        await response.send_body(send, receive)

    assert not cancel_scope.cancel_called
    assert cleaned_up


async def test_sse_with_ping_stops_and_raises_if_ping_fails() -> None:
    cleaned_up = False

    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        if message["body"] == b": ping\r\n\r\n":
            raise OSError("connection lost")

    async def gen() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"first"
            await anyio.sleep_forever()
        finally:
            await anyio.sleep(0)
            cleaned_up = True

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=0.01)

    with anyio.fail_after(1), pytest.raises(OSError, match="connection lost"):
        await response.send_body(send, receive)

    assert cleaned_up


async def test_sse_with_ping_raises_if_ping_fails_and_generator_ignores_cancellation() -> None:
    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        if message["body"] == b": ping\r\n\r\n":
            raise OSError("connection lost")

    async def gen() -> AsyncIterator[bytes]:
        yield b"first"
        try:
            await anyio.sleep_forever()
        except asyncio.CancelledError:
            return

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=0.01)

    with anyio.fail_after(1), pytest.raises(OSError, match="connection lost"):
        await response.send_body(send, receive)


async def test_sse_iterator_aclose_closes_content() -> None:
    cleaned_up = False

    async def gen() -> AsyncIterator[str]:
        nonlocal cleaned_up
        try:
            yield "foo"
        finally:
            cleaned_up = True

    iterator = _ServerSentEventIterator(gen())
    await iterator.__anext__()
    await iterator.aclose()

    assert cleaned_up


@pytest.mark.parametrize("ping_interval", [None, 10])
async def test_sse_closes_async_iterator_content_once(ping_interval: float | None) -> None:
    closes = 0

    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        pass

    class Content:
        def __init__(self) -> None:
            self.items = iter(["foo", "bar"])

        def __aiter__(self) -> Content:
            return self

        async def __anext__(self) -> str:
            try:
                return next(self.items)
            except StopIteration:
                raise StopAsyncIteration from None

        async def aclose(self) -> None:
            nonlocal closes
            closes += 1

    response = ASGIStreamingSSEResponse(iterator=_ServerSentEventIterator(Content()), ping_interval=ping_interval)
    await response.send_body(send, receive)

    assert closes == 1


async def test_sse_with_ping_stops_pinging_if_aiter_raises() -> None:
    sent: list[Any] = []

    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        sent.append(message)

    class Content:
        def __aiter__(self) -> AsyncIterator[bytes]:
            raise RuntimeError("foo")

    response = ASGIStreamingSSEResponse(iterator=Content(), ping_interval=0.001)

    with pytest.raises(RuntimeError, match="foo"):
        await response.send_body(send, receive)
    await anyio.sleep(0.02)

    assert sent == []


async def test_sse_with_ping_failing_while_stream_fails_does_not_cancel_cleanup() -> None:
    loop = asyncio.get_running_loop()
    ping_sent: asyncio.Future[None] = loop.create_future()
    chunk_ready: asyncio.Future[None] = loop.create_future()
    cleaned_up = False

    async def receive() -> Any:
        await anyio.sleep_forever()

    async def send(message: Any) -> None:
        await ping_sent

    async def gen() -> AsyncIterator[Any]:
        nonlocal cleaned_up
        try:
            await chunk_ready
            yield 1
        finally:
            await anyio.sleep(0.01)
            cleaned_up = True

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=0.001)
    task = asyncio.create_task(response.send_body(send, receive))
    await anyio.sleep(0.01)
    ping_sent.set_exception(OSError("connection lost"))
    chunk_ready.set_result(None)

    with anyio.fail_after(1), pytest.raises(AttributeError):
        await task

    assert cleaned_up


async def test_sse_with_ping_disconnect_after_ping_failure_does_not_cancel_cleanup() -> None:
    disconnected = anyio.Event()
    cleaned_up = False

    async def receive() -> Any:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        if message["body"] == b": ping\r\n\r\n":
            asyncio.get_running_loop().call_later(0.01, disconnected.set)
            raise OSError("connection lost")

    async def gen() -> AsyncIterator[bytes]:
        nonlocal cleaned_up
        try:
            yield b"first"
            await anyio.sleep_forever()
        finally:
            await anyio.sleep(0.05)
            cleaned_up = True

    response = ASGIStreamingSSEResponse(iterator=gen(), ping_interval=0.01)

    with anyio.fail_after(1), pytest.raises(OSError, match="connection lost"):
        await response.send_body(send, receive)

    assert cleaned_up
