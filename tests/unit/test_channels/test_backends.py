from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from _pytest.fixtures import FixtureRequest
from redis.asyncio.client import Redis

from litestar.channels import ChannelsBackend
from litestar.channels.backends._postgres import validate_channel_names
from litestar.channels.backends.asyncpg import AsyncPgChannelsBackend
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar.channels.backends.psycopg import PsycoPgChannelsBackend
from litestar.channels.backends.redis import RedisChannelsPubSubBackend, RedisChannelsStreamBackend
from litestar.channels.plugin import ChannelsException
from litestar.exceptions import ImproperlyConfiguredException


@pytest.fixture(
    params=[
        pytest.param("redis_pub_sub_backend", id="redis:pubsub", marks=pytest.mark.xdist_group("redis")),
        pytest.param("redis_stream_backend", id="redis:stream", marks=pytest.mark.xdist_group("redis")),
        pytest.param("postgres_asyncpg_backend", id="postgres:asyncpg", marks=pytest.mark.xdist_group("postgres")),
        pytest.param("postgres_psycopg_backend", id="postgres:psycopg", marks=pytest.mark.xdist_group("postgres")),
        pytest.param("memory_backend", id="memory"),
    ]
)
def channels_backend_instance(request: FixtureRequest) -> ChannelsBackend:
    return cast(ChannelsBackend, request.getfixturevalue(request.param))


@pytest.fixture(
    params=[
        pytest.param(
            "redis_stream_backend_with_history", id="redis:stream+history", marks=pytest.mark.xdist_group("redis")
        ),
        pytest.param("memory_backend_with_history", id="memory+history"),
    ]
)
def channels_backend_instance_with_history(request: FixtureRequest) -> ChannelsBackend:
    return cast(ChannelsBackend, request.getfixturevalue(request.param))


@pytest.fixture()
async def channels_backend(channels_backend_instance: ChannelsBackend) -> AsyncGenerator[ChannelsBackend, None]:
    await channels_backend_instance.on_startup()
    yield channels_backend_instance
    await channels_backend_instance.on_shutdown()


@pytest.fixture()
async def channels_backend_with_history(
    channels_backend_instance_with_history: ChannelsBackend,
) -> AsyncGenerator[ChannelsBackend, None]:
    await channels_backend_instance_with_history.on_startup()
    yield channels_backend_instance_with_history
    await channels_backend_instance_with_history.on_shutdown()


@pytest.mark.parametrize("channels", [{"foo"}, {"foo", "bar"}])
async def test_pub_sub(channels_backend: ChannelsBackend, channels: set[str]) -> None:
    await channels_backend.subscribe(channels)
    await channels_backend.publish(b"something", channels)

    event_generator = channels_backend.stream_events()
    received = set()
    for _ in channels:
        received.add(await anext(event_generator))
    assert received == {(c, b"something") for c in channels}


async def test_pub_sub_unsubscribe(channels_backend: ChannelsBackend) -> None:
    await channels_backend.subscribe(["foo", "bar"])
    await channels_backend.publish(b"something", ["foo"])

    event_generator = channels_backend.stream_events()
    await channels_backend.unsubscribe(["foo"])
    await channels_backend.publish(b"something", ["bar"])

    assert await asyncio.wait_for(anext(event_generator), timeout=0.01) == ("bar", b"something")


async def test_pub_sub_no_subscriptions(channels_backend: ChannelsBackend) -> None:
    await channels_backend.publish(b"something", ["foo"])

    event_generator = channels_backend.stream_events()
    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await asyncio.wait_for(anext(event_generator), timeout=0.01)


@pytest.mark.flaky(reruns=5)  # this should not really happen but just in case, we retry
async def test_pub_sub_no_subscriptions_by_unsubscribes(channels_backend: ChannelsBackend) -> None:
    await channels_backend.subscribe(["foo", "bar"])
    await channels_backend.publish(b"something", ["foo"])

    event_generator = channels_backend.stream_events()
    await asyncio.wait_for(anext(event_generator), timeout=0.01)
    await channels_backend.unsubscribe(["foo"])
    await channels_backend.publish(b"something", ["foo"])

    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await asyncio.wait_for(anext(event_generator), timeout=0.01)


