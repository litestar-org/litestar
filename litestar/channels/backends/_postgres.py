from __future__ import annotations

from typing import TYPE_CHECKING

from litestar.channels.plugin import ChannelsException

if TYPE_CHECKING:
    from collections.abc import Iterable

_MAX_CHANNEL_NAME_LENGTH = 63
_MAX_DISPLAYED_CHANNEL_NAME_LENGTH = 12


def validate_channel_names(channels: Iterable[str]) -> None:
    """Raise a :exc:`ChannelsException` for a channel name PostgreSQL would truncate.

    PostgreSQL truncates identifiers, including channel names, to 63 bytes, and a name sent as an identifier
    ends at its first NUL character. A truncated name is a different channel, shared by all names truncated to
    it.
    """
    for channel in channels:
        if len(channel.encode()) > _MAX_CHANNEL_NAME_LENGTH:
            raise ChannelsException(
                f"Channel name {_display(channel)} is longer than the {_MAX_CHANNEL_NAME_LENGTH} bytes supported by "
                "PostgreSQL"
            )
        if "\x00" in channel:
            raise ChannelsException(f"Channel name {_display(channel)} contains a NUL character")


def _display(channel: str) -> str:
    if len(channel) <= _MAX_DISPLAYED_CHANNEL_NAME_LENGTH:
        return repr(channel)
    return f"{channel[:_MAX_DISPLAYED_CHANNEL_NAME_LENGTH]!r}..."
