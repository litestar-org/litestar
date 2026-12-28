# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Iterable
from secrets import token_hex
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from _pytest.fixtures import FixtureRequest
from pytest_mock import MockerFixture

from litestar import Litestar, WebSocket, get
from litestar.channels import ChannelsBackend, ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar.channels.subscriber import BacklogStrategy
from litestar.di import NamedDependency, TypeDependency
from litestar.exceptions import ImproperlyConfiguredException, LitestarException
from litestar.testing import AsyncTestClient, TestClient, create_test_client
from litestar.types.asgi_types import WebSocketMode
from tests.unit.test_channels.util import get_from_stream, wait_until


@pytest.fixture(
    params=[
        pytest.param("redis_pub_sub_backend", id="redis:pubsub", marks=pytest.mark.xdist_group("redis")),
        pytest.param("redis_stream_backend", id="redis:stream", marks=pytest.mark.xdist_group("redis")),
        pytest.param("postgres_asyncpg_backend", id="postgres:asyncpg", marks=pytest.mark.xdist_group("postgres")),
        pytest.param("postgres_psycopg_backend", id="postgres:psycopg", marks=pytest.mark.xdist_group("postgres")),
        pytest.param("memory_backend", id="memory"),
    ]
)
def channels_backend(request: FixtureRequest) -> ChannelsBackend:
    return cast(ChannelsBackend, request.getfixturevalue(request.param))


@pytest.fixture(
    params=[
        pytest.param(
            "redis_stream_backend_with_history", id="redis:stream+history", marks=pytest.mark.xdist_group("redis")
        ),
        pytest.param("memory_backend_with_history", id="memory+history"),
    ]
)
def channels_backend_with_history(request: FixtureRequest) -> ChannelsBackend:
    return cast(ChannelsBackend, request.getfixturevalue(request.param))


def test_channels_no_channels_arbitrary_not_allowed_raises(memory_backend: MemoryChannelsBackend) -> None:
    with pytest.raises(ImproperlyConfiguredException):
        ChannelsPlugin(backend=memory_backend)


def test_broadcast_not_initialized_raises(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    with pytest.raises(RuntimeError):
        plugin.publish("foo", "bar")


def test_plugin_dependency(mock: MagicMock, memory_backend: MemoryChannelsBackend) -> None:
    @get()
    def handler(channels: NamedDependency[ChannelsPlugin]) -> None:
        mock(channels)

    channels_plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)

    with create_test_client(handler, plugins=[channels_plugin]) as client:
        res = client.get("/")
        assert res.status_code == 200

    assert mock.call_count == 1
    assert mock.call_args[0][0] is channels_plugin


def test_plugin_dependency_by_type(memory_backend: MemoryChannelsBackend) -> None:
    channels_plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)

    @get()
    async def handler(plugin: TypeDependency[ChannelsPlugin]) -> bool:
        return plugin is channels_plugin

    with create_test_client(handler, plugins=[channels_plugin]) as client:
        assert client.get("/").json() is True


def test_plugin_dependency_signature_namespace(memory_backend: MemoryChannelsBackend) -> None:
    channels_plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    app = Litestar(plugins=[channels_plugin])
    assert app.signature_namespace["ChannelsPlugin"] is ChannelsPlugin


@pytest.mark.flaky(reruns=5)
async def test_pub_sub_wait_published(channels_backend: ChannelsBackend) -> None:
    async with ChannelsPlugin(backend=channels_backend, channels=["something"]) as plugin:
        subscriber = await plugin.subscribe("something")
        await plugin.wait_published(b"foo", "something")

        res = await get_from_stream(subscriber, 1)

    assert res == [b"foo"]


@pytest.mark.flaky(reruns=10)
@pytest.mark.parametrize("channel", ["something", ["something"]])
async def test_pub_sub_non_blocking(channels_backend: ChannelsBackend, channel: str | list[str]) -> None:
    async with ChannelsPlugin(backend=channels_backend, channels=["something"]) as plugin:
        subscriber = await plugin.subscribe(channel)
        plugin.publish(b"foo", channel)

        await asyncio.sleep(0.1)  # give the worker time to process things

        res = await get_from_stream(subscriber, 1)

    assert res == [b"foo"]


@pytest.mark.flaky(reruns=10)
async def test_pub_sub_run_in_background(channels_backend: ChannelsBackend, async_mock: AsyncMock) -> None:
    async with ChannelsPlugin(backend=channels_backend, channels=["something"]) as plugin:
        subscriber = await plugin.subscribe("something")
        async with subscriber.run_in_background(async_mock):
            plugin.publish(b"foo", "something")
            await asyncio.sleep(0.1)

    assert async_mock.call_count == 1


