from __future__ import annotations

import re
from collections import defaultdict
from functools import lru_cache
from re import Pattern
from traceback import format_exc
from typing import TYPE_CHECKING, Any

from litestar._asgi.routing_trie import validate_node
from litestar._asgi.routing_trie.mapping import add_route_to_trie
from litestar._asgi.routing_trie.traversal import parse_path_to_route
from litestar._asgi.routing_trie.types import create_node
from litestar._asgi.utils import get_route_handlers, is_valid_host
from litestar.exceptions import ClientException, ImproperlyConfiguredException
from litestar.utils import normalize_path
from litestar.utils.scope.state import ScopeState

if TYPE_CHECKING:
    from litestar._asgi.routing_trie.types import RouteTrieNode
    from litestar.app import Litestar
    from litestar.routes import ASGIRoute, HTTPRoute, WebSocketRoute
    from litestar.routes.base import BaseRoute
    from litestar.types import (
        ASGIApp,
        ExceptionHandlersMap,
        LifeSpanReceive,
        LifeSpanSend,
        LifeSpanShutdownCompleteEvent,
        LifeSpanShutdownFailedEvent,
        LifeSpanStartupCompleteEvent,
        LifeSpanStartupFailedEvent,
        Method,
        Receive,
        RouteHandlerType,
        Scope,
        Send,
    )

__all__ = ("ASGIRouter",)