async def test_pub_sub_shutdown_leftover_messages(channels_backend_instance: ChannelsBackend) -> None:
    await channels_backend_instance.on_startup()

    await channels_backend_instance.publish(b"something", {"foo"})

    await asyncio.wait_for(channels_backend_instance.on_shutdown(), timeout=0.1)


async def test_unsubscribe_without_subscription(channels_backend: ChannelsBackend) -> None:
    await channels_backend.unsubscribe(["foo"])


@pytest.mark.parametrize("history_limit,expected_history_length", [(None, 10), (1, 1), (5, 5), (10, 10)])
async def test_get_history(
    channels_backend_with_history: ChannelsBackend, history_limit: int | None, expected_history_length: int
) -> None:
    messages = [str(i).encode() for i in range(100)]
    for message in messages:
        await channels_backend_with_history.publish(message, {"something"})

    history = await channels_backend_with_history.get_history("something", history_limit)

    expected_messages = messages[-expected_history_length:]
    assert len(history) == expected_history_length
    assert history == expected_messages


async def test_discards_history_entries(channels_backend_with_history: ChannelsBackend) -> None:
    for _ in range(20):
        await channels_backend_with_history.publish(b"foo", {"bar"})

    assert len(await channels_backend_with_history.get_history("bar")) == 10


@pytest.mark.xdist_group("redis")
async def test_redis_streams_backend_flushall(redis_stream_backend: RedisChannelsStreamBackend) -> None:
    await redis_stream_backend.publish(b"something", ["foo", "bar", "baz"])

    result = await redis_stream_backend.flush_all()

    assert result == 3


@pytest.mark.xdist_group("redis")
async def test_redis_pubsub_backend_reusable_across_plugin_lifecycles(
    redis_pub_sub_backend: RedisChannelsPubSubBackend,
) -> None:
    """A pubsub backend instance must be reusable across multiple ``ChannelsPlugin`` lifecycles.

    Regression test for a bug where ``on_shutdown`` closed the underlying
    ``PubSub`` connection but the lazy ``_pub_sub`` cache kept the dead object,
    breaking the next startup/subscribe cycle.
    """
    from litestar.channels import ChannelsPlugin

    for _ in range(2):
        async with ChannelsPlugin(backend=redis_pub_sub_backend, channels=["c"]) as plugin:
            subscriber = await plugin.subscribe("c")
            await plugin.wait_published(b"x", "c")

            async def _consume() -> list[bytes]:
                items: list[bytes] = []
                async for item in subscriber.iter_events():
                    items.append(item)
                    if len(items) == 1:
                        break
                return items

            assert await asyncio.wait_for(_consume(), timeout=2.0) == [b"x"]


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_without_ttl_does_not_expire(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, stream_ttl=None, history=2)

    await backend.publish(b"something", ["foo"])

    assert await redis_client.pttl(backend._make_key("foo")) == -1
    assert await backend.get_history("foo") == [b"something"]


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_sets_ttl(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, stream_ttl=timedelta(seconds=60), history=2)

    await backend.publish(b"something", ["foo"])

    assert 0 < await redis_client.pttl(backend._make_key("foo")) <= 60_000


@pytest.mark.parametrize(
    "stream_ttl, expected",
    [(None, 0), (1500, 1500), (timedelta(seconds=2), 2000)],
)
async def test_redis_stream_backend_publish_ttl_argument(stream_ttl: int | timedelta | None, expected: int) -> None:
    redis_mock = MagicMock(spec=Redis)
    publish_script = AsyncMock()
    redis_mock.register_script.return_value = publish_script
    backend = RedisChannelsStreamBackend(redis=redis_mock, stream_ttl=stream_ttl, history=2)

    await backend.publish(b"something", ["foo"])

    publish_script.assert_awaited_once_with(keys=["LITESTAR_CHANNELS_foo"], args=[b"something", 2, expected, 1, "foo"])


@pytest.mark.parametrize("stream_ttl", [0, -1, timedelta(0), timedelta(seconds=-1), timedelta(microseconds=1)])
def test_redis_stream_backend_rejects_non_positive_ttl(stream_ttl: int | timedelta) -> None:
    with pytest.raises(ImproperlyConfiguredException, match="stream_ttl"):
        RedisChannelsStreamBackend(redis=MagicMock(spec=Redis), stream_ttl=stream_ttl, history=2)


