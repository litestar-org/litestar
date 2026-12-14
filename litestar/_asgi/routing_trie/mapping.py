from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from litestar._asgi.routing_trie.types import (
    ASGIHandlerTuple,
    PathParameterSentinel,
    create_node,
)
from litestar._asgi.utils import wrap_in_exception_handler
from litestar.exceptions import ImproperlyConfiguredException
from litestar.types.internal_types import PathParameterDefinition

__all__ = ("add_mount_route", "add_route_to_trie", "build_route_middleware_stack", "configure_node")


if TYPE_CHECKING:
    from litestar._asgi.routing_trie.types import RouteTrieNode
    from litestar.app import Litestar
    from litestar.routes import ASGIRoute, HTTPRoute, WebSocketRoute
    from litestar.types import ASGIApp, Method, RouteHandlerType


def add_mount_route(
    current_node: RouteTrieNode,
    mount_routes: dict[str, RouteTrieNode],
    root_node: RouteTrieNode,
    route: ASGIRoute,
) -> RouteTrieNode:
    """Add a node for a mount route.

    Args:
        current_node: The current trie node that is being mapped.
        mount_routes: A dictionary mapping static routes to trie nodes.
        root_node: The root trie node.
        route: The route that is being added.

    Returns:
        A trie node.
    """

    # we need to ensure that we can traverse the map both through the full path key, e.g. "/my-route/sub-path" and
    # via the components keys ["my-route, "sub-path"]
    if route.path not in current_node.children:
        root_node = current_node
        for component in route.path_components:
            if component not in current_node.children:
                current_node.children[component] = create_node()  # type: ignore[index]
            current_node = current_node.children[component]  # type: ignore[index]

    current_node.is_mount = True

    if route.path != "/":
        mount_routes[route.path] = root_node.children[route.path] = current_node
    else:
        mount_routes[route.path] = current_node

    return current_node


def add_route_to_trie(
    app: Litestar,
    mount_routes: dict[str, RouteTrieNode],
    plain_routes: set[str],
    root_node: RouteTrieNode,
    route: HTTPRoute | WebSocketRoute | ASGIRoute,
) -> RouteTrieNode:
    """Add a new route path (e.g. '/foo/bar/{param:int}') into the route_map tree.

    Inserts non-parameter paths ('plain routes') off the tree's root
    node. For paths containing parameters, splits the path on '/' and
    nests each path segment under the previous segment's node (see
    prefix tree / trie).

    Args:
        app: The Litestar app instance.
        mount_routes: A dictionary mapping static routes to trie nodes.
        plain_routes: A set of routes that do not have path parameters.
        root_node: The root trie node.
        route: The route that is being added.

    Returns:
        A RouteTrieNode instance.
    """
    current_node = root_node
    path_type_nodes: list[RouteTrieNode] = []

    has_path_parameters = bool(route.path_parameters)

    if (route_handler := getattr(route, "route_handler", None)) and getattr(route_handler, "is_mount", False):
        current_node = add_mount_route(
            current_node=current_node,
            mount_routes=mount_routes,
            root_node=root_node,
            route=cast("ASGIRoute", route),
        )

    elif not has_path_parameters:
        plain_routes.add(route.path)
        if route.path not in root_node.children:
            current_node.children[route.path] = create_node()
        current_node = root_node.children[route.path]

    else:
        for component in route.path_components:
            if isinstance(component, PathParameterDefinition):
                current_node.is_path_param_node = True
                next_node_key: type[PathParameterSentinel] | str = PathParameterSentinel

            else:
                next_node_key = component

            if next_node_key not in current_node.children:
                current_node.children[next_node_key] = create_node()

            current_node.child_keys = set(current_node.children.keys())
            current_node = current_node.children[next_node_key]

            if isinstance(component, PathParameterDefinition) and component.type is Path:
                path_type_nodes.append(current_node)

    configure_node(route=route, app=app, node=current_node)
    for node in path_type_nodes:
        node.is_path_type = True
    return current_node