@pytest.mark.flaky(reruns=5)
@pytest.mark.parametrize("socket_send_mode", ["text", "binary"])
@pytest.mark.parametrize("handler_base_path", [None, "/ws"])
def test_create_ws_route_handlers(
    channels_backend: ChannelsBackend, handler_base_path: str | None, socket_send_mode: WebSocketMode
) -> None:
    channels_plugin = ChannelsPlugin(
        backend=channels_backend,
        create_ws_route_handlers=True,
        channels=["something"],
        ws_handler_base_path=handler_base_path or "/",
        ws_send_mode=socket_send_mode,
    )
    app = Litestar(plugins=[channels_plugin])

    with TestClient(app) as client, client.websocket_connect(f"{handler_base_path or ''}/something") as ws:
        channels_plugin.publish(["foo"], "something")
        assert ws.receive_json(mode=socket_send_mode, timeout=2) == ["foo"]


@pytest.mark.flaky(reruns=5)
async def test_ws_route_handlers_receive_arbitrary_message(channels_backend: ChannelsBackend) -> None:
    """The websocket handlers await `WebSocket.receive()` to detect disconnection and stop the subscription.

    This test ensures that the subscription is only stopped in the case of receiving a `websocket.disconnect` message.
    """
    channels_plugin = ChannelsPlugin(
        backend=channels_backend,
        create_ws_route_handlers=True,
        channels=["something"],
    )
    app = Litestar(plugins=[channels_plugin])

    with TestClient(app) as client, client.websocket_connect("/something") as ws:
        channels_plugin.publish(["foo"], "something")
        # send some arbitrary message
        ws.send("bar")
        # the subscription should still be alive
        assert ws.receive_json(timeout=2) == ["foo"]


def test_ws_route_handler_skips_event_that_is_not_text(
    memory_backend: MemoryChannelsBackend, caplog: pytest.LogCaptureFixture
) -> None:
    channels_plugin = ChannelsPlugin(backend=memory_backend, create_ws_route_handlers=True, channels=["something"])
    app = Litestar(plugins=[channels_plugin])

    with TestClient(app) as client, client.websocket_connect("/something") as ws:
        channels_plugin.publish(b"\xff", "something")
        channels_plugin.publish(b"not text \xff\xfe", "something")
        channels_plugin.publish("foo", "something")

        assert ws.receive_text(timeout=2) == "foo"

    assert "it cannot be sent as text" in caplog.text


async def test_ws_handler_does_not_skip_event_on_unrelated_decode_error(
    memory_backend: MemoryChannelsBackend, caplog: pytest.LogCaptureFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])

    class FailingSocket:
        async def accept(self) -> None:
            pass

        async def send_text(self, data: bytes) -> None:
            raise UnicodeDecodeError("utf-8", b"other", 0, 1, "invalid start byte")

        async def receive(self) -> dict[str, str]:
            await plugin.wait_published(b"bar", "foo")
            await asyncio.sleep(0.01)
            return {"type": "websocket.disconnect"}

    async with plugin:
        await plugin._ws_handler_func(channel_name="foo", socket=cast(WebSocket, FailingSocket()))

    assert "it cannot be sent as text" not in caplog.text
    assert "Error while sending event to subscriber" in caplog.text


def test_ws_route_handler_sends_bytes(memory_backend: MemoryChannelsBackend) -> None:
    channels_plugin = ChannelsPlugin(
        backend=memory_backend, create_ws_route_handlers=True, channels=["something"], ws_send_mode="binary"
    )
    app = Litestar(plugins=[channels_plugin])

    with TestClient(app) as client, client.websocket_connect("/something") as ws:
        channels_plugin.publish(b"\xff", "something")

        assert ws.receive_bytes(timeout=2) == b"\xff"


@pytest.mark.flaky(reruns=5)
async def test_create_ws_route_handlers_arbitrary_channels_allowed(channels_backend: ChannelsBackend) -> None:
    channels_plugin = ChannelsPlugin(
        backend=channels_backend,
        arbitrary_channels_allowed=True,
        create_ws_route_handlers=True,
        ws_handler_base_path="/ws",
    )

    app = Litestar(plugins=[channels_plugin])

    async with AsyncTestClient(app) as client:
        async with await client.websocket_connect("/ws/foo") as ws:
            await asyncio.sleep(0.1)
            await channels_plugin.wait_published("something", "foo")
            assert await ws.receive_text(timeout=2) == "something"

        async with await client.websocket_connect("/ws/bar") as ws:
            await asyncio.sleep(0.1)

            await channels_plugin.wait_published("something else", "bar")
            assert await ws.receive_text(timeout=2) == "something else"


@pytest.mark.parametrize("arbitrary_channels_allowed", [True, False])
@pytest.mark.parametrize("channels", ["foo", ["foo", "bar"]])
async def test_subscribe(
    async_mock: AsyncMock,
    memory_backend: MemoryChannelsBackend,
    channels: str | list[str],
    arbitrary_channels_allowed: bool,
) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend,
        channels=None if arbitrary_channels_allowed else ["foo", "bar"],
        arbitrary_channels_allowed=arbitrary_channels_allowed,
    )
    memory_backend.subscribe = async_mock  # type: ignore[method-assign]

    subscriber = await plugin.subscribe(channels)

    if isinstance(channels, str):
        channels = [channels]

    for channel in channels:
        assert subscriber in plugin._channels[channel]

    async_mock.assert_called_once_with(set(channels))


