import asyncio
from collections.abc import Awaitable
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Final

from litestar.exceptions import ClientDisconnect
from litestar.types.empty import Empty

if TYPE_CHECKING:
    from litestar.connection import Request

__all__ = ("call_until_disconnect",)

LISTEN_DELAY: Final = 0.05


def _is_body_unread(request: "Request[Any, Any, Any]") -> bool:
    state = request._connection_state
    return request.is_connected and state.body is Empty and (state.form is Empty or not state.form)


def _is_body_expected(request: "Request[Any, Any, Any]") -> bool:
    if "transfer-encoding" in request.headers:
        return True
    if (content_length := request.headers.get("content-length")) is not None:
        return content_length != "0"
    return not request.scope["http_version"].startswith("1") and request.method not in {"GET", "HEAD"}


async def _listen(request: "Request[Any, Any, Any]", scope: asyncio.Timeout) -> None:
    while (is_unread := _is_body_unread(request)) and _is_body_expected(request):
        await asyncio.sleep(LISTEN_DELAY)
    with suppress(ClientDisconnect):
        if is_unread:
            await request.body()
        if (await request.receive())["type"] != "http.disconnect":
            return
    app_context = request.app.dependency_context
    while app_context is not None and any(slot.running for slot in app_context._slots.values()):
        await asyncio.sleep(LISTEN_DELAY)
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
            raise ClientDisconnect("client disconnected") from None
        raise