def _get_registered_path(
    node: RouteTrieNode,
    route: HTTPRoute | WebSocketRoute | ASGIRoute,
    key: Method | Literal["websocket", "asgi"],
) -> str:
    """Return the path a handler was registered with on a node.

    Args:
        node: A trie node.
        route: A route that resolves to the node.
        key: The HTTP method, or the connection type, the handler is registered for.

    Returns:
        The path of ``route``, with its path parameters replaced by those of the registered handler.
    """
    parameters = iter(node.path_parameters[key])
    return "/" + "/".join(
        component if isinstance(component, str) else f"{{{next(parameters, component).full}}}"
        for component in route.path_components
    )


def _validate_route_handlers(
    node: RouteTrieNode,
    route: HTTPRoute | WebSocketRoute | ASGIRoute,
    route_handlers: dict[Method | Literal["websocket", "asgi"], RouteHandlerType],
) -> None:
    """Ensure the handlers of a route do not conflict with the handlers registered on a node.

    Handlers for ``OPTIONS`` requests that were generated are removed from ``route_handlers`` if the node has a
    handler for these requests.

    Args:
        node: The trie node being configured.
        route: The route that is being added.
        route_handlers: The handlers of the route, by HTTP method or connection type.

    Raises:
        ImproperlyConfiguredException: If a handler is already registered on the node for the same HTTP method or
            connection type, or if a path parameter of type ``path`` is not used by all handlers of the node
    """
    from litestar.handlers.http_handlers._options import GeneratedOptionsRouteHandler

    path_parameters = tuple(route.path_parameters.values())

    for key, handler in tuple(route_handlers.items()):
        if (registered := node.asgi_handlers.get(key)) is None:
            continue
        if isinstance(registered.handler, GeneratedOptionsRouteHandler):
            continue
        if isinstance(handler, GeneratedOptionsRouteHandler):
            del route_handlers[key]
            continue
        if registered.handler is handler and node.path_parameters[key] == path_parameters:
            continue

        registered_path = _get_registered_path(node=node, route=route, key=key)
        if key == "websocket":
            message = f"WebSocket handler already registered for path {registered_path!r}"
        elif key == "asgi":
            message = f"ASGI handler already registered for path {registered_path!r}"
        else:
            message = f"Handler already registered for path {registered_path!r} and http method {key}"
        message += f": {registered.handler}"
        if registered_path != route.path:
            message += (
                f". The path {route.path!r} of {handler} is the same route, as the name and the type of a path "
                "parameter are not used to select a route"
            )
        raise ImproperlyConfiguredException(message)

    if not path_parameters or not isinstance(route.path_components[-1], PathParameterDefinition):
        return

    for key, registered_parameters in node.path_parameters.items():
        if (registered_parameters[-1].type is Path) is not (path_parameters[-1].type is Path):
            raise ImproperlyConfiguredException(
                f"The path {route.path!r} is the same route as {_get_registered_path(node=node, route=route, key=key)!r} "
                f"of {node.asgi_handlers[key].handler}, but only one of them uses a path parameter of type 'path'. "
                "This type has to be used by all route handlers of a route or by none"
            )


def configure_node(
    app: Litestar,
    route: HTTPRoute | WebSocketRoute | ASGIRoute,
    node: RouteTrieNode,
) -> None:
    """Set required attributes and route handlers on route_map tree node.

    Args:
        app: The Litestar app instance.
        route: The route that is being added.
        node: The trie node being configured.

    Raises:
        ImproperlyConfiguredException: If a handler is already registered on the node for the same HTTP method,
            or for WebSocket or ASGI connections

    Returns:
        None
    """
    from litestar.routes import HTTPRoute, WebSocketRoute

    route_handlers: dict[Method | Literal["websocket", "asgi"], RouteHandlerType] = {}
    should_validate = True
    if isinstance(route, HTTPRoute):
        route_handlers.update(route.route_handler_map.items())
    elif isinstance(route, WebSocketRoute):
        route_handlers["websocket"] = route.route_handler
    else:
        route_handlers["asgi"] = route.route_handler
        should_validate = not route.route_handler.is_mount

    if should_validate:
        _validate_route_handlers(node=node, route=route, route_handlers=route_handlers)

    path_parameters = tuple(route.path_parameters.values())

    node.path_template = route.path_format
    if not node.path_parameters:
        node.path_parameters = {}

    for key, handler in route_handlers.items():
        node.asgi_handlers[key] = ASGIHandlerTuple(
            asgi_app=build_route_middleware_stack(app=app, route=route, route_handler=handler),
            handler=handler,
        )
        node.path_parameters[key] = path_parameters

    if "asgi" in route_handlers:
        node.is_asgi = True


