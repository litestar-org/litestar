from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from _pytest.fixtures import FixtureRequest
from pytest_mock import MockerFixture
from redis.asyncio.client import Pipeline, PubSub, Redis
from redis.exceptions import ResponseError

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
        pytest.param(
            "redis_stream_backend_with_approximate_history",
            id="redis:stream+approximate-history",
            marks=pytest.mark.xdist_group("redis"),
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

    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("bar", b"something")


async def test_pub_sub_no_subscriptions(channels_backend: ChannelsBackend) -> None:
    await channels_backend.publish(b"something", ["foo"])

    event_generator = channels_backend.stream_events()
    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await asyncio.wait_for(anext(event_generator), timeout=0.01)


async def test_pub_sub_no_subscriptions_by_unsubscribes(channels_backend: ChannelsBackend) -> None:
    await channels_backend.subscribe(["foo", "bar"])
    await channels_backend.publish(b"something", ["foo"])

    event_generator = channels_backend.stream_events()
    await asyncio.wait_for(anext(event_generator), timeout=1)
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
    redis_pub_sub_backend: RedisChannelsPubSubBackend, redis_client: Redis
) -> None:
    """A pubsub backend instance must be reusable across multiple ``ChannelsPlugin`` lifecycles.

    Regression test for a bug where ``on_shutdown`` closed the underlying
    ``PubSub`` connection but the lazy ``_pub_sub`` cache kept the dead object,
    breaking the next startup/subscribe cycle.
    """
    from litestar.channels import ChannelsPlugin

    for channel in ("first", "second"):
        async with ChannelsPlugin(backend=redis_pub_sub_backend, channels=[channel]) as plugin:
            subscriber = await plugin.subscribe(channel)
            # an event published before Redis has processed the subscription is lost
            async with asyncio.timeout(1):
                while (await redis_client.pubsub_numsub(channel))[0][1] == 0:
                    await asyncio.sleep(0.001)
            await plugin.wait_published(b"x", channel)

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


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_expires(redis_client: Redis) -> None:
    short_lived = RedisChannelsStreamBackend(redis=redis_client, stream_ttl=timedelta(milliseconds=10), history=2)
    long_lived = RedisChannelsStreamBackend(redis=redis_client, stream_ttl=timedelta(seconds=60), history=2)

    await short_lived.publish(b"something", ["foo"])
    await long_lived.publish(b"something", ["bar"])
    await asyncio.sleep(0.1)

    assert await short_lived.get_history("foo") == []
    assert await long_lived.get_history("bar") == [b"something"]


