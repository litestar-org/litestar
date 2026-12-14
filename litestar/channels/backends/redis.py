from __future__ import annotations

import asyncio
import importlib.resources as importlib_resources
from abc import ABC
from collections import Counter
from datetime import timedelta
from typing import TYPE_CHECKING, Any, cast

from litestar.channels.backends.base import ChannelsBackend
from litestar.exceptions import ImproperlyConfiguredException

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterable

    from redis.asyncio import Redis
    from redis.asyncio.client import PubSub

_resource_path = importlib_resources.files("litestar.channels.backends")
_PUBSUB_PUBLISH_SCRIPT = (_resource_path / "_redis_pubsub_publish.lua").read_text()
_FLUSHALL_STREAMS_SCRIPT = (_resource_path / "_redis_flushall_streams.lua").read_text()
_XADD_EXPIRE_SCRIPT = (_resource_path / "_redis_xadd_expire.lua").read_text()


def _parse_stream_id(stream_id: bytes) -> tuple[int, int]:
    milliseconds, _, sequence = stream_id.partition(b"-")
    return int(milliseconds), int(sequence or 0)


class _LazyEvent:
    """A lazy proxy to asyncio.Event that only creates the event once it's accessed.

    It ensures that the Event is created within a running event loop. If it's not, there can be an issue where a future
    within the event itself is attached to a different loop.

    This happens in our tests and could also happen when a user creates an instance of the backend outside an event loop
    in their application.
    """

    def __init__(self) -> None:
        self.__event: asyncio.Event | None = None

    @property
    def _event(self) -> asyncio.Event:
        if self.__event is None:
            self.__event = asyncio.Event()
        return self.__event

    def set(self) -> None:
        self._event.set()

    def clear(self) -> None:
        self._event.clear()

    async def wait(self) -> None:
        await self._event.wait()


class RedisChannelsBackend(ChannelsBackend, ABC):
    def __init__(self, *, redis: Redis, key_prefix: str, stream_sleep_no_subscriptions: int) -> None:
        """Base redis channels backend.

        Args:
            redis: A :class:`redis.asyncio.Redis` instance
            key_prefix: Key prefix to use for storing data in redis
            stream_sleep_no_subscriptions: Amount of time in milliseconds to pause the
                :meth:`stream_events` generator, should no subscribers exist
        """
        self._redis = redis
        self._key_prefix = key_prefix
        self._stream_sleep_no_subscriptions = stream_sleep_no_subscriptions

    def _make_key(self, channel: str) -> str:
        return f"{self._key_prefix}_{channel}"