@pytest.mark.parametrize("arbitrary_channels_allowed", [True, False])
@pytest.mark.parametrize("channels", ["foo", ["foo", "bar"]])
async def test_start_subscription(
    async_mock: AsyncMock,
    memory_backend: MemoryChannelsBackend,
    channels: str | list[str],
    arbitrary_channels_allowed: bool,
) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend,
        channels=None if arbitrary_channels_allowed else ["foo", "bar"],
        arbitrary_channels_allowed=arbitrary_channels_allowed,
    )
    memory_backend.subscribe = async_mock  # type: ignore[method-assign]

    async with plugin.start_subscription(channels) as subscriber:
        if isinstance(channels, str):
            channels = [channels]

        for channel in channels:
            assert subscriber in plugin._channels[channel]

        async_mock.assert_called_once_with(set(channels))

    assert subscriber not in plugin._channels.get("foo", [])
    assert subscriber not in plugin._channels.get("bar", [])


@pytest.mark.parametrize("history", [1, 2])
@pytest.mark.parametrize("channels", [["foo"], ["foo", "bar"]])
async def test_subscribe_with_history(
    async_mock: AsyncMock, memory_backend_with_history: MemoryChannelsBackend, channels: list[str], history: int
) -> None:
    async with ChannelsPlugin(backend=memory_backend_with_history, channels=channels) as plugin:
        expected_messages = set()

        for channel in channels:
            messages = await _populate_channels_backend(
                message_count=4, backend=memory_backend_with_history, channel=channel
            )
            expected_messages.update(messages[-history:])

        subscriber = await plugin.subscribe(channels, history=history)

        assert set(await get_from_stream(subscriber, history * len(channels))) == expected_messages


@pytest.mark.flaky(reruns=5)
@pytest.mark.parametrize("history", [1, 2])
@pytest.mark.parametrize("channels", [["foo"], ["foo", "bar"]])
async def test_start_subscription_with_history(
    async_mock: AsyncMock, memory_backend_with_history: MemoryChannelsBackend, channels: list[str], history: int
) -> None:
    async with ChannelsPlugin(backend=memory_backend_with_history, channels=channels) as plugin:
        expected_messages = set()

        for channel in channels:
            messages = await _populate_channels_backend(
                message_count=4, backend=memory_backend_with_history, channel=channel
            )
            expected_messages.update(messages[-history:])

        async with plugin.start_subscription(channels, history=history) as subscriber:
            assert set(await get_from_stream(subscriber, history * len(channels))) == expected_messages


async def test_subscribe_non_existent_channel_raises(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])

    with pytest.raises(LitestarException):
        await plugin.subscribe("bar")


@pytest.mark.parametrize("unsubscribe_all", [False, True])
@pytest.mark.parametrize("channels", ["foo", ["foo", "bar"]])
async def test_unsubscribe(
    async_mock: AsyncMock, memory_backend: MemoryChannelsBackend, channels: str | list[str], unsubscribe_all: bool
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo", "bar"])
    memory_backend.unsubscribe = async_mock  # type: ignore[method-assign]
    subscriber_1 = await plugin.subscribe(channels=channels)
    subscriber_2 = await plugin.subscribe(channels=channels)

    await plugin.unsubscribe(subscriber_1, channels=None if unsubscribe_all else channels)

    if isinstance(channels, str):
        channels = [channels]

    assert async_mock.call_count == 0

    for channel in channels:
        assert channel in plugin._channels
        assert subscriber_1 not in plugin._channels[channel]
        assert subscriber_2 in plugin._channels[channel]


async def test_subscribe_after_unsubscribe(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])
    subscriber = await plugin.subscribe("foo")
    await plugin.unsubscribe(subscriber)

    await plugin.subscribe("foo")


async def test_unsubscribe_last_subscriber_unsubscribes_backend(
    memory_backend: MemoryChannelsBackend, async_mock: AsyncMock
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])
    memory_backend.unsubscribe = async_mock  # type: ignore[method-assign]
    subscriber_1 = await plugin.subscribe(channels="foo")
    subscriber_2 = await plugin.subscribe(channels="foo")

    await plugin.unsubscribe(subscriber=subscriber_1, channels="foo")
    await plugin.unsubscribe(subscriber=subscriber_2, channels="foo")

    assert async_mock.call_count == 1

    assert not plugin._channels.get("foo")


async def test_unsubscribe_last_subscriber_removes_arbitrary_channel(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"], arbitrary_channels_allowed=True)
    subscriber_1 = await plugin.subscribe(channels=["foo", "bar"])
    subscriber_2 = await plugin.subscribe(channels="bar")

    await plugin.unsubscribe(subscriber_1)
    assert plugin._channels == {"foo": set(), "bar": {subscriber_2}}

    await plugin.unsubscribe(subscriber_2, channels="bar")
    assert plugin._channels == {"foo": set()}


async def test_unsubscribe_not_subscribed_channel(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)

    async with plugin.start_subscription("foo") as subscriber:
        await plugin.unsubscribe(subscriber, channels=["foo", "bar"])

    assert plugin._channels == {}


@pytest.mark.parametrize("arbitrary_channels_allowed", [True, False])
async def test_subscribe_backend_error_removes_subscriber(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture, arbitrary_channels_allowed: bool
) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend,
        channels=None if arbitrary_channels_allowed else ["foo"],
        arbitrary_channels_allowed=arbitrary_channels_allowed,
    )
    mock_subscribe = mocker.patch.object(memory_backend, "subscribe", side_effect=[ValueError("backend down"), None])

    with pytest.raises(ValueError, match="backend down"):
        await plugin.subscribe("foo")

    assert not plugin._channels.get("foo")

    await plugin.subscribe("foo")
    assert mock_subscribe.call_count == 2


