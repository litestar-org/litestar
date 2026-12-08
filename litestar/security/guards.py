from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any, cast, ParamSpec, TypeVar, Generic

from litestar.di.provider import InjectionTarget
from litestar.exceptions import ImproperlyConfiguredException
from litestar.utils.predicates import is_async_callable
from litestar.utils.scope.state import ScopeState
from litestar.utils.sync import AsyncCallable

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from litestar.connection import ASGIConnection
    from litestar.di import DIContext
    from litestar.handlers import BaseRouteHandler

__all__ = ("ComposableGuard", "guard")


P = ParamSpec("P")


class ComposableGuard(Generic[P]):
    """A guard whose callable takes dependencies"""

    __slots__ = ("_call", "_fn", "_injection_target", "__dict__")

    def __init__(self, fn: Callable[P, Awaitable[None] | None], sync_to_thread: bool | None = None) -> None:
        """Create a guard from ``fn``.

        The parameters of ``fn`` are declared like those of a route handler function: the connection by a
        type annotation, dependencies and request parameters by their markers.

        Args:
            fn: The callable authorizing a connection
            sync_to_thread: Whether a synchronous ``fn`` runs in a worker thread
        """
        self._fn = fn
        self._call: Callable[..., Awaitable[Any]]
        if is_async_callable(fn):
            if sync_to_thread is not None:
                raise ImproperlyConfiguredException(
                    f"sync_to_thread={sync_to_thread} has no effect on {fn} because it is not a synchronous callable"
                )
            self._call = fn
        elif sync_to_thread is None:
            raise ImproperlyConfiguredException(
                f"Missing 'sync_to_thread' on synchronous callable {fn}. A synchronous callable must declare whether "
                "it needs to run in a separate thread: An undeclared blocking call would otherwise block the event loop"
            )
        elif sync_to_thread:
            self._call = AsyncCallable(fn)
        else:

            async def call_on_event_loop(*args: P.args, **kwargs: P.kwargs) -> None:
                fn(*args, **kwargs)

            self._call = call_on_event_loop
        self._injection_target: InjectionTarget | None = None

    @functools.cached_property
    def injection_target(self) -> InjectionTarget:
        """The guard's callable as an ``InjectionTarget``"""
        return InjectionTarget(self._fn)

    async def __call__(self, *args: P.args, **kwargs: P.kwargs) -> None:
        """Call the guard's callable"""
        await self._call(*args, **kwargs)

    async def authorize_connection(self, connection: ASGIConnection, route_handler: BaseRouteHandler) -> None:
        """Call the guard's callable with its dependencies, resolved in the dependency context of
        ``route_handler`` for ``connection``.

        Args:
            connection: The connection
            route_handler: The route handler the guard runs for
        """
        context = cast("DIContext", ScopeState.from_scope(connection.scope).handler_dependency_context)
        await self._call(**await context.solve_arguments(route_handler._guard_injection_targets[self]))


def guard(*, sync_to_thread: bool | None = None) -> Callable[[Callable[P, Awaitable[None] | None]], ComposableGuard[P]]:
    """A decorator wrapping the callable into a :class:`ComposableGuard`.

    Args:
        sync_to_thread: Whether a synchronous callable runs in a worker thread; see :class:`ComposableGuard`
    """

    def decorator(fn: Callable[..., Awaitable[None] | None]) -> ComposableGuard:
        return ComposableGuard(fn, sync_to_thread=sync_to_thread)

    return decorator