class ASGIRouter:
    """Litestar ASGI router.

    Handling both the ASGI lifespan events and routing of connection requests.
    """

    __slots__ = (
        "_app_exception_handlers",
        "_mount_paths_regex",
        "_mount_routes",
        "_plain_routes",
        "_registered_routes",
        "_static_routes",
        "_trie_initialized",
        "app",
        "handle_routing",
        "root_route_map_node",
        "route_handler_index",
        "route_mapping",
    )

    def __init__(self, app: Litestar) -> None:
        """Initialize ``ASGIRouter``.

        Args:
            app: The Litestar app instance
        """
        self._app_exception_handlers: ExceptionHandlersMap = app.exception_handlers
        self._mount_paths_regex: Pattern | None = None
        self._mount_routes: dict[str, RouteTrieNode] = {}
        self._plain_routes: set[str] = set()
        self._registered_routes: set[HTTPRoute | WebSocketRoute | ASGIRoute] = set()
        self._trie_initialized = False
        self.app = app
        # The routing cache is created per instance: a class-level lru_cache would
        # act as a GC root keeping every router (and through it, every app) alive
        # forever. See https://github.com/litestar-org/litestar/issues/4876
        self.handle_routing = lru_cache(1024)(self._handle_routing)
        self.root_route_map_node: RouteTrieNode = create_node()
        self.route_handler_index: dict[str, RouteHandlerType] = {}
        self.route_mapping: dict[str, list[BaseRoute]] = defaultdict(list)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """ASGI callable.

        The main entry point to the Router class.
        """
        scope.setdefault("path_params", {})

        try:
            asgi_app, route_handler, scope["path"], scope["path_params"], path_template, is_asgi_route = (
                self.resolve_route(scope)
            )
        except Exception:
            ScopeState.from_scope(scope).exception_handlers = self._app_exception_handlers
            raise
        else:
            ScopeState.from_scope(scope).exception_handlers = route_handler.exception_handlers
            scope["route_handler"] = route_handler
            scope["path_template"] = path_template

        if is_asgi_route and not route_handler._injection_setup.takes_dependencies:
            # nothing is resolved in a context: none of the handler's callables takes dependencies
            await asgi_app(scope, receive, send)
            return

        app_context = self.app.dependency_context
        if app_context is None and self.app.dependency_registry is not None:
            raise RuntimeError(
                f"Cannot handle the request to {scope['path']!r}: the lifespan of the app is not running"
            )
        async with route_handler._create_di_request_context(app_context, scope):
            await asgi_app(scope, receive, send)

    def resolve_route(self, scope: Scope) -> tuple[ASGIApp, RouteHandlerType, str, dict[str, Any], str, bool]:
        """Route a request without modifying its scope.

        Args:
            scope: The ASGI connection scope.

        Returns:
            The ASGI app, route handler, resolved path, path parameters, route template, and whether the route is an
            ASGI route.

        Raises:
            ClientException: If the host header is invalid.
            NotFoundException: If no route matches the path.
            MethodNotAllowedException: If the matched route does not support the method.
        """
        path = scope["path"]
        root_path = scope.get("root_path", "").rstrip("/")
        if root_path and (path == root_path or path.startswith(f"{root_path}/")):
            path = path[len(root_path) :]

        try:
            host = next((value for name, value in scope["headers"] if name == b"host"), None)
            if host is not None and not is_valid_host(host):
                raise ClientException("Invalid host header")
        except KeyError:
            pass

        return self.handle_routing(path=normalize_path(path), method=scope.get("method"))

    def _handle_routing(
        self, path: str, method: Method | None
    ) -> tuple[ASGIApp, RouteHandlerType, str, dict[str, Any], str, bool]:
        """Handle routing for a given path / method combo. This method is meant to allow easy caching.

        The cached version of this method is available as ``self.handle_routing``,
        set up in ``__init__``.

        Args:
            path: The path of the request.
            method: The scope's method, if any.

        Returns:
            A tuple composed of the ASGIApp of the route, the route handler instance, the resolved and normalized path,
            any parsed path params, the path template, and whether the route is an ASGI route.
        """
        return parse_path_to_route(
            mount_paths_regex=self._mount_paths_regex,
            mount_routes=self._mount_routes,
            path=path,
            plain_routes=self._plain_routes,
            root_node=self.root_route_map_node,
            method=method,
        )

    def _store_handler_to_route_mapping(self, route: BaseRoute) -> None:
        """Store the mapping of route handlers to routes and to route handler names.

        Args:
            route: A Route instance.

        Returns:
            None
        """

        for handler in get_route_handlers(route):
            if handler.name in self.route_handler_index and str(self.route_handler_index[handler.name]) != str(handler):
                raise ImproperlyConfiguredException(
                    f"route handler names must be unique - {handler.name} is not unique."
                )
            identifier = handler.name or str(handler)
            self.route_mapping[identifier].append(route)
            self.route_handler_index[identifier] = handler

    def construct_routing_trie(self) -> None:
        """Create a map of the app's routes.

        This map is used in the asgi router to route requests.
        """
        if self._trie_initialized:  # pragma: no cover
            self._mount_paths_regex = None
            self._mount_routes = {}
            self._plain_routes = set()
            self._registered_routes = set()
            self.root_route_map_node = create_node()
            self.route_handler_index = {}
            self.route_mapping = defaultdict(list)

        for route in self.app.routes:
            add_route_to_trie(
                app=self.app,
                mount_routes=self._mount_routes,
                plain_routes=self._plain_routes,
                root_node=self.root_route_map_node,
                route=route,
            )
            self._store_handler_to_route_mapping(route)
            self._registered_routes.add(route)

        validate_node(node=self.root_route_map_node)
        if self._mount_routes:
            self._mount_paths_regex = re.compile(
                "|".join(
                    "/" if path == "/" else rf"{re.escape(path)}(?=/|\Z)"
                    for path in sorted(self._mount_routes, key=len, reverse=True)
                )
            )

    async def lifespan(self, receive: LifeSpanReceive, send: LifeSpanSend) -> None:
        """Handle the ASGI "lifespan" event on application startup and shutdown.

        Args:
            receive: The ASGI receive function.
            send: The ASGI send function.

        Returns:
            None.
        """
        shutdown_event: LifeSpanShutdownCompleteEvent = {"type": "lifespan.shutdown.complete"}
        startup_event: LifeSpanStartupCompleteEvent = {"type": "lifespan.startup.complete"}

        await receive()

        started = False
        try:
            async with self.app.lifespan():
                await send(startup_event)
                started = True
                await receive()

        except BaseException as e:
            formatted_exception = format_exc()
            failure_message: LifeSpanStartupFailedEvent | LifeSpanShutdownFailedEvent

            if started:
                failure_message = {"type": "lifespan.shutdown.failed", "message": formatted_exception}
            else:
                failure_message = {"type": "lifespan.startup.failed", "message": formatted_exception}

            await send(failure_message)
            raise e

        await send(shutdown_event)
