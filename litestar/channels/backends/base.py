from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterable


class ChannelsBackend(ABC):
    @abstractmethod
    async def on_startup(self) -> None:
        """Called by the plugin on application startup"""
        ...

    @abstractmethod
    async def on_shutdown(self) -> None:
        """Called by the plugin on application shutdown"""
        ...

    @abstractmethod
    async def publish(self, data: bytes, channels: Iterable[str]) -> None:
        """Publish the message ``data`` to all ``channels``"""
        ...

    @abstractmethod
    async def subscribe(self, channels: Iterable[str]) -> None:
        """Start listening for events on ``channels``"""
        ...

    @abstractmethod
    async def unsubscribe(self, channels: Iterable[str]) -> None:
        """Stop listening for events on ``channels``"""
        ...

    @abstractmethod
    def stream_events(self) -> AsyncGenerator[tuple[str, bytes], None]:
        """Return a generator, iterating over events of subscribed channels as they become available"""
        ...

    @abstractmethod
    async def get_history(self, channel: str, limit: int | None = None) -> list[bytes]:
        """Return the event history of ``channel``, at most ``limit`` entries"""
        ...

    async def stream_events_with_ids(self) -> AsyncGenerator[tuple[str, bytes, Any], None]:
        """Like :meth:`stream_events`, also yielding the ID of each event.

        The IDs of the events of a channel must be of the same type, increase in the order the events were published,
        and match the ones returned by :meth:`get_history_with_ids`. They let the plugin skip the events a subscriber
        already received as history. The default implementation yields ``None`` as ID, for backends that cannot provide
        one.
        """
        async for channel, data in self.stream_events():
            yield channel, data, None

    async def get_history_with_ids(self, channel: str, limit: int | None = None) -> list[tuple[Any, bytes]]:
        """Like :meth:`get_history`, returning each entry with its ID as in :meth:`stream_events_with_ids`.

        The default implementation returns ``None`` as ID, for backends that cannot provide one.
        """
        return [(None, data) for data in await self.get_history(channel, limit)]
