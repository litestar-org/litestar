from typing import TYPE_CHECKING, NamedTuple

from msgspec import DecodeError
from msgspec.msgpack import Decoder, encode

from litestar.response import Response
from litestar.response.base import ASGIResponse
from litestar.response.streaming import ASGIStreamingResponse

if TYPE_CHECKING:
    from litestar.background_tasks import BackgroundTask, BackgroundTasks
    from litestar.connection import Request
    from litestar.handlers.http_handlers import HTTPRouteHandler
    from litestar.types import ASGIApp

__all__ = (
    "create_cache_entry",
    "get_cache_entry",
    "get_cache_key",
    "is_cacheable",
    "response_from_cache_entry",
    "store_cache_entry",
)


class CacheEntry(NamedTuple):
    """A cached response."""

    status_code: int
    media_type: str
    encoding: str
    headers: dict[str, str]
    body: bytes


_cache_entry_decoder: Decoder[CacheEntry] = Decoder(CacheEntry)


def get_cache_key(handler: "HTTPRouteHandler", request: "Request") -> str:
    """Return the key ``request`` is cached under."""
    return (handler.cache_key_builder or request.app.response_cache_config.key_builder)(request)


def is_cacheable(response: Response) -> bool:
    """Return whether ``response`` can be rendered into a cache entry."""
    return (
        response.is_cacheable
        and not response.cookies
        and all(name.lower() != "set-cookie" for name in response.headers)
    )


def create_cache_entry(response: Response, asgi_response: "ASGIApp") -> CacheEntry | None:
    """Return the cache entry for ``asgi_response``, the result of calling ``to_asgi_response`` on ``response``
    without the headers and cookies of the route handler, or ``None`` if it cannot be cached.
    """
    if (
        not isinstance(asgi_response, ASGIResponse)
        or isinstance(asgi_response, ASGIStreamingResponse)
        or asgi_response._encoded_cookies
        or "set-cookie" in asgi_response.headers
    ):
        return None

    headers = {name: str(value) for name, value in response.headers.items()}
    own_header_names = {name.lower() for name in headers}
    for name, value in asgi_response.headers.items():
        if name not in own_header_names and name not in ("content-type", "content-length"):
            headers[name] = value

    media_type = asgi_response.headers.get("content-type", "")
    if media_type.startswith("text/"):
        media_type = media_type.removesuffix(f"; charset={asgi_response.encoding}")
    return CacheEntry(
        status_code=asgi_response.status_code,
        media_type=media_type,
        encoding=asgi_response.encoding,
        headers=headers,
        body=asgi_response.body,
    )


def response_from_cache_entry(
    cache_entry: CacheEntry, background: "BackgroundTask | BackgroundTasks | None" = None
) -> Response[bytes]:
    """Build the response for ``cache_entry``."""
    return Response(
        cache_entry.body,
        status_code=cache_entry.status_code,
        media_type=cache_entry.media_type or None,
        encoding=cache_entry.encoding,
        headers=cache_entry.headers,
        background=background,
    )


async def get_cache_entry(request: "Request", cache_key: str) -> CacheEntry | None:
    """Return the cache entry stored under ``cache_key``, if a valid one exists."""
    store = request.app.response_cache_config.get_store_from_app(request.app)
    if not (cached := await store.get(cache_key)):
        return None

    try:
        return _cache_entry_decoder.decode(cached)
    except DecodeError:
        return None


async def store_cache_entry(
    handler: "HTTPRouteHandler", request: "Request", cache_key: str, cache_entry: CacheEntry
) -> None:
    """Store ``cache_entry`` under ``cache_key`` if the ``cache_response_filter`` accepts its status code."""
    cache_config = request.app.response_cache_config
    if not cache_config.cache_response_filter(request.scope, cache_entry.status_code):
        return

    cache = handler.cache
    await cache_config.get_store_from_app(request.app).set(
        cache_key,
        encode(cache_entry),
        expires_in=cache_config.default_expiration if cache is True else cache if isinstance(cache, int) else None,
    )