async def test_subscribe_backend_error_does_not_affect_concurrent_subscriber(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    backend_subscribe = memory_backend.subscribe
    first_call_started = asyncio.Event()
    fail_first_call = asyncio.Event()
    calls = 0

    async def subscribe(channels: Iterable[str]) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_call_started.set()
            await fail_first_call.wait()
            raise ValueError("backend down")
        await backend_subscribe(channels)

    mocker.patch.object(memory_backend, "subscribe", side_effect=subscribe)

    async with plugin:
        failing = asyncio.create_task(plugin.subscribe("foo"))
        await first_call_started.wait()
        subscriber = await plugin.subscribe("foo")
        fail_first_call.set()
        with pytest.raises(ValueError, match="backend down"):
            await failing

        await plugin.wait_published(b"bar", "foo")

        assert await get_from_stream(subscriber, 1) == [b"bar"]
        assert plugin._channels == {"foo": {subscriber}}


async def test_subscribe_backend_error_removes_subscriber_of_channels_iterator(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    mocker.patch.object(memory_backend, "subscribe", side_effect=ValueError("backend down"))

    with pytest.raises(ValueError, match="backend down"):
        await plugin.subscribe(channel for channel in ["foo", "bar"])

    assert plugin._channels == {}


async def test_subscribe_unknown_channel_does_not_subscribe_to_known_channels(
    memory_backend: MemoryChannelsBackend,
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])

    with pytest.raises(LitestarException):
        await plugin.subscribe(["foo", "bar"])

    assert plugin._channels == {"foo": set()}


async def test_subscribe_history_error_removes_subscriber(
    memory_backend_with_history: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend_with_history, arbitrary_channels_allowed=True)
    mocker.patch.object(memory_backend_with_history, "get_history", side_effect=ValueError("backend down"))

    with pytest.raises(ValueError, match="backend down"):
        await plugin.subscribe("foo", history=1)

    assert plugin._channels == {}


async def test_start_subscription_unsubscribes_channels_iterator(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)

    async with plugin.start_subscription(channel for channel in ["foo", "bar"]) as subscriber:
        assert plugin._channels == {"foo": {subscriber}, "bar": {subscriber}}

    assert plugin._channels == {}


async def test_unsubscribe_keeps_backend_subscription_of_channel_subscribed_to_meanwhile(
    memory_backend: MemoryChannelsBackend,
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    send_started = asyncio.Event()

    async def send(data: bytes) -> None:
        send_started.set()
        await asyncio.sleep(0.01)

    async with plugin:
        first = await plugin.subscribe("foo")
        first._start_in_background(send)
        await plugin.wait_published(b"bar", "foo")
        await send_started.wait()

        unsubscribe = asyncio.create_task(plugin.unsubscribe(first))
        await asyncio.sleep(0)
        second = await plugin.subscribe("foo")
        await unsubscribe
        await plugin.wait_published(b"baz", "foo")

        assert await get_from_stream(second, 1) == [b"baz"]


async def test_unsubscribe_does_not_unsubscribe_backend_twice_from_channel_emptied_meanwhile(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    send_started = asyncio.Event()

    async def send(data: bytes) -> None:
        send_started.set()
        await asyncio.sleep(0.01)

    async with plugin:
        first = await plugin.subscribe("foo")
        second = await plugin.subscribe("foo")
        first._start_in_background(send)
        await plugin.wait_published(b"bar", "foo")
        await send_started.wait()
        backend_unsubscribe = mocker.spy(memory_backend, "unsubscribe")

        unsubscribe = asyncio.create_task(plugin.unsubscribe(first))
        await asyncio.sleep(0)
        await plugin.unsubscribe(second)
        await unsubscribe

        backend_unsubscribe.assert_called_once_with({"foo"})


async def test_backend_subscriptions_follow_startup_and_shutdown(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"], arbitrary_channels_allowed=True)
    backend_subscribe = mocker.spy(memory_backend, "subscribe")

    for _ in range(2):
        async with plugin:
            async with plugin.start_subscription(["foo", "bar"]) as subscriber:
                await plugin.wait_published(b"baz", "bar")
                assert await get_from_stream(subscriber, 1) == [b"baz"]

    assert [set(call.args[0]) for call in backend_subscribe.call_args_list] == [{"foo"}, {"bar"}, {"foo"}, {"bar"}]


async def _populate_channels_backend(*, message_count: int, channel: str, backend: ChannelsBackend) -> list[bytes]:
    messages = [f"{channel} - message {i}".encode() for i in range(message_count)]

    for message in messages:
        await backend.publish(message, [channel])
    await backend.publish(b"some other message", [token_hex()])
    return messages


@pytest.mark.parametrize(
    "message_count,handler_send_history,expected_history_count",
    [
        (2, -1, 2),
        (2, 1, 1),
        (2, 2, 2),
        (3, 2, 2),
        (2, 0, 0),
    ],
)
async def test_handler_sends_history(
    memory_backend_with_history: MemoryChannelsBackend,
    message_count: int,
    handler_send_history: int,
    expected_history_count: int,
    mocker: MockerFixture,
) -> None:
    mock_socket_send = mocker.patch("litestar.connection.websocket.WebSocket.send_data")
    plugin = ChannelsPlugin(
        backend=memory_backend_with_history,
        arbitrary_channels_allowed=True,
        ws_handler_send_history=handler_send_history,
        create_ws_route_handlers=True,
    )

    app = Litestar([], plugins=[plugin])
    with TestClient(app) as client:
        await memory_backend_with_history.subscribe(["foo"])
        messages = await _populate_channels_backend(
            message_count=message_count, channel="foo", backend=memory_backend_with_history
        )

        with client.websocket_connect("/foo"):
            pass

    assert mock_socket_send.call_count == expected_history_count
    if expected_history_count:
        expected_messages = messages[-expected_history_count:]
        assert [call.kwargs.get("data") for call in mock_socket_send.call_args_list] == expected_messages


@pytest.mark.parametrize("channels,expected_entry_count", [("foo", 1), (["foo", "bar"], 2)])
async def test_set_subscriber_history(
    channels: str | list[str], memory_backend_with_history: MemoryChannelsBackend, expected_entry_count: int
) -> None:
    async with ChannelsPlugin(backend=memory_backend_with_history, arbitrary_channels_allowed=True) as plugin:
        subscriber = await plugin.subscribe(channels)
        await memory_backend_with_history.publish(b"something", channels if isinstance(channels, list) else [channels])

        await plugin.put_subscriber_history(subscriber, channels)
        await memory_backend_with_history.publish(b"next", channels if isinstance(channels, list) else [channels])

        assert (
            await get_from_stream(subscriber, expected_entry_count * 2)
            == [b"something"] * expected_entry_count + [b"next"] * expected_entry_count
        )


async def test_subscribe_with_history_skips_live_events_in_history(
    channels_backend_with_history: ChannelsBackend, mocker: MockerFixture
) -> None:
    backend = channels_backend_with_history
    async with ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True) as plugin:
        first_subscriber = await plugin.subscribe("foo")
        await backend.publish(b"old", ["foo"])
        assert await get_from_stream(first_subscriber, 1) == [b"old"]
        get_history_with_ids = backend.get_history_with_ids

        async def publish_then_get_history(channel: str, limit: int | None = None) -> list[tuple[Any, bytes]]:
            await backend.publish(b"during", [channel])
            return await get_history_with_ids(channel, limit)

        mocker.patch.object(backend, "get_history_with_ids", side_effect=publish_then_get_history)
        subscriber = await plugin.subscribe("foo", history=10)
        await backend.publish(b"after", ["foo"])

        assert await get_from_stream(subscriber, 3) == [b"old", b"during", b"after"]


async def test_subscribe_with_history_holds_events_received_while_subscribing(
    memory_backend_with_history: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    backend = memory_backend_with_history
    async with ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True) as plugin:
        observer = await plugin.subscribe("foo")
        subscribe = backend.subscribe

        async def publish_then_subscribe(channels: Iterable[str]) -> None:
            await backend.publish(b"during", ["foo"])
            assert await get_from_stream(observer, 1) == [b"during"]
            await subscribe(channels)

        mocker.patch.object(backend, "subscribe", side_effect=publish_then_subscribe)
        subscriber = await plugin.subscribe(["foo", "bar"], history=10)
        await backend.publish(b"after", ["foo"])

        assert await get_from_stream(subscriber, 2) == [b"during", b"after"]


@pytest.mark.parametrize("history_has_ids", [True, False])
async def test_put_subscriber_history_puts_events_received_meanwhile_after_history(
    memory_backend_with_history: MemoryChannelsBackend, mocker: MockerFixture, history_has_ids: bool
) -> None:
    backend = memory_backend_with_history
    async with ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True) as plugin:
        observer = await plugin.subscribe("foo")
        subscriber = await plugin.subscribe("foo")
        await backend.publish(b"old", ["foo"])
        assert await get_from_stream(subscriber, 1) == [b"old"]
        assert await get_from_stream(observer, 1) == [b"old"]
        get_history_with_ids = backend.get_history_with_ids

        async def get_history_then_publish(channel: str, limit: int | None = None) -> list[tuple[Any, bytes]]:
            history: list[tuple[Any, bytes]] = await get_history_with_ids(channel, limit)
            await backend.publish(b"during", [channel])
            assert await get_from_stream(observer, 1) == [b"during"]
            return history if history_has_ids else [(None, data) for _, data in history]

        mocker.patch.object(backend, "get_history_with_ids", side_effect=get_history_then_publish)
        await plugin.put_subscriber_history(subscriber, "foo")

        assert await get_from_stream(subscriber, 2) == [b"old", b"during"]


@pytest.mark.parametrize(
    "backlog_strategy,expected_held,expected_events",
    [
        ("backoff", [b"0", b"1"], [b"old", b"0"]),
        ("dropleft", [b"8", b"9"], [b"8", b"9"]),
    ],
)
async def test_put_subscriber_history_holds_at_most_max_backlog_events(
    memory_backend_with_history: MemoryChannelsBackend,
    mocker: MockerFixture,
    backlog_strategy: BacklogStrategy,
    expected_held: list[bytes],
    expected_events: list[bytes],
) -> None:
    backend = memory_backend_with_history
    plugin = ChannelsPlugin(
        backend=backend,
        arbitrary_channels_allowed=True,
        subscriber_max_backlog=2,
        subscriber_backlog_strategy=backlog_strategy,
    )
    async with plugin:
        observer = await plugin.subscribe("foo")
        subscriber = await plugin.subscribe("foo")
        await backend.publish(b"old", ["foo"])
        assert await get_from_stream(subscriber, 1) == [b"old"]
        assert await get_from_stream(observer, 1) == [b"old"]
        get_history_with_ids = backend.get_history_with_ids
        held: list[bytes] = []

        async def get_history_then_publish(channel: str, limit: int | None = None) -> list[tuple[Any, bytes]]:
            history = await get_history_with_ids(channel, limit)
            for i in range(10):
                await backend.publish(str(i).encode(), [channel])
                assert await get_from_stream(observer, 1) == [str(i).encode()]
            held.extend(payload for _, payload in plugin._held_events[channel][subscriber])
            return history

        mocker.patch.object(backend, "get_history_with_ids", side_effect=get_history_then_publish)
        await plugin.put_subscriber_history(subscriber, "foo")

        assert held == expected_held
        assert await get_from_stream(subscriber, 2) == expected_events


async def test_backend_overriding_methods_without_ids_is_used() -> None:
    class UpperCaseBackend(MemoryChannelsBackend):
        async def stream_events(self) -> AsyncGenerator[tuple[str, Any], None]:
            async for channel, data in super().stream_events():
                yield channel, data.upper()

        async def get_history(self, channel: str, limit: int | None = None) -> list[bytes]:
            return [data.upper() for data in await super().get_history(channel, limit)]

    backend = UpperCaseBackend(history=10)
    async with ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True) as plugin:
        observer = await plugin.subscribe("foo")
        await backend.publish(b"old", ["foo"])
        assert await get_from_stream(observer, 1) == [b"OLD"]
        subscriber = await plugin.subscribe("foo", history=10)
        await backend.publish(b"new", ["foo"])

        assert await get_from_stream(subscriber, 2) == [b"OLD", b"NEW"]


async def test_unsubscribe_forgets_history_state(
    memory_backend_with_history: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    backend = memory_backend_with_history
    async with ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True) as plugin:
        await plugin.subscribe("foo")
        await backend.publish(b"old", ["foo"])
        subscriber = await plugin.subscribe("foo", history=1)
        assert plugin._last_history_ids
        await plugin.unsubscribe(subscriber)

        subscriber = await plugin.subscribe("foo")
        get_history_with_ids = backend.get_history_with_ids

        async def unsubscribe_then_get_history(channel: str, limit: int | None = None) -> list[tuple[Any, bytes]]:
            await plugin.unsubscribe(subscriber, channel)
            return await get_history_with_ids(channel, limit)

        mocker.patch.object(backend, "get_history_with_ids", side_effect=unsubscribe_then_get_history)
        await plugin.put_subscriber_history(subscriber, "foo")

        assert plugin._held_events == {}
        assert plugin._last_history_ids == {}


@pytest.mark.parametrize("backlog_strategy", ["backoff", "dropleft"])
async def test_backlog(memory_backend: MemoryChannelsBackend, backlog_strategy: BacklogStrategy) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend,
        arbitrary_channels_allowed=True,
        subscriber_max_backlog=2,
        subscriber_backlog_strategy=backlog_strategy,
    )
    messages = [b"foo", b"bar", b"baz"]

    async with plugin:
        subscriber = await plugin.subscribe(channels=["something"])
        for message in messages:
            await plugin.wait_published(message, channels=["something"])
        await asyncio.sleep(0.01)

        expected_messages = messages[:-1] if backlog_strategy == "backoff" else messages[1:]

        assert subscriber.qsize == 2
        assert await get_from_stream(subscriber, 2) == expected_messages