def build_route_middleware_stack(
    app: Litestar,
    route: HTTPRoute | WebSocketRoute | ASGIRoute,
    route_handler: RouteHandlerType,
) -> ASGIApp:
    """Construct a middleware stack that serves as the point of entry for each route.

    Args:
        app: The Litestar app instance.
        route: The route that is being added.
        route_handler: The route handler that is being wrapped.

    Returns:
        An ASGIApp that is composed of a "stack" of middlewares.
    """
    from litestar.middleware._internal.csrf import CSRFMiddleware
    from litestar.middleware._internal.response_cache import ResponseCacheMiddleware
    from litestar.middleware.allowed_hosts import AllowedHostsMiddleware
    from litestar.middleware.base import ASGIMiddleware
    from litestar.routes import HTTPRoute

    # If there is an exception raised from the handler, the first ExceptionHandlerMiddleware that catches the
    # exception will create the response and call send(). As middleware may wrap the send() callable, we need there
    # to be an instance of ExceptionHandlerMiddleware in between the handler and the middleware so that any send
    # wrappers instated by middleware are called. It is there for every route, so that an exception the handler
    # raises leaves the route's stack only if no response is created for it, whether the route has middleware or not
    asgi_handler: ASGIApp = wrap_in_exception_handler(app=route.handle)  # type: ignore[arg-type]
    handler_middleware = route_handler.middleware
    has_cached_route = isinstance(route, HTTPRoute) and any(r.cache for r in route.route_handlers)
    has_middleware = (
        app.csrf_config or app.compression_config or has_cached_route or app.allowed_hosts or handler_middleware
    )

    if has_middleware:
        if app.csrf_config:
            csrf_middleware = CSRFMiddleware.from_config(app.csrf_config)
            if not csrf_middleware.should_bypass_for_handler(route_handler):
                asgi_handler = csrf_middleware(asgi_handler)

        if app.compression_config:
            compression_middleware = app.compression_config.middleware_class(config=app.compression_config)
            if not compression_middleware.should_bypass_for_handler(route_handler):
                asgi_handler = compression_middleware(asgi_handler)

        if has_cached_route:
            response_cache_config = app.response_cache_config
            response_cache_middleware = ResponseCacheMiddleware(
                default_expiration=response_cache_config.default_expiration,
                key_builder=response_cache_config.key_builder,
                store=response_cache_config.store,
                cache_response_filter=response_cache_config.cache_response_filter,
            )
            asgi_handler = response_cache_middleware(asgi_handler)

        if app.allowed_hosts:
            allowed_hosts_middleware = AllowedHostsMiddleware.from_config(app.allowed_hosts)
            if not allowed_hosts_middleware.should_bypass_for_handler(route_handler):
                asgi_handler = allowed_hosts_middleware(asgi_handler)

        # due to the way we're traversing over the app layers, the middleware stack is
        # constructed in 'application > handler' order, which is the order we want the
        # middleware to be called in.
        #
        # using this order however, since each middleware wraps the next callable, the
        # *first* middleware in the stack would up being the *innermost* wrapper, i.e.
        # the last one to receive the request and the first one to see the response.
        #
        # to achieve the intended call order, we perform the wrapping in reverse
        # ('handler -> application').
        #
        # example:
        #   given: an 'application' with 'middleware_1', a 'handler' with 'middleware_2'
        #   resolved stack: [middleware_1, middleware_2]
        #   desired call chain: middleware_1 -> middleware_2 -> handler
        #   wrapping structure:
        #
        #     request -->
        #       +--------------------+
        #       | middleware_1       |  <-- outermost
        #       |   +--------------+ |
        #       |   | middleware_2 | |
        #       |   |   +--------+ | |
        #       |   |   | handler| | |
        #       |   |   +--------+ | |
        #       |   +--------------+ |
        #       +--------------------+
        #                          --> response
        for middleware in reversed(handler_middleware):
            if isinstance(middleware, ASGIMiddleware) and middleware.should_bypass_for_handler(route_handler):
                continue
            asgi_handler = middleware(asgi_handler)
    return asgi_handler
