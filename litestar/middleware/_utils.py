from __future__ import annotations

import re
from re import Pattern
from typing import TYPE_CHECKING, Any

from litestar.enums import ScopeType
from litestar.exceptions import ImproperlyConfiguredException

__all__ = (
    "build_exclude_bypass",
    "build_exclude_path_pattern",
    "should_bypass_middleware",
    "should_bypass_operation",
)

from litestar.utils.warnings import warn_middleware_excluded_on_all_routes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from litestar.types import Method, Scope, Scopes


def build_exclude_path_pattern(
    *,
    exclude: str | Iterable[str] | None = None,
    middleware_cls: type | None = None,
    warn: bool = True,
) -> Pattern | None:
    """Build single path pattern from list of patterns to opt-out from middleware processing.

    Args:
        exclude: A pattern or a list of patterns.
        middleware_cls: Middleware class this is being called from - used for creating
            more informative warnings
        warn: Whether to warn if the pattern matches all paths.

    Returns:
        An optional pattern to match against scope["path"] to opt-out from middleware processing.
    """
    if not exclude:
        return None

    try:
        pattern = re.compile("|".join(exclude)) if not isinstance(exclude, str) else re.compile(exclude)
        if warn and pattern.match("/") and pattern.match("/982c7064-6ac7-44b7-9be5-07a2ff6d8a92"):
            # match a UUID to ensure that it matches paths greedily and not just a literal /
            warn_middleware_excluded_on_all_routes(pattern, middleware_cls=middleware_cls)
        return pattern

    except re.error as e:  # pragma: no cover
        raise ImproperlyConfiguredException(
            "Unable to compile exclude patterns for middleware. Please make sure you passed a valid regular expression."
        ) from e


def build_exclude_bypass(
    exclude: str | Iterable[str] | None,
    *,
    middleware_cls: type | None = None,
    also: Callable[[Scope], bool] | None = None,
) -> Callable[[Scope], bool] | None:
    """Build a ``should_bypass_for_scope`` callable matching ``exclude`` against the request path.

    Args:
        exclude: A pattern or a list of patterns.
        middleware_cls: Middleware class this is being called from - used for creating
            more informative warnings
        also: An existing bypass callable to combine with; the result bypasses if either matches.

    Returns:
        A callable receiving the scope, or ``also`` if no pattern is given.
    """
    if not exclude:
        return also

    pattern = build_exclude_path_pattern(exclude=exclude, middleware_cls=middleware_cls)
    if pattern is None:  # pragma: no cover
        return also

    if also is None:
        return lambda scope: match_exclude_path(pattern, scope)
    return lambda scope: also(scope) or match_exclude_path(pattern, scope)


def match_exclude_path(exclude_path_pattern: Pattern, scope: Scope) -> bool:
    return bool(
        exclude_path_pattern.findall(
            scope["raw_path"].decode()
            if getattr(scope.get("route_handler", None), "is_mount", False)
            else scope["path"]
        )
    )


def should_bypass_middleware(
    *,
    exclude_http_methods: Sequence[Method] | None = None,
    exclude_opt_key: str | None = None,
    exclude_path_pattern: Pattern | None = None,
    scope: Scope,
    scopes: Scopes,
) -> bool:
    """Determine whether a middleware should be bypassed.

    Args:
        exclude_http_methods: A sequence of http methods that do not require authentication.
        exclude_opt_key: Key in ``opt`` with which a route handler can "opt-out" of a middleware.
        exclude_path_pattern: If this pattern matches scope["path"], the middleware should be bypassed.
        scope: The ASGI scope.
        scopes: A set with the ASGI scope types that are supported by the middleware.

    Returns:
        A boolean indicating if a middleware should be bypassed
    """
    if scope["type"] not in scopes:
        return True

    if (
        exclude_opt_key
        and (route_handler := scope.get("route_handler")) is not None
        and route_handler.opt.get(exclude_opt_key)
    ):
        return True

    if exclude_http_methods and scope.get("method") in exclude_http_methods:
        return True

    return exclude_path_pattern is not None and match_exclude_path(exclude_path_pattern, scope)


def should_bypass_operation(
    *,
    http_method: str,
    path: str,
    opt: Mapping[str, Any],
    exclude_http_methods: Sequence[Method] | None = None,
    exclude_opt_key: str | None = None,
    exclude_path_pattern: Pattern | None = None,
    scopes: Scopes | None = None,
) -> bool:
    """Return ``True`` when every request to an operation bypasses the middleware.

    Checks ``exclude_path_pattern`` only for paths without parameters, where the runtime
    request path equals ``path``.
    """
    return (
        bool(scopes and ScopeType.HTTP not in scopes)
        or bool(exclude_opt_key and opt.get(exclude_opt_key))
        or bool(exclude_http_methods and http_method in exclude_http_methods)
        or bool(exclude_path_pattern and "{" not in path and exclude_path_pattern.findall(path))
    )