class RedisChannelsPubSubBackend(RedisChannelsBackend):
    def __init__(self, *, redis: Redis, stream_sleep_no_subscriptions: int = 1, key_prefix: str | None = None) -> None:
        """Redis channels backend, `Pub/Sub <https://redis.io/docs/manual/pubsub/>`_.

        This backend provides low overhead and resource usage but no support for history.

        Args:
            redis: A :class:`redis.asyncio.Redis` instance
            key_prefix: If given and not empty, a channel uses the Redis channel ``<key_prefix>_<channel>``
                instead of the one with its own name, separating it from channels of the same name using another
                prefix or none
            stream_sleep_no_subscriptions: Amount of time in milliseconds to pause the
                :meth:`stream_events` generator, should no subscribers exist
        """
        super().__init__(
            redis=redis, stream_sleep_no_subscriptions=stream_sleep_no_subscriptions, key_prefix=key_prefix or ""
        )
        self.__pub_sub: PubSub | None = None
        self._publish_script = self._redis.register_script(_PUBSUB_PUBLISH_SCRIPT)
        self._has_subscribed = _LazyEvent()

    def _make_key(self, channel: str) -> str:
        return super()._make_key(channel) if self._key_prefix else channel

    @property
    def _pub_sub(self) -> PubSub:
        if self.__pub_sub is None:
            self.__pub_sub = self._redis.pubsub()
        return self.__pub_sub

    async def on_startup(self) -> None:
        # this method should not do anything in this case
        pass

    async def on_shutdown(self) -> None:
        # ``PubSub.reset()`` is a deprecated alias for ``aclose()`` (redis-py 5.0.1);
        # ``aclose()`` does not exist below that, and our floor is 4.4.4.
        aclose = getattr(self._pub_sub, "aclose", None)
        if aclose is not None:
            await aclose()
        else:
            await self._pub_sub.reset()
        # the lazy `_pub_sub` property caches the PubSub object; clearing the
        # cache here ensures a fresh PubSub is created on the next startup so
        # the backend can be reused across multiple plugin lifecycles
        self.__pub_sub = None
        self._has_subscribed = _LazyEvent()

    async def subscribe(self, channels: Iterable[str]) -> None:
        """Subscribe to ``channels``, and enable publishing to them"""
        await self._pub_sub.subscribe(*(self._make_key(channel) for channel in channels))
        self._has_subscribed.set()

    async def unsubscribe(self, channels: Iterable[str]) -> None:
        """Stop listening for events on ``channels``"""
        await self._pub_sub.unsubscribe(*(self._make_key(channel) for channel in channels))
        # if we have no active subscriptions, or only subscriptions which are pending
        # to be unsubscribed we consider the backend to be unsubscribed from all
        # channels, so we reset the event
        if not self._pub_sub.channels.keys() - self._pub_sub.pending_unsubscribe_channels:
            self._has_subscribed.clear()

    async def publish(self, data: bytes, channels: Iterable[str]) -> None:
        """Publish ``data`` to ``channels``

        .. note::
            This operation is performed atomically, using a lua script
        """
        await self._publish_script(keys=[self._make_key(channel) for channel in set(channels)], args=[data])

    async def stream_events(self) -> AsyncGenerator[tuple[str, Any], None]:
        """Return a generator, iterating over events of subscribed channels as they become available.

        If no channels have been subscribed to yet via :meth:`subscribe`, sleep for ``stream_sleep_no_subscriptions``
        milliseconds.
        """

        while True:
            await self._has_subscribed.wait()
            message = await self._pub_sub.get_message(
                ignore_subscribe_messages=True, timeout=self._stream_sleep_no_subscriptions
            )
            if message is None:
                continue

            key: bytes = message["channel"]
            data: bytes = message["data"]
            # redis handles the unsubscribing with a queue; Unsubscribing doesn't mean
            # the unsubscribe will happen immediately after requesting it, so we could
            # receive a message on a channel that, from a client's perspective, it's not
            # subscribed to anymore
            if key in self._pub_sub.channels.keys() - self._pub_sub.pending_unsubscribe_channels:
                yield key.decode().removeprefix(self._make_key("")), data

    async def get_history(self, channel: str, limit: int | None = None) -> list[bytes]:
        """Not implemented"""
        raise NotImplementedError()