async def test_backlog_limited_by_default(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"])

    async with plugin:
        subscriber = await plugin.subscribe("something")
        for _ in range(1001):
            await plugin.wait_published(b"foo", "something")
        await asyncio.sleep(0.01)

        assert subscriber.qsize == 1000


@pytest.mark.parametrize("backlog_strategy", ["backoff", "dropleft"])
async def test_backlog_limit_does_not_drop_events_of_subscriber_keeping_up(
    memory_backend: MemoryChannelsBackend, backlog_strategy: BacklogStrategy, async_mock: AsyncMock
) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend,
        channels=["something"],
        subscriber_max_backlog=10,
        subscriber_backlog_strategy=backlog_strategy,
    )

    async with plugin:
        subscriber = await plugin.subscribe("something")
        async with subscriber.run_in_background(async_mock):
            for i in range(100):
                plugin.publish(str(i), "something")
            await wait_until(lambda: async_mock.call_count == 100)

    assert [call.args[0] for call in async_mock.call_args_list] == [str(i).encode() for i in range(100)]


async def test_backlog_limit_stalled_subscriber_does_not_delay_other_subscribers(
    memory_backend: MemoryChannelsBackend,
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], subscriber_max_backlog=10)
    received: list[bytes] = []

    async def receive(data: bytes) -> None:
        received.append(data)

    async with plugin:
        stalled_subscriber = await plugin.subscribe("something")
        subscriber = await plugin.subscribe("something")
        async with subscriber.run_in_background(receive):
            for i in range(100):
                plugin.publish(str(i), "something")
            await wait_until(lambda: len(received) == 100)

    assert received == [str(i).encode() for i in range(100)]
    assert stalled_subscriber.qsize == 10