@pytest.mark.flaky(reruns=5)  # this should not really happen but just in case, we retry
@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_expires(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, stream_ttl=timedelta(milliseconds=10), history=2)

    await backend.publish(b"something", ["foo"])
    await asyncio.sleep(0.1)
    await backend.publish(b"something", ["bar"])

    assert not await backend._redis.xrange(backend._make_key("foo"))
    assert await backend._redis.xrange(backend._make_key("bar"))


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_channel_names_are_case_sensitive(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)

    await backend.publish(b"upper", ["FOO"])
    await backend.publish(b"lower", ["foo"])

    assert await backend.get_history("FOO") == [b"upper"]
    assert await backend.get_history("foo") == [b"lower"]


@pytest.mark.xdist_group("redis")
async def test_redis_pubsub_backend_uses_key_prefix_if_given(redis_client: Redis) -> None:
    backend_one = RedisChannelsPubSubBackend(redis=redis_client, key_prefix="ONE")
    backend_two = RedisChannelsPubSubBackend(redis=redis_client, key_prefix="TWO")
    await backend_one.subscribe(["foo"])
    await backend_two.subscribe(["foo"])

    try:
        await backend_two.publish(b"two", ["foo"])
        await backend_one.publish(b"one", ["foo"])

        assert await asyncio.wait_for(anext(backend_one.stream_events()), timeout=1) == ("foo", b"one")
        assert await asyncio.wait_for(anext(backend_two.stream_events()), timeout=1) == ("foo", b"two")
    finally:
        await backend_one.on_shutdown()
        await backend_two.on_shutdown()


@pytest.mark.xdist_group("redis")
async def test_redis_pubsub_backend_uses_channel_name_without_key_prefix(redis_client: Redis) -> None:
    backend = RedisChannelsPubSubBackend(redis=redis_client)
    await backend.subscribe(["foo"])

    try:
        await redis_client.publish("foo", b"bar")

        assert await asyncio.wait_for(anext(backend.stream_events()), timeout=1) == ("foo", b"bar")
    finally:
        await backend.on_shutdown()


async def test_memory_publish_not_initialized_raises() -> None:
    backend = MemoryChannelsBackend()

    with pytest.raises(RuntimeError):
        await backend.publish(b"foo", ["something"])


@pytest.mark.xdist_group("postgres")
async def test_asyncpg_get_history(postgres_asyncpg_backend: AsyncPgChannelsBackend) -> None:
    with pytest.raises(NotImplementedError):
        await postgres_asyncpg_backend.get_history("something")


@pytest.mark.xdist_group("postgres")
async def test_psycopg_get_history(postgres_psycopg_backend: PsycoPgChannelsBackend) -> None:
    with pytest.raises(NotImplementedError):
        await postgres_psycopg_backend.get_history("something")


@pytest.mark.parametrize("backend_class", [AsyncPgChannelsBackend, PsycoPgChannelsBackend])
@pytest.mark.parametrize("channel", ["a" * 64, "é" * 32, "a\x00b"])
async def test_postgres_truncated_channel_name_raises(
    backend_class: type[AsyncPgChannelsBackend | PsycoPgChannelsBackend], channel: str
) -> None:
    backend = backend_class("postgres://unused")
    if isinstance(backend, AsyncPgChannelsBackend):
        backend._queue = asyncio.Queue()

    with pytest.raises(ChannelsException, match="Channel name"):
        await backend.subscribe([channel])

    with pytest.raises(ChannelsException, match="Channel name"):
        await backend.publish(b"foo", ["foo", channel])


@pytest.mark.parametrize("channel", ["a" * 1000, "\N{GRINNING FACE}" * 16, "\x00" * 63])
def test_postgres_truncated_channel_name_message_fits_websocket_close_reason(channel: str) -> None:
    with pytest.raises(ChannelsException) as exc_info:
        validate_channel_names([channel])

    assert len(str(exc_info.value).encode()) <= 123


@pytest.fixture(
    params=[
        pytest.param("postgres_asyncpg_backend", id="asyncpg", marks=pytest.mark.xdist_group("postgres")),
        pytest.param("postgres_psycopg_backend", id="psycopg", marks=pytest.mark.xdist_group("postgres")),
    ]
)
def postgres_backend(request: FixtureRequest) -> ChannelsBackend:
    return cast("ChannelsBackend", request.getfixturevalue(request.param))


