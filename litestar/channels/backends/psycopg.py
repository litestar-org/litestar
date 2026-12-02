from __future__ import annotations

import asyncio
from collections import deque
from contextlib import AsyncExitStack, suppress
from typing import TYPE_CHECKING, Any

from psycopg import AsyncConnection
from psycopg.sql import SQL, Identifier

from litestar.channels.backends._postgres import validate_channel_names
from litestar.channels.backends.base import ChannelsBackend

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterable

_LISTEN_POLL_INTERVAL = 0.1
"""Duration of a single ``notifies()`` pass, after which the listener re-checks whether to stop."""

_STOP_LISTENER_TIMEOUT = 5.0
"""How long to wait for the listener to stop on its own before falling back to cancellation."""


class PsycoPgChannelsBackend(ChannelsBackend):
    _listener_conn: AsyncConnection[Any]

    def __init__(self, pg_dsn: str) -> None:
        self._pg_dsn = pg_dsn
        self._subscribed_channels: set[str] = set()
        self._exit_stack = AsyncExitStack()
        self._listener_lock = asyncio.Lock()
        self._listener_task: asyncio.Task[None] | None = None
        self._event_queue: asyncio.Queue[tuple[str, bytes] | Exception] = asyncio.Queue()
        self._pending_changes: deque[tuple[bool, set[str], asyncio.Future[None]]] = deque()
        self._stop_listening = False

    async def on_startup(self) -> None:
        self._exit_stack = AsyncExitStack()
        self._event_queue = asyncio.Queue()
        self._listener_conn = await AsyncConnection[Any].connect(self._pg_dsn, autocommit=True)
        await self._exit_stack.enter_async_context(self._listener_conn)
        self._start_listener()

    async def on_shutdown(self) -> None:
        async with self._listener_lock:
            await self._stop_listener()
            self._subscribed_channels.clear()
            await self._exit_stack.aclose()

    async def publish(self, data: bytes, channels: Iterable[str]) -> None:
        dec_data = data.decode("utf-8")
        channels = list(channels)
        validate_channel_names(channels)
        async with await AsyncConnection[Any].connect(self._pg_dsn, autocommit=True) as conn:
            for channel in channels:
                await conn.execute(SQL("NOTIFY {channel}, {data}").format(channel=Identifier(channel), data=dec_data))

    async def subscribe(self, channels: Iterable[str]) -> None:
        requested_channels = set(channels)
        validate_channel_names(requested_channels)
        await self._change_subscriptions(requested_channels, listen=True)

    async def unsubscribe(self, channels: Iterable[str]) -> None:
        await self._change_subscriptions(set(channels), listen=False)

    async def _change_subscriptions(self, channels: set[str], *, listen: bool) -> None:
        """``LISTEN`` to or ``UNLISTEN`` from ``channels``.

        While the listener is running, it owns the connection: the change is handed to it and applied, together
        with all other changes requested in the meantime, between two ``notifies()`` passes.
        """
        async with self._listener_lock:
            listener_task = self._listener_task
            if listener_task is None or listener_task.done():
                has_effect = bool(self._channels_to_change(channels, listen=listen))
                await self._apply_change(channels, listen=listen)
                if listener_task is not None and has_effect:
                    self._start_listener()
                return
            if not self._pending_changes and not self._channels_to_change(channels, listen=listen):
                return
            applied: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._pending_changes.append((listen, channels, applied))
        await applied

    def _channels_to_change(self, channels: set[str], *, listen: bool) -> set[str]:
        return channels - self._subscribed_channels if listen else channels & self._subscribed_channels

    async def _apply_change(self, channels: set[str], *, listen: bool) -> None:
        for channel in self._channels_to_change(channels, listen=listen):
            if listen:
                await self._listener_conn.execute(SQL("LISTEN {channel}").format(channel=Identifier(channel)))
                self._subscribed_channels.add(channel)
            else:
                await self._listener_conn.execute(SQL("UNLISTEN {channel}").format(channel=Identifier(channel)))
                self._subscribed_channels.remove(channel)

    async def _apply_pending_changes(self) -> None:
        for _ in range(len(self._pending_changes)):
            listen, channels, applied = self._pending_changes[0]
            if not applied.done():
                try:
                    await self._apply_change(channels, listen=listen)
                except Exception as exc:  # noqa: BLE001 - raised by the call that requested the change
                    if not applied.done():
                        applied.set_exception(exc)
                else:
                    if not applied.done():
                        applied.set_result(None)
            self._pending_changes.popleft()

    async def stream_events(self) -> AsyncGenerator[tuple[str, bytes], None]:
        while True:
            event = await self._event_queue.get()
            if isinstance(event, Exception):
                raise event
            if event[0] in self._subscribed_channels:
                yield event

    async def get_history(self, channel: str, limit: int | None = None) -> list[bytes]:
        raise NotImplementedError()

    def _start_listener(self) -> None:
        self._stop_listening = False
        self._listener_task = asyncio.create_task(self._listen())

    async def _stop_listener(self) -> None:
        if self._listener_task is None:
            return
        self._stop_listening = True
        try:
            async with asyncio.timeout(_STOP_LISTENER_TIMEOUT):
                await self._listener_task
        except TimeoutError:
            self._listener_task.cancel()
            with suppress(asyncio.CancelledError, TimeoutError):
                async with asyncio.timeout(_STOP_LISTENER_TIMEOUT):
                    await self._listener_task
        self._listener_task = None
        self._drop_pending_changes()

    async def _listen(self) -> None:
        try:
            while not self._stop_listening:
                async for notify in self._listener_conn.notifies(timeout=_LISTEN_POLL_INTERVAL):
                    self._event_queue.put_nowait((notify.channel, notify.payload.encode("utf-8")))
                await self._apply_pending_changes()
            while self._pending_changes:
                await self._apply_pending_changes()
        except asyncio.CancelledError:
            self._drop_pending_changes()
            raise
        except Exception as exc:  # noqa: BLE001 - listener failures are forwarded to stream consumers
            self._event_queue.put_nowait(exc)
            self._drop_pending_changes(exc)

    def _drop_pending_changes(self, exc: Exception | None = None) -> None:
        for _, _, applied in self._pending_changes:
            if not applied.done():
                applied.set_exception(exc or RuntimeError("The listener stopped before the change was applied"))
        self._pending_changes.clear()