@pytest.mark.parametrize("backlog_strategy", ["backoff", "dropleft"])
@pytest.mark.parametrize("history", [30, None])
async def test_history_longer_than_backlog_limit_keeps_newest_entries(
    backlog_strategy: BacklogStrategy, history: int | None
) -> None:
    plugin = ChannelsPlugin(
        backend=MemoryChannelsBackend(history=30),
        arbitrary_channels_allowed=True,
        subscriber_max_backlog=10,
        subscriber_backlog_strategy=backlog_strategy,
    )

    async with plugin:
        for i in range(30):
            await plugin.wait_published(str(i), "something")
        subscriber = await plugin.subscribe("something", history=history)
        if history is None:
            await plugin.put_subscriber_history(subscriber, "something")

        assert subscriber.qsize == 10
        assert await get_from_stream(subscriber, 10) == [str(i).encode() for i in range(20, 30)]


@pytest.mark.parametrize("max_backlog", [None, 0])
async def test_backlog_unlimited(memory_backend: MemoryChannelsBackend, max_backlog: int | None) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], subscriber_max_backlog=max_backlog)

    async with plugin:
        subscriber = await plugin.subscribe("something")
        for _ in range(1001):
            await plugin.wait_published(b"foo", "something")
        await asyncio.sleep(0.01)

        assert subscriber.qsize == 1001


