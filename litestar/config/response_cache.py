from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from typing import TYPE_CHECKING, Any, final
from urllib.parse import urlencode

from litestar.enums import HttpMethod
from litestar.status_codes import (
    HTTP_200_OK,
    HTTP_300_MULTIPLE_CHOICES,
    HTTP_301_MOVED_PERMANENTLY,
    HTTP_308_PERMANENT_REDIRECT,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from litestar import Litestar
    from litestar.connection import Request
    from litestar.stores.base import Store
    from litestar.types import CacheKeyBuilder, HTTPScope

__all__ = ("CACHE_FOREVER", "ResponseCacheConfig", "default_cache_key_builder")


DEFAULT_STORE_MAX_SIZE = 100 * 1024 * 1024
DEFAULT_STORE_MAX_ENTRIES = 100_000


@final
class CACHE_FOREVER:  # noqa: N801
    """Sentinel value indicating that a cached response should be stored without an expiration, explicitly skipping the
    default expiration
    """


def default_cache_key_builder(request: Request[Any, Any, Any]) -> str:
    """Given a request object, returns a cache key by combining
    the request method and path with the sorted query params.

    Args:
        request: request used to generate cache key.

    Returns:
        A combination of url path and query parameters
    """
    query_params: list[tuple[str, Any]] = list(request.query_params.dict().items())
    query_params.sort(key=lambda x: x[0])
    return request.method + request.url.path + urlencode(query_params, doseq=True)


async def _build_cache_key(request: Request[Any, Any, Any], key_builder: CacheKeyBuilder) -> str:
    """Return the cache key of a request.

    The key of a ``QUERY`` request includes a digest of the request content and of its media type, parameters and
    content coding, which identify the request.

    Args:
        request: The request to build the cache key of.
        key_builder: The cache key builder to use.

    Returns:
        The cache key.
    """
    key = key_builder(request)
    if request.method == HttpMethod.QUERY:
        media_type, options = request.content_type
        metadata = [media_type, *(f"{name}={value}" for name, value in sorted(options.items()))]
        metadata.append(request.headers.get("content-encoding", "").strip().lower())
        digest = sha256("\n".join(metadata).encode() + b"\n" + await request.body()).hexdigest()
        key = f"{key}::{digest}"
    return key


def default_do_cache_predicate(_: HTTPScope, status_code: int) -> bool:
    """Given a status code, returns a boolean indicating whether the response should be cached.

    Args:
        _: ASGI scope.
        status_code: status code of the response.

    Returns:
        A boolean indicating whether the response should be cached.
    """
    return HTTP_200_OK <= status_code < HTTP_300_MULTIPLE_CHOICES or status_code in (
        HTTP_301_MOVED_PERMANENTLY,
        HTTP_308_PERMANENT_REDIRECT,
    )


@dataclass
class ResponseCacheConfig:
    """Configuration for response caching.

    To enable response caching, pass an instance of this class to :class:`Litestar <.app.Litestar>` using the
    ``response_cache_config`` key.
    """

    default_expiration: int | None = 60
    """Default cache expiration in seconds used when a route handler is configured with ``cache=True``."""
    key_builder: CacheKeyBuilder = field(default=default_cache_key_builder)
    """:class:`CacheKeyBuilder <.types.CacheKeyBuilder>`. Defaults to :func:`default_cache_key_builder`."""
    store: str = "response_cache"
    """Name of the :class:`Store <.stores.base.Store>` to use."""
    cache_response_filter: Callable[[HTTPScope, int], bool] = field(default=default_do_cache_predicate)
    """A callable that receives connection scope and a status code, and returns a boolean indicating whether the
    response should be cached."""

    def get_store_from_app(self, app: Litestar) -> Store:
        """Get the store defined in :attr:`store` from an :class:`Litestar <.app.Litestar>` instance."""
        return app.stores.get(self.store)