@pytest.mark.xdist_group("redis")
@pytest.mark.parametrize("approximate, expected_length", [(True, 20), (False, 1)])
async def test_redis_stream_backend_trims_stream(redis_client: Redis, approximate: bool, expected_length: int) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=1, cap_streams_approximate=approximate)

    for _ in range(20):
        await backend.publish(b"something", ["foo"])

    assert await redis_client.xlen(backend._make_key("foo")) == expected_length


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_does_not_replay_events_published_before_subscribing(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.publish(b"before", ["foo"])

    await backend.subscribe(["foo"])
    await backend.publish(b"after", ["foo"])

    assert await asyncio.wait_for(anext(backend.stream_events()), timeout=1) == ("foo", b"after")
    assert await backend.get_history("foo") == [b"before", b"after"]


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_resubscribe_does_not_replay_events(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.subscribe(["foo"])
    await backend.publish(b"first", ["foo"])
    event_generator = backend.stream_events()
    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"first")

    await backend.unsubscribe(["foo"])
    await backend.publish(b"while unsubscribed", ["foo"])
    await backend.subscribe(["foo"])
    await backend.publish(b"second", ["foo"])

    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"second")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_resubscribe_while_reading_does_not_replay_events(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.subscribe(["foo"])
    await backend.publish(b"first", ["foo"])
    await backend.publish(b"second", ["foo"])
    event_generator = backend.stream_events()
    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"first")

    await backend.unsubscribe(["foo"])
    await backend.publish(b"while unsubscribed", ["foo"])
    await backend.subscribe(["foo"])
    await backend.publish(b"third", ["foo"])

    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"third")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_subscribe_error_subscribes_none_of_the_channels(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.subscribe(["foo"])
    await redis_client.set(backend._make_key("bar"), "not a stream")

    with pytest.raises(ResponseError):
        await backend.subscribe(["bar", "baz"])

    assert backend._subscribed_channels == {"foo"}
    assert list(backend._stream_ids) == [backend._make_key("foo")]

    await redis_client.delete(backend._make_key("bar"))
    await backend.subscribe(["bar", "baz"])
    await backend.publish(b"something", ["baz"])

    assert await asyncio.wait_for(anext(backend.stream_events()), timeout=1) == ("baz", b"something")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_subscribe_resolves_all_channels_in_one_round_trip(
    redis_client: Redis, mocker: MockerFixture
) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.publish(b"first", ["foo"])
    await backend.publish(b"second", ["bar"])
    execute = mocker.spy(Pipeline, "execute")

    await backend.subscribe(["foo", "bar", "baz"])

    assert execute.call_count == 1
    assert backend._stream_ids == {
        backend._make_key("foo"): (await redis_client.xrevrange(backend._make_key("foo"), count=1))[0][0],
        backend._make_key("bar"): (await redis_client.xrevrange(backend._make_key("bar"), count=1))[0][0],
        backend._make_key("baz"): b"0-0",
    }


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_cancelled_subscribe_subscribes_no_channel(
    redis_client: Redis, mocker: MockerFixture
) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    execute_started = asyncio.Event()

    async def execute(*args: object, **kwargs: object) -> None:
        execute_started.set()
        await asyncio.Event().wait()

    mocker.patch.object(Pipeline, "execute", new=execute)

    subscribe = asyncio.create_task(backend.subscribe(["foo"]))
    await execute_started.wait()
    subscribe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await subscribe

    assert backend._subscribed_channels == set()
    assert backend._stream_ids == {}
    assert not backend._has_subscribed_channels._event.is_set()


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_unsubscribe_while_reading_stops_events(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.subscribe(["foo", "bar"])
    await backend.publish(b"first", ["foo"])
    await backend.publish(b"second", ["foo"])
    event_generator = backend.stream_events()
    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"first")

    await backend.unsubscribe(["foo"])
    await backend.publish(b"third", ["bar"])

    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("bar", b"third")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_subscribe_then_unsubscribe_before_reading(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    next_event = asyncio.create_task(anext(backend.stream_events()))
    await asyncio.sleep(0)

    await backend.subscribe(["foo"])
    await backend.unsubscribe(["foo"])
    await asyncio.sleep(0.01)
    assert not next_event.done()

    await backend.subscribe(["foo"])
    await backend.publish(b"something", ["foo"])

    assert await asyncio.wait_for(next_event, timeout=1) == ("foo", b"something")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_concurrent_subscribe_does_not_replay_events(
    redis_client: Redis, mocker: MockerFixture
) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.publish(b"first", ["foo"])
    execute = Pipeline.execute
    second_subscribe_resolved = asyncio.Event()
    release_second_subscribe = asyncio.Event()
    calls = 0

    async def delayed_execute(self: Pipeline, *args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        call = calls
        result = await execute(self, *args, **kwargs)
        if call == 2:
            second_subscribe_resolved.set()
            await release_second_subscribe.wait()
        return result

    mocker.patch.object(Pipeline, "execute", new=delayed_execute)
    first_subscribe = asyncio.create_task(backend.subscribe(["foo"]))
    second_subscribe = asyncio.create_task(backend.subscribe(["foo"]))
    await first_subscribe
    await second_subscribe_resolved.wait()
    await backend.publish(b"second", ["foo"])
    event_generator = backend.stream_events()
    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"second")

    release_second_subscribe.set()
    await second_subscribe
    await backend.publish(b"third", ["foo"])

    assert await asyncio.wait_for(anext(event_generator), timeout=1) == ("foo", b"third")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_shutdown_forgets_channels(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await backend.subscribe(["foo"])

    await backend.on_shutdown()
    await backend.publish(b"while shut down", ["foo"])
    await backend.on_startup()
    await backend.subscribe(["foo"])
    await backend.publish(b"something", ["foo"])

    assert await asyncio.wait_for(anext(backend.stream_events()), timeout=1) == ("foo", b"something")


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_subscribe_error_without_subscribed_channels(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)
    await redis_client.set(backend._make_key("foo"), "not a stream")

    with pytest.raises(ResponseError):
        await backend.subscribe(["foo"])

    next_event = asyncio.create_task(anext(backend.stream_events()))
    await asyncio.sleep(0.01)
    assert not next_event.done()
    next_event.cancel()
    with pytest.raises(asyncio.CancelledError):
        await next_event


@pytest.mark.xdist_group("redis")
async def test_redis_stream_backend_unsubscribe_forgets_channel(redis_client: Redis) -> None:
    backend = RedisChannelsStreamBackend(redis=redis_client, history=10)

    await backend.subscribe(["foo", "bar"])
    await backend.unsubscribe(["foo"])
    await backend.unsubscribe(["foo", "baz"])

    assert list(backend._stream_ids) == [backend._make_key("bar")]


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


@pytest.mark.xdist_group("redis")
async def test_redis_pubsub_backend_concurrent_first_subscribe(
    redis_pub_sub_backend: RedisChannelsPubSubBackend, redis_client: Redis
) -> None:
    await asyncio.gather(redis_pub_sub_backend.subscribe(["foo"]), redis_pub_sub_backend.subscribe(["bar"]))
    # an event published before Redis has processed the subscription is lost
    async with asyncio.timeout(1):
        while not all(count for _, count in await redis_client.pubsub_numsub("foo", "bar")):
            await asyncio.sleep(0.001)
    await redis_pub_sub_backend.publish(b"something", ["foo", "bar"])

    event_generator = redis_pub_sub_backend.stream_events()
    events = {await asyncio.wait_for(anext(event_generator), timeout=1) for _ in range(2)}
    assert events == {("foo", b"something"), ("bar", b"something")}
    await redis_pub_sub_backend.on_shutdown()


@pytest.mark.xdist_group("redis")
@pytest.mark.parametrize("kwargs, expected_timeout", [({}, 1.0), ({"stream_sleep_no_subscriptions": 1500}, 1.5)])
async def test_redis_pubsub_backend_stream_sleep_in_milliseconds(
    redis_client: Redis, mocker: MockerFixture, kwargs: dict[str, Any], expected_timeout: float
) -> None:
    backend = RedisChannelsPubSubBackend(redis=redis_client, **kwargs)
    get_message = mocker.spy(PubSub, "get_message")
    await backend.subscribe(["foo"])

    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        await asyncio.wait_for(anext(backend.stream_events()), timeout=0.01)

    assert get_message.call_args.kwargs["timeout"] == expected_timeout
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