class RedisChannelsStreamBackend(RedisChannelsBackend):
    def __init__(
        self,
        history: int,
        *,
        redis: Redis,
        stream_sleep_no_subscriptions: int = 1,
        cap_streams_approximate: bool = True,
        stream_ttl: int | timedelta | None = timedelta(seconds=60),
        key_prefix: str = "LITESTAR_CHANNELS",
    ) -> None:
        """Redis channels backend, `streams <https://redis.io/docs/data-types/streams/>`_.

        Args:
            history: Amount of messages to keep. This will set a ``MAXLEN`` to the streams
            redis: A :class:`redis.asyncio.Redis` instance
            key_prefix: Key prefix to use for streams
            stream_sleep_no_subscriptions: Amount of time in milliseconds to pause the
                :meth:`stream_events` generator, should no subscribers exist
            cap_streams_approximate: Set the streams ``MAXLEN`` using the ``~`` approximation
                operator for improved performance
            stream_ttl: TTL of a stream in milliseconds or as a timedelta. A streams TTL will be set on each publishing
                operation using ``PEXPIRE``. Must be greater than 0. If ``None``, no TTL is set and streams are
                kept until they are deleted, for example with :meth:`flush_all`; a TTL already set on an
                existing stream is not removed
        """
        super().__init__(
            redis=redis, stream_sleep_no_subscriptions=stream_sleep_no_subscriptions, key_prefix=key_prefix
        )

        self._history_limit = history
        self._subscribed_channels: set[str] = set()
        self._stream_ids: dict[str, bytes] = {}
        self._stream_subscriptions: Counter[str] = Counter()
        self._cap_streams_approximate = cap_streams_approximate
        if stream_ttl is None:
            self._stream_ttl = 0
        else:
            self._stream_ttl = stream_ttl if isinstance(stream_ttl, int) else int(stream_ttl.total_seconds() * 1000)
            if self._stream_ttl <= 0:
                raise ImproperlyConfiguredException("stream_ttl must be greater than 0, or None to disable it")
        self._flush_all_streams_script = self._redis.register_script(_FLUSHALL_STREAMS_SCRIPT)
        self._publish_script = self._redis.register_script(_XADD_EXPIRE_SCRIPT)
        self._has_subscribed_channels = _LazyEvent()

    async def on_startup(self) -> None:
        """Called on application startup"""

    async def on_shutdown(self) -> None:
        """Called on application shutdown"""
        self._subscribed_channels.clear()
        self._stream_ids.clear()
        self._stream_subscriptions.clear()
        self._has_subscribed_channels.clear()

    async def subscribe(self, channels: Iterable[str]) -> None:
        """Subscribe to ``channels``, receiving the events published to them from now on"""
        keys = {channel: self._make_key(channel) for channel in set(channels) - self._subscribed_channels}
        pending = {channel: key for channel, key in keys.items() if key not in self._stream_ids}
        self._add_channels({channel: key for channel, key in keys.items() if channel not in pending})
        if not pending:
            return

        stream_keys = list(set(pending.values()))
        async with self._redis.pipeline(transaction=False) as pipe:
            for key in stream_keys:
                pipe.xrevrange(key, count=1)
            last_events = await pipe.execute()

        for key, last_event in zip(stream_keys, last_events, strict=True):
            self._stream_ids.setdefault(key, last_event[0][0] if last_event else b"0-0")
        self._add_channels(pending)

    def _add_channels(self, keys: dict[str, str]) -> None:
        for channel, key in keys.items():
            if channel not in self._subscribed_channels:
                self._subscribed_channels.add(channel)
                self._stream_subscriptions[key] += 1
        if self._subscribed_channels:
            self._has_subscribed_channels.set()

    async def unsubscribe(self, channels: Iterable[str]) -> None:
        """Unsubscribe from ``channels``"""
        for channel in set(channels) & self._subscribed_channels:
            self._subscribed_channels.remove(channel)
            key = self._make_key(channel)
            self._stream_subscriptions[key] -= 1
            if not self._stream_subscriptions[key]:
                del self._stream_subscriptions[key]
                del self._stream_ids[key]
        if not len(self._subscribed_channels):
            self._has_subscribed_channels.clear()

    async def publish(self, data: bytes, channels: Iterable[str]) -> None:
        """Publish ``data`` to ``channels``.

        .. note::
            This operation is performed atomically, using a Lua script
        """
        channels = set(channels)
        await self._publish_script(
            keys=[self._make_key(key) for key in channels],
            args=[
                data,
                self._history_limit,
                self._stream_ttl,
                int(self._cap_streams_approximate),
                *channels,
            ],
        )

    async def stream_events(self) -> AsyncGenerator[tuple[str, Any], None]:
        """Return a generator, iterating over events of subscribed channels as they become available.

        If no channels have been subscribed to yet via :meth:`subscribe`, sleep for ``stream_sleep_no_subscriptions``
        milliseconds.
        """
        while True:
            # We wait for subscribed channels, because we can't pass an empty dict to
            # xread and block for subscribers
            await self._has_subscribed_channels.wait()
            read_ids = dict(self._stream_ids)
            if not read_ids:
                continue

            data: list[tuple[bytes, list[tuple[bytes, dict[bytes, bytes]]]]] = await self._redis.xread(
                read_ids, block=self._stream_sleep_no_subscriptions
            )

            if not data:
                continue

            for stream_key, channel_events in data:
                key = stream_key.decode()
                for event_id, event in channel_events:
                    last_id = self._stream_ids.get(key)
                    if last_id is None:
                        break
                    if last_id is not read_ids[key] and _parse_stream_id(event_id) <= _parse_stream_id(last_id):
                        continue
                    self._stream_ids[key] = read_ids[key] = event_id
                    yield event[b"channel"].decode(), event[b"data"]

    async def get_history(self, channel: str, limit: int | None = None) -> list[bytes]:
        """Return the history of ``channels``, returning at most ``limit`` messages"""
        data: Iterable[tuple[bytes, dict[bytes, bytes]]]
        if limit:
            data = reversed(await self._redis.xrevrange(self._make_key(channel), count=limit))
        else:
            data = await self._redis.xrange(self._make_key(channel))

        return [event[b"data"] for _, event in data]

    async def flush_all(self) -> int:
        """Delete all stream keys with the ``key_prefix``.

        .. important::
            This method is incompatible with redis clusters
        """
        deleted_streams = await self._flush_all_streams_script(keys=[], args=[f"{self._key_prefix}*"])
        return cast("int", deleted_streams)