async def test_pub_worker_survives_backend_error(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    publish = memory_backend.publish

    async def failing_publish(data: bytes, channels: list[str]) -> None:
        if data == b"bad":
            raise RuntimeError("boom")
        await publish(data, channels)

    mocker.patch.object(memory_backend, "publish", side_effect=failing_publish)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"])
    await plugin._on_startup()
    subscriber = await plugin.subscribe("something")

    plugin.publish(b"bad", "something")
    plugin.publish(b"good", "something")

    assert await get_from_stream(subscriber, 1) == [b"good"]
    assert "boom" in caplog.text
    await asyncio.wait_for(plugin._on_shutdown(), timeout=1)


async def test_sub_worker_survives_backend_error(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    stream_events = memory_backend.stream_events
    calls = 0

    async def failing_stream_events() -> AsyncGenerator[tuple[str, bytes], None]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        async for event in stream_events():
            yield event

    mocker.patch.object(memory_backend, "stream_events", side_effect=failing_stream_events)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], backend_retry_delay=0)
    await plugin._on_startup()
    subscriber = await plugin.subscribe("something")

    await plugin.wait_published(b"good", "something")

    assert await get_from_stream(subscriber, 1) == [b"good"]
    assert "boom" in caplog.text
    await asyncio.wait_for(plugin._on_shutdown(), timeout=1)


async def test_sub_worker_logs_traceback_of_first_backend_error_only(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    stream_events = memory_backend.stream_events
    calls = 0

    async def failing_stream_events() -> AsyncGenerator[tuple[str, bytes], None]:
        nonlocal calls
        calls += 1
        if calls <= 3:
            raise RuntimeError("boom")
        async for event in stream_events():
            yield event

    mocker.patch.object(memory_backend, "stream_events", side_effect=failing_stream_events)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], backend_retry_delay=0)

    async with plugin:
        subscriber = await plugin.subscribe("something")
        await plugin.wait_published(b"good", "something")
        assert await get_from_stream(subscriber, 1) == [b"good"]

    records = [record for record in caplog.records if "Error while receiving events" in record.message]
    assert [record.exc_info is not None for record in records] == [True, False, False]


