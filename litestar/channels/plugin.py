# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import asyncio
import logging
from asyncio import CancelledError, Queue, Task, create_task
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from functools import partial
from typing import TYPE_CHECKING, Any

import msgspec.json

from litestar.di import Provider
from litestar.exceptions import ImproperlyConfiguredException, LitestarException
from litestar.handlers import WebsocketRouteHandler
from litestar.plugins import InitPlugin
from litestar.serialization import default_serializer

from .subscriber import BacklogStrategy, EventCallback, Subscriber

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
    from types import TracebackType

    from litestar.channels.backends.base import ChannelsBackend
    from litestar.config.app import AppConfig
    from litestar.connection import WebSocket
    from litestar.params import FromPath
    from litestar.types import LitestarEncodableType, TypeEncodersMap
    from litestar.types.asgi_types import WebSocketMode

logger = logging.getLogger(__name__)


class ChannelsException(LitestarException):
    pass


class ChannelsPlugin(InitPlugin, AbstractAsyncContextManager):
    def __init__(
        self,
        backend: ChannelsBackend,
        *,
        channels: Iterable[str] | None = None,
        arbitrary_channels_allowed: bool = False,
        create_ws_route_handlers: bool = False,
        ws_handler_send_history: int = 0,
        ws_handler_base_path: str = "/",
        ws_send_mode: WebSocketMode = "text",
        subscriber_max_backlog: int | None = 1000,
        subscriber_backlog_strategy: BacklogStrategy = "backoff",
        subscriber_class: type[Subscriber] = Subscriber,
        type_encoders: TypeEncodersMap | None = None,
        backend_retry_delay: float = 1.0,
    ) -> None:
        """Plugin to handle broadcasting to WebSockets with support for channels.

        This plugin is available as an injected dependency using the ``channels`` key.

        Args:
            backend: Backend to store data in
            channels: Channels to serve. If ``arbitrary_channels_allowed`` is ``False`` (the default), trying to
                subscribe to a channel not in ``channels`` will raise an exception
            arbitrary_channels_allowed: Allow the creation of channels on the fly
            create_ws_route_handlers: If ``True``, websocket route handlers will be created for all channels defined in
                ``channels``. If ``arbitrary_channels_allowed`` is ``True``, a single handler will be created instead,
                handling all channels. The handlers created will accept WebSocket connections and start sending received
                events for their respective channels.
            ws_handler_send_history: Amount of history entries to send from the generated websocket route handlers after
                a client has connected. A value of ``0`` indicates to not send a history
            ws_handler_base_path: Path prefix used for the generated route handlers
            ws_send_mode: Send mode to use for sending data through a :class:`WebSocket <.connection.WebSocket>`.
                This will be used when sending within generated route handlers or :meth:`Subscriber.run_in_background`
            subscriber_max_backlog: Maximum amount of unsent messages to be held in memory for a given subscriber. If
                that limit is reached, new messages will be treated accordingly to ``subscriber_backlog_strategy``.
                ``None`` or ``0`` removes the limit
            subscriber_backlog_strategy: Define the behaviour if ``subscriber_max_backlog`` is reached for a
                subscriber. ``backoff`` will result in new messages being dropped until older ones have been
                processed. ``dropleft`` will drop older messages in favour of new ones.
            subscriber_class: A :class:`Subscriber` subclass to return from :meth:`subscribe`
            type_encoders: An additional mapping of type encoders used to encode data before sending
            backend_retry_delay: Seconds to wait before streaming events from the backend again after it raised an
                error

        """
        self._backend = backend
        self._pub_queue: Queue[tuple[bytes, list[str]]] | None = None
        self._pub_task: Task | None = None
        self._sub_task: Task | None = None

        if not (channels or arbitrary_channels_allowed):
            raise ImproperlyConfiguredException("Must define either channels or set arbitrary_channels_allowed=True")

        # make the path absolute, so we can simply concatenate it later
        if not ws_handler_base_path.endswith("/"):
            ws_handler_base_path += "/"

        self._arbitrary_channels_allowed = arbitrary_channels_allowed
        self._create_route_handlers = create_ws_route_handlers
        self._handler_root_path = ws_handler_base_path
        self._socket_send_mode: WebSocketMode = ws_send_mode
        self._encode_json = msgspec.json.Encoder(
            enc_hook=partial(default_serializer, type_encoders=type_encoders)
        ).encode
        self._handler_should_send_history = bool(ws_handler_send_history)
        self._history_limit = None if ws_handler_send_history < 0 else ws_handler_send_history
        self._max_backlog = subscriber_max_backlog
        self._backlog_strategy: BacklogStrategy = subscriber_backlog_strategy
        self._subscriber_class = subscriber_class
        self._backend_retry_delay = backend_retry_delay

        self._declared_channels = frozenset(channels or [])
        self._channels: dict[str, set[Subscriber]] = {channel: set() for channel in self._declared_channels}
        self._backend_channels: set[str] = set()
        self._held_events: dict[tuple[Subscriber, str], list[tuple[Any, bytes]]] = {}
        self._last_history_ids: dict[tuple[Subscriber, str], Any] = {}

    def encode_data(self, data: LitestarEncodableType) -> bytes:
        """Encode data before storing it in the backend"""
        if isinstance(data, bytes):
            return data

        return data.encode() if isinstance(data, str) else self._encode_json(data)

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        """Plugin hook. Set up a dependency under the name ``channels`` and the type ``ChannelsPlugin``, add route
        handlers and register application hooks
        """
        app_config.dependencies["channels"] = Provider(lambda: self, key="channels", scope="app", sync_to_thread=False)
        app_config.dependencies[ChannelsPlugin] = Provider(
            lambda: self, key=ChannelsPlugin, scope="app", sync_to_thread=False
        )
        app_config.lifespan.append(self)
        app_config.signature_namespace.update(ChannelsPlugin=ChannelsPlugin)

        if self._create_route_handlers:
            if self._arbitrary_channels_allowed:
                path = self._handler_root_path + "{channel_name:str}"
                route_handlers = [WebsocketRouteHandler(path, fn=self._ws_handler_func)]
            else:
                route_handlers = [
                    WebsocketRouteHandler(
                        self._handler_root_path + channel_name, fn=self._create_ws_handler_func(channel_name)
                    )
                    for channel_name in self._channels
                ]
            app_config.route_handlers.extend(route_handlers)

        return app_config

    def publish(self, data: LitestarEncodableType, channels: str | Iterable[str]) -> None:
        """Schedule ``data`` to be published to ``channels``.

        .. note::
            This is a synchronous method that returns immediately. There are no
            guarantees that when this method returns the data will have been published
            to the backend. For that, use :meth:`wait_published`

        """
        if isinstance(channels, str):
            channels = [channels]
        data = self.encode_data(data)
        try:
            self._pub_queue.put_nowait((data, list(channels)))  # type: ignore[union-attr]
        except AttributeError as e:
            raise RuntimeError("Plugin not yet initialized. Did you forget to call on_startup?") from e

    async def wait_published(self, data: LitestarEncodableType, channels: str | Iterable[str]) -> None:
        """Publish ``data`` to ``channels``"""
        if isinstance(channels, str):
            channels = [channels]
        data = self.encode_data(data)

        await self._backend.publish(data, channels)

    async def subscribe(self, channels: str | Iterable[str], history: int | None = None) -> Subscriber:
        """Create a :class:`Subscriber`, providing a stream of all events in ``channels``.

        The created subscriber will be passive by default and has to be consumed manually,
        either by using :meth:`Subscriber.run_in_background` or iterating over events
        using :meth:`Subscriber.iter_events`.

        Args:
            channels: Channel(s) to subscribe to
            history: If a non-negative integer, add this amount of history entries from
                each channel to the subscriber's event stream. Note that this will wait
                until all history entries are fetched and pushed to the subscriber's
                stream. For more control use :meth:`put_subscriber_history`.

        Returns:
            A :class:`Subscriber`

        Raises:
            ChannelsException: If a channel in ``channels`` has not been declared on this backend and
                ``arbitrary_channels_allowed`` has not been set to ``True``
        """
        return await self._subscribe(channels, send_history=bool(history), history_limit=history)

    async def _subscribe(
        self, channels: str | Iterable[str], *, send_history: bool, history_limit: int | None
    ) -> Subscriber:
        channels = [channels] if isinstance(channels, str) else list(channels)

        if not self._arbitrary_channels_allowed:
            for channel in channels:
                if channel not in self._channels:
                    raise ChannelsException(
                        f"Unknown channel: {channel!r}. Either explicitly defined the channel or set "
                        "arbitrary_channels_allowed=True"
                    )

        subscriber = self._subscriber_class(
            plugin=self,
            max_backlog=self._max_backlog,
            backlog_strategy=self._backlog_strategy,
        )
        for channel in channels:
            self._channels.setdefault(channel, set()).add(subscriber)
            if send_history:
                self._held_events[(subscriber, channel)] = []

        if channels_to_subscribe := set(channels) - self._backend_channels:
            try:
                await self._backend.subscribe(channels_to_subscribe)
            except BaseException:
                for channel in channels:
                    self._remove_subscription(subscriber, channel)
                raise
            self._backend_channels.update(channels_to_subscribe)

        if send_history:
            try:
                await self.put_subscriber_history(subscriber=subscriber, limit=history_limit, channels=channels)
            except BaseException:
                await self.unsubscribe(subscriber, channels)
                raise

        return subscriber

    async def unsubscribe(self, subscriber: Subscriber, channels: str | Iterable[str] | None = None) -> None:
        """Unsubscribe a :class:`Subscriber` from ``channels``. If the subscriber has a running sending task, it will
        be stopped.

        Args:
            channels: Channels to unsubscribe from. If ``None``, unsubscribe from all channels
            subscriber: :class:`Subscriber` to unsubscribe
        """
        if channels is None:
            channels = list(self._channels.keys())
        elif isinstance(channels, str):
            channels = [channels]

        removed_from = {channel for channel in channels if self._remove_subscription(subscriber, channel)}

        if all(subscriber not in queues for queues in self._channels.values()):
            subscriber._close()  # this will stop any running task or generator by breaking the inner loop
            if subscriber.is_running:
                await subscriber.stop()

        channels_to_unsubscribe = {
            channel for channel in removed_from & self._backend_channels if not self._channels.get(channel)
        }
        if channels_to_unsubscribe:
            self._backend_channels -= channels_to_unsubscribe
            await self._backend.unsubscribe(channels_to_unsubscribe)

    def _remove_subscription(self, subscriber: Subscriber, channel: str) -> bool:
        """Remove the subscription of ``subscriber`` to ``channel`` and return whether there was one."""
        channel_subscribers = self._channels.get(channel)
        if channel_subscribers is None or subscriber not in channel_subscribers:
            return False

        channel_subscribers.remove(subscriber)
        self._held_events.pop((subscriber, channel), None)
        self._last_history_ids.pop((subscriber, channel), None)
        if not channel_subscribers and channel not in self._declared_channels:
            del self._channels[channel]
        return True

    @asynccontextmanager
    async def start_subscription(
        self, channels: str | Iterable[str], history: int | None = None
    ) -> AsyncGenerator[Subscriber, None]:
        """Create a :class:`Subscriber` and tie its subscriptions to a context manager;
        Upon exiting the context, :meth:`unsubscribe` will be called.

        Args:
            channels: Channel(s) to subscribe to
            history: If a non-negative integer, add this amount of history entries from
                each channel to the subscriber's event stream. Note that this will wait
                until all history entries are fetched and pushed to the subscriber's
                stream. For more control use :meth:`put_subscriber_history`.

        Returns:
            A :class:`Subscriber`
        """
        channels = [channels] if isinstance(channels, str) else list(channels)
        subscriber = await self.subscribe(channels, history=history)

        try:
            yield subscriber
        finally:
            await self.unsubscribe(subscriber, channels)

    async def put_subscriber_history(
        self, subscriber: Subscriber, channels: str | Iterable[str], limit: int | None = None
    ) -> None:
        """Fetch the history of ``channels`` from the backend and put them in the
        subscriber's stream

        The events of ``channels`` the subscriber receives while the history is fetched are put after it. If the backend
        provides event IDs, the events the subscriber receives as history are not put in its stream a second time.
        """
        channels = [channels] if isinstance(channels, str) else list(channels)

        if self._max_backlog:
            limit = min(limit, self._max_backlog) if limit else self._max_backlog

        for channel in channels:
            self._held_events.setdefault((subscriber, channel), [])
        try:
            for channel in channels:
                history = await self._backend.get_history_with_ids(channel, limit)
                self._put_history(subscriber, channel, history)
        finally:
            for channel in channels:
                for _, payload in self._held_events.pop((subscriber, channel), ()):
                    subscriber.put_nowait(payload)

    def _put_history(self, subscriber: Subscriber, channel: str, history: list[tuple[Any, bytes]]) -> None:
        key = (subscriber, channel)
        held = self._held_events.pop(key, [])
        for _, entry in history:
            subscriber.put_nowait(entry)

        last_history_id = history[-1][0] if history else None
        for event_id, payload in held:
            if last_history_id is not None and event_id is not None and event_id <= last_history_id:
                continue
            last_history_id = None
            subscriber.put_nowait(payload)

        if last_history_id is None or subscriber not in self._channels.get(channel, ()):
            self._last_history_ids.pop(key, None)
        else:
            self._last_history_ids[key] = last_history_id

    def _takes_live_event(self, subscriber: Subscriber, channel: str, payload: bytes, event_id: Any) -> bool:
        key = (subscriber, channel)
        held = self._held_events.get(key)
        if held is not None:
            held.append((event_id, payload))
            return False

        last_history_id = self._last_history_ids.get(key)
        if last_history_id is None:
            return True
        if event_id is not None and event_id <= last_history_id:
            return False
        del self._last_history_ids[key]
        return True

    async def _ws_handler_func(self, channel_name: FromPath[str], socket: WebSocket) -> None:
        await socket.accept()

        async def send_text(data: bytes) -> None:
            try:
                await socket.send_text(data)
            except UnicodeDecodeError as exc:
                if exc.object != data:
                    raise
                logger.warning("Skipping an event of channel %r: it cannot be sent as text", channel_name)

        on_event: EventCallback = send_text if self._socket_send_mode == "text" else socket.send_bytes

        subscriber = await self._subscribe(
            channel_name, send_history=self._handler_should_send_history, history_limit=self._history_limit
        )
        try:
            # use the background task, so we can block on receive(), breaking the loop when a connection closes
            async with subscriber.run_in_background(on_event, join=False):
                while (await socket.receive())["type"] != "websocket.disconnect":
                    continue
        finally:
            await self.unsubscribe(subscriber, channel_name)

    def _create_ws_handler_func(self, channel_name: str) -> Callable[[WebSocket], Awaitable[None]]:
        async def ws_handler_func(socket: WebSocket) -> None:
            await self._ws_handler_func(channel_name=channel_name, socket=socket)

        return ws_handler_func

    async def _pub_worker(self) -> None:
        while self._pub_queue:
            data, channels = await self._pub_queue.get()
            try:
                await self._backend.publish(data, channels)
            except Exception:
                logger.exception("Error while publishing to channels %s", channels)
            finally:
                self._pub_queue.task_done()

    async def _sub_worker(self) -> None:
        yield_every = self._max_backlog
        events_since_yield = 0
        async for channel, payload, event_id in self._backend.stream_events_with_ids():
            subscribers: Iterable[Subscriber] = self._channels.get(channel, ())
            if self._held_events or self._last_history_ids:
                subscribers = [s for s in subscribers if self._takes_live_event(s, channel, payload, event_id)]
            for subscriber in subscribers:
                subscriber.put_nowait(payload)
            if yield_every:
                events_since_yield += 1
                if events_since_yield >= yield_every:
                    events_since_yield = 0
                    await asyncio.sleep(0)

    async def _run_sub_worker(self) -> None:
        """Run :meth:`_sub_worker`, starting it again after ``backend_retry_delay`` seconds whenever it raises."""
        last_error: str | None = None
        while True:
            try:
                await self._sub_worker()
            except Exception as exc:
                if repr(exc) == last_error:
                    logger.warning("Error while receiving events from the channels backend: %r", exc)
                else:
                    logger.exception("Error while receiving events from the channels backend")
                last_error = repr(exc)
            else:
                return
            await asyncio.sleep(self._backend_retry_delay)

    async def _on_startup(self) -> None:
        await self._backend.on_startup()
        self._pub_queue = Queue()
        self._pub_task = create_task(self._pub_worker())
        self._sub_task = create_task(self._run_sub_worker())
        if channels := list(self._channels):
            await self._backend.subscribe(channels)
            self._backend_channels.update(channels)

    async def _on_shutdown(self) -> None:
        if self._pub_queue:
            await self._pub_queue.join()
            self._pub_queue = None

        await asyncio.gather(
            *[
                subscriber.stop(join=False)
                for subscribers in self._channels.values()
                for subscriber in subscribers
                if subscriber.is_running
            ]
        )

        if self._sub_task:
            self._sub_task.cancel()
            with suppress(CancelledError):
                await self._sub_task
            self._sub_task = None

        if self._pub_task:
            self._pub_task.cancel()
            with suppress(CancelledError):
                await self._pub_task
            self._pub_task = None

        await self._backend.on_shutdown()

    async def __aenter__(self) -> ChannelsPlugin:
        await self._on_startup()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self._on_shutdown()