async def test_postgres_longest_channel_name(postgres_backend: ChannelsBackend) -> None:
    channel = "a" * 63
    await postgres_backend.on_startup()
    try:
        await postgres_backend.subscribe([channel])
        await postgres_backend.publish(b"foo", [channel])

        assert await asyncio.wait_for(anext(postgres_backend.stream_events()), timeout=1) == (channel, b"foo")
    finally:
        await postgres_backend.on_shutdown()


async def test_asyncpg_make_connection() -> None:
    make_connection = AsyncMock()

    backend = AsyncPgChannelsBackend(make_connection=make_connection)
    await backend.on_startup()

    make_connection.assert_awaited_once()


async def test_asyncpg_no_make_conn_or_dsn_passed_raises() -> None:
    with pytest.raises(ImproperlyConfiguredException):
        AsyncPgChannelsBackend()  # type: ignore[call-overload]


def test_asyncpg_listener_raises_on_non_string_payload() -> None:
    backend = AsyncPgChannelsBackend(make_connection=AsyncMock())
    with pytest.raises(RuntimeError):
        backend._listener(connection=MagicMock(), pid=1, payload=b"abc", channel="foo")


async def test_asyncpg_backend_publish_before_startup_raises() -> None:
    backend = AsyncPgChannelsBackend(make_connection=AsyncMock())

    with pytest.raises(RuntimeError):
        await backend.publish(b"foo", ["bar"])


async def test_asyncpg_backend_stream_before_startup_raises() -> None:
    backend = AsyncPgChannelsBackend(make_connection=AsyncMock())

    with pytest.raises(RuntimeError):
        await asyncio.wait_for(anext(backend.stream_events()), timeout=0.01)


async def test_memory_backend_stream_before_startup_raises() -> None:
    backend = MemoryChannelsBackend()

    with pytest.raises(RuntimeError):
        await asyncio.wait_for(anext(backend.stream_events()), timeout=0.01)


async def test_memory_backend_unsubscribe_clears_all_history() -> None:
    # https://github.com/litestar-org/litestar/issues/4386
    backend = MemoryChannelsBackend(history=10)
    await backend.on_startup()

    # Publish messages to create history for some channels
    await backend.subscribe(["foo", "bar", "baz"])
    await backend.publish(b"message1", ["foo"])
    await backend.publish(b"message2", ["bar"])
    await backend.publish(b"message3", ["baz"])

    # Verify history exists
    assert len(await backend.get_history("foo")) == 1
    assert len(await backend.get_history("bar")) == 1
    assert len(await backend.get_history("baz")) == 1

    # Verify that a channel without history doesn't exist in _history dict
    assert "no_history" not in backend._history

    # Unsubscribe from channels including one that doesn't exist in _history
    # The order matters: "no_history" doesn't exist in _history, so old code with
    # del would raise KeyError and stop, leaving "bar" and "baz" history intact
    await backend.unsubscribe(["foo", "no_history", "bar", "baz"])

    # With the fix using pop(channel, None), all channels should have their history cleared
    assert len(await backend.get_history("foo")) == 0
    assert len(await backend.get_history("bar")) == 0
    await backend.on_shutdown()


async def test_redis_pubsub_backend_on_shutdown_calls_aclose() -> None:
    redis_mock = MagicMock(spec=Redis)
    pubsub_mock = MagicMock()
    pubsub_mock.aclose = AsyncMock()
    pubsub_mock.reset = AsyncMock()
    redis_mock.pubsub.return_value = pubsub_mock

    backend = RedisChannelsPubSubBackend(redis=redis_mock)
    await backend.on_shutdown()

    pubsub_mock.aclose.assert_awaited_once()
    pubsub_mock.reset.assert_not_awaited()


async def test_redis_pubsub_backend_on_shutdown_fallback_reset() -> None:
    redis_mock = MagicMock(spec=Redis)
    pubsub_mock = MagicMock(spec=["reset"])
    pubsub_mock.reset = AsyncMock()
    redis_mock.pubsub.return_value = pubsub_mock

    backend = RedisChannelsPubSubBackend(redis=redis_mock)
    await backend.on_shutdown()

    pubsub_mock.reset.assert_awaited_once()