async def test_sub_worker_logs_traceback_of_a_different_backend_error(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
) -> None:
    stream_events = memory_backend.stream_events
    errors: list[Exception] = [RuntimeError("boom"), RuntimeError("boom"), ValueError("bang")]

    async def failing_stream_events() -> AsyncGenerator[tuple[str, bytes], None]:
        if errors:
            raise errors.pop(0)
        async for event in stream_events():
            yield event

    mocker.patch.object(memory_backend, "stream_events", side_effect=failing_stream_events)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], backend_retry_delay=0)

    async with plugin:
        subscriber = await plugin.subscribe("something")
        await plugin.wait_published(b"good", "something")
        assert await get_from_stream(subscriber, 1) == [b"good"]

    records = [record for record in caplog.records if "Error while receiving events" in record.message]
    assert [record.exc_info is not None for record in records] == [True, False, True]


async def test_sub_worker_waits_backend_retry_delay_before_streaming_again(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    stream_events = mocker.patch.object(memory_backend, "stream_events", side_effect=RuntimeError("boom"))
    sleep = mocker.patch("litestar.channels.plugin.asyncio.sleep", side_effect=asyncio.CancelledError)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"], backend_retry_delay=2.5)

    with pytest.raises(asyncio.CancelledError):
        await plugin._run_sub_worker()

    sleep.assert_called_once_with(2.5)
    assert stream_events.call_count == 1


async def test_sub_worker_stops_when_backend_stream_ends(
    memory_backend: MemoryChannelsBackend, mocker: MockerFixture
) -> None:
    async def ending_stream_events() -> AsyncGenerator[tuple[str, bytes], None]:
        return
        yield

    mocker.patch.object(memory_backend, "stream_events", side_effect=ending_stream_events)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["something"])

    async with plugin:
        assert plugin._sub_task
        await asyncio.wait_for(plugin._sub_task, timeout=1)


async def test_shutdown_idempotent(memory_backend: MemoryChannelsBackend) -> None:
    # calling shutdown repeatedly or before startup shouldn't cause any issues
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)
    await plugin._on_shutdown()
    await plugin._on_startup()

    await plugin._on_shutdown()
    await plugin._on_shutdown()


async def test_startup_shutdown_cycle(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, arbitrary_channels_allowed=True)

    for _ in range(3):
        await plugin._on_startup()

        subscriber = await plugin.subscribe("test_channel")
        await plugin.wait_published(b"test_message", "test_channel")

        messages = await get_from_stream(subscriber, 1)
        assert messages == [b"test_message"]

        await plugin.unsubscribe(subscriber)
        await plugin._on_shutdown()

    await plugin._on_shutdown()
    await plugin._on_shutdown()

    await plugin._on_startup()
    subscriber = await plugin.subscribe("final_test")
    await plugin.wait_published(b"final_message", "final_test")

    messages = await get_from_stream(subscriber, 1)
    assert messages == [b"final_message"]

    await plugin._on_shutdown()


async def test_subscription_exits_when_on_event_raises(memory_backend: MemoryChannelsBackend) -> None:
    on_event = AsyncMock(side_effect=RuntimeError)
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])

    async with plugin.start_subscription("foo") as subscriber:
        async with subscriber.run_in_background(on_event):
            subscriber.put_nowait(b"foo")
            subscriber.put_nowait(b"bar")

    on_event.assert_awaited_once_with(b"foo")


async def test_unsubscribe_does_not_block_on_full_backlog(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"], subscriber_max_backlog=1)

    async with plugin.start_subscription("foo") as subscriber:
        subscriber.put_nowait(b"foo")


async def test_dropleft_backlog_overflow_does_not_block_join(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(
        backend=memory_backend, channels=["foo"], subscriber_max_backlog=1, subscriber_backlog_strategy="dropleft"
    )

    async with plugin.start_subscription("foo") as subscriber:
        subscriber.put_nowait(b"foo")
        subscriber.put_nowait(b"bar")
        async with subscriber.run_in_background(AsyncMock()):
            pass


async def test_put_subscriber_history_does_not_block_on_full_backlog(
    memory_backend_with_history: MemoryChannelsBackend,
) -> None:
    plugin = ChannelsPlugin(backend=memory_backend_with_history, channels=["foo"], subscriber_max_backlog=1)

    async with plugin:
        await plugin.wait_published(b"bar", "foo")
        await plugin.wait_published(b"baz", "foo")

        async with plugin.start_subscription("foo") as subscriber:
            await plugin.put_subscriber_history(subscriber, "foo", limit=2)

            assert subscriber.qsize == 1


async def test_ws_handler_does_not_wait_for_a_stalled_send(memory_backend: MemoryChannelsBackend) -> None:
    plugin = ChannelsPlugin(backend=memory_backend, channels=["foo"])

    class StalledSocket:
        async def accept(self) -> None:
            pass

        async def send_text(self, data: str) -> None:
            await asyncio.Event().wait()

        async def receive(self) -> dict[str, str]:
            await plugin.wait_published(b"bar", "foo")
            await asyncio.sleep(0.01)
            return {"type": "websocket.disconnect"}

    async with plugin:
        await plugin._ws_handler_func(channel_name="foo", socket=cast(WebSocket, StalledSocket()))

        assert not plugin._channels.get("foo")
