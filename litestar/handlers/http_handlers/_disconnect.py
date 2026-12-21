import asyncio
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, Final

from litestar.exceptions import LitestarException
from litestar.types.empty import Empty

if TYPE_CHECKING:
    from litestar.connection import Request

__all__ = ("ClientDisconnect", "call_until_disconnect")

LISTEN_DELAY: Final = 0.05


class ClientDisconnect(LitestarException):
    """The client disconnected while the handler was running."""


def _is_body_pending(request: "Request[Any, Any, Any]") -> bool:
    state = request._connection_state
    if not request.is_connected or state.body is not Empty:
        return False
    if state.form is not Empty and state.form:
        return False
    if "transfer-encoding" in request.headers:
        return True
    if (content_length := request.headers.get("content-length")) is not None:
        return content_length != "0"
    return not request.scope["http_version"].startswith("1") and request.method not in {"GET", "HEAD"}


async def _listen(request: "Request[Any, Any, Any]", scope: asyncio.Timeout) -> None:
    while _is_body_pending(request):
        await asyncio.sleep(LISTEN_DELAY)
    if request.is_connected and request._connection_state.body is Empty:
        request._body = request._connection_state.body = b""
    while (await request.receive())["type"] != "http.disconnect":
        pass
    scope.reschedule(asyncio.get_running_loop().time())


async def call_until_disconnect(request: "Request[Any, Any, Any]", handler_call: Awaitable[Any]) -> Any:
    """Await ``handler_call``, cancelling it once if the client disconnects.

    Listening starts after :data:`LISTEN_DELAY` seconds, once the request body has been read.

    Raises:
        ClientDisconnect: If the call was cancelled because of a disconnect.
    """
    loop = asyncio.get_running_loop()
    scope = asyncio.timeout(None)
    listener: asyncio.Task[None] | None = None

    def start_listener() -> None:
        nonlocal listener
        listener = loop.create_task(_listen(request, scope))

    try:
        async with scope:
            timer = loop.call_later(LISTEN_DELAY, start_listener)
            try:
                return await handler_call
            finally:
                timer.cancel()
                if listener is not None:
                    listener.cancel()
                    await asyncio.wait((listener,))
    except TimeoutError:
        if scope.expired():
            raise ClientDisconnect from None
        raise
