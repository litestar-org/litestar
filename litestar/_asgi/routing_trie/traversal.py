from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal

from litestar._asgi.routing_trie.types import PathParameterSentinel
from litestar.exceptions import ClientException, MethodNotAllowedException, NotFoundException
from litestar.utils import normalize_path

__all__ = ("parse_node_handlers", "parse_path_params", "parse_path_to_route", "traverse_route_map")


if TYPE_CHECKING:
    from re import Pattern

    from litestar._asgi.routing_trie.types import ASGIHandlerTuple, RouteTrieNode
    from litestar.types import ASGIApp, Method, RouteHandlerType
    from litestar.types.internal_types import PathParameterDefinition


def traverse_route_map(
    root_node: RouteTrieNode,
    path: str,
) -> tuple[RouteTrieNode, list[str], str]:
    """Traverses the application route mapping and retrieves the correct node for the request url.

    Args:
        root_node: The root trie node.
        path: The request's path.

    Raises:
        NotFoundException: If no correlating node is found.

    Returns:
        A tuple containing the target RouteMapNode and a list containing all path parameter values.
    """
    current_node = root_node
    path_params: list[str] = []
    path_components = [p for p in path.split("/") if p]

    # a path-type node (e.g. '{path:path}') can share its trie node with a more specific,
    # statically-suffixed route registered under the same parameter position (e.g.
    # '{slug:str}/hello'), since both collapse onto the same PathParameterSentinel child.
    # when that happens we prefer the more specific branch and only fall back to
    # consuming the remainder as the catch-all if the specific branch does not resolve.
    catch_all_node: RouteTrieNode | None = None
    catch_all_index = 0
    catch_all_path_params_len = 0
    dead_end = False

    for i, component in enumerate(path_components):
        if component in current_node.child_keys:
            current_node = current_node.children[component]
            continue

        if not current_node.is_path_param_node:
            dead_end = True
            break

        current_node = current_node.children[PathParameterSentinel]

        if current_node.is_path_type:
            if not current_node.child_keys:
                path_params.append(normalize_path("/".join(path_components[i:])))
                break

            # an intermediate path-type node without handlers of its own (e.g. the
            # '{b:path}' of '{slug:str}/{b:path}/end') is not a catch-all, and must not
            # replace an outer one recorded earlier.
            if current_node.asgi_handlers:
                catch_all_node = current_node
                catch_all_index = i
                catch_all_path_params_len = len(path_params)

        path_params.append(component)

    if dead_end or current_node is catch_all_node or not current_node.asgi_handlers:
        if catch_all_node is None:
            raise NotFoundException()

        current_node = catch_all_node
        del path_params[catch_all_path_params_len:]
        path_params.append(normalize_path("/".join(path_components[catch_all_index:])))

    return current_node, path_params, path


def parse_node_handlers(
    node: RouteTrieNode,
    method: Method | None,
) -> ASGIHandlerTuple:
    """Retrieve the handler tuple from the node.

    Args:
        node: The trie node to parse.
        method: The scope's method.

    Raises:
        KeyError: If no matching method is found.

    Returns:
        An ASGI Handler tuple.
    """

    if node.is_asgi:
        return node.asgi_handlers["asgi"]
    if method:
        try:
            return node.asgi_handlers[method]
        except KeyError as e:
            raise MethodNotAllowedException(headers={"allow": ", ".join(node.asgi_handlers.keys())}) from e
    try:
        return node.asgi_handlers["websocket"]
    except KeyError as e:
        raise ClientException() from e


@lru_cache(1024)
def parse_path_params(
    parameter_definitions: tuple[PathParameterDefinition, ...], path_param_values: tuple[str, ...]
) -> dict[str, Any]:
    """Parse path parameters into a dictionary of values.

    Args:
        parameter_definitions: The parameter definitions tuple from the route.
        path_param_values: The string values extracted from the url

    Raises:
        ValueError: If any of path parameters can not be parsed into a value.

    Returns:
        A dictionary of parsed path parameters.
    """
    return {
        param_definition.name: param_definition.parser(value) if param_definition.parser else value
        for param_definition, value in zip(parameter_definitions, path_param_values, strict=False)
    }


def parse_path_to_route(
    method: Method | None,
    mount_paths_regex: Pattern | None,
    mount_routes: dict[str, RouteTrieNode],
    path: str,
    plain_routes: set[str],
    root_node: RouteTrieNode,
) -> tuple[ASGIApp, RouteHandlerType, str, dict[str, Any], str, bool]:
    """Given a scope object, retrieve the asgi_handlers and is_mount boolean values from correct trie node.

    Args:
        method: The scope's method, if any.
        root_node: The root trie node.
        path: The path to resolve scope instance.
        plain_routes: The set of plain routes.
        mount_routes: Mapping of mount routes to trie nodes.
        mount_paths_regex: A compiled regex to match the mount routes.

    Raises:
        MethodNotAllowedException: if no matching method is found.
        NotFoundException: If no correlating node is found or if path params can not be parsed into values according to the node definition.

    Returns:
        A tuple containing the stack of middlewares and the route handler that is wrapped by it, the resolved path, the
        parsed path parameters, the path template, and whether the route is an ASGI route.
    """

    try:
        if path in plain_routes:
            node = root_node.children[path]
            asgi_app, handler = parse_node_handlers(node=node, method=method)
            return asgi_app, handler, path, {}, path, node.is_asgi

        mount_path = path[: match.end()] if mount_paths_regex and (match := mount_paths_regex.match(path)) else None
        trie_node: RouteTrieNode | None
        if mount_path is None:
            trie_node, path_parameters, path = traverse_route_map(root_node=root_node, path=path)
        else:
            path_parameters = []
            try:
                trie_node, path_parameters, path = traverse_route_map(root_node=root_node, path=path)
            except NotFoundException:
                trie_node = None

            if (
                trie_node is None
                or trie_node.is_mount
                or (mount_path != "/" and not trie_node.path_template.startswith(f"{mount_path}/"))
            ):
                mount_node = mount_routes[mount_path]
                asgi_app, handler = parse_node_handlers(node=mount_node, method=method)
                remaining_path = path if mount_path == "/" else path[len(mount_path) :]
                remaining_path = remaining_path or "/"
                remaining_path = remaining_path if remaining_path.endswith("/") else f"{remaining_path}/"
                return asgi_app, handler, remaining_path, {}, root_node.path_template, mount_node.is_asgi

        asgi_app, handler = parse_node_handlers(node=trie_node, method=method)
        key: Method | Literal["websocket", "asgi"] = "asgi" if trie_node.is_asgi else (method or "websocket")
        parsed_path_parameters = parse_path_params(trie_node.path_parameters[key], tuple(path_parameters))

        return asgi_app, handler, path, parsed_path_parameters, trie_node.path_template, trie_node.is_asgi
    except ValueError as e:
        raise NotFoundException() from e
