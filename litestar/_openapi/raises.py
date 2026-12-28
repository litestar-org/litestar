import ast
import contextlib
import inspect
import linecache
import warnings
from functools import cache
from typing import TYPE_CHECKING, Any, NamedTuple

from litestar.di import InjectionTarget, Provider
from litestar.exceptions import HTTPException
from litestar.security.guards import ComposableGuard
from litestar.utils.helpers import unwrap_partial

if TYPE_CHECKING:
    from collections.abc import Iterator

    from litestar.handlers.http_handlers import HTTPRouteHandler

__all__ = ("DetectedRaise", "detect_raises")


class DetectedRaise(NamedTuple):
    status_code: int
    name: str
    file: str
    line: int


def detect_raises(route_handler: "HTTPRouteHandler") -> "Iterator[DetectedRaise]":
    """Yield the HTTP exceptions in the ``raise`` statements of a handler's function, its guards, their
    dependencies and the ``before_request`` and ``after_request`` hooks.
    """
    registry = route_handler._injection_setup.registry
    callables: list[Any] = [
        route_handler._fn_injection_target,
        *(guard.injection_target if isinstance(guard, ComposableGuard) else guard for guard in route_handler.guards),
        route_handler.before_request,
        route_handler.after_request,
    ]
    for callable_ in callables:
        fn = callable_
        if isinstance(callable_, (InjectionTarget, Provider)):
            fn = callable_.fn
            providers = (registry.get_provider(dependency.key) for dependency in callable_.dependencies)
            callables.extend(provider for provider in providers if provider not in callables)
        yield from _detect_raises_of_callable(fn)


def _detect_raises_of_callable(fn: Any) -> "Iterator[DetectedRaise]":
    while fn is not None:
        fn = unwrap_partial(unwrap_partial(fn))
        function = fn if inspect.isroutine(fn) else getattr(fn, "__init__" if isinstance(fn, type) else "__call__")
        yield from _detect_raises_of_function(function)
        fn = getattr(fn, "__wrapped__", None) or getattr(function, "__wrapped__", None)


def _detect_raises_of_function(fn: Any) -> "Iterator[DetectedRaise]":
    if not (code := getattr(fn, "__code__", None)):
        return

    lines = {line for *_, line in code.co_lines()}
    for node in _parse_raises(code.co_filename):
        if node.lineno not in lines:
            continue
        target, status_code_node = node.exc, None
        if isinstance(target, ast.Call):
            status_code_node = next((kw.value for kw in target.keywords if kw.arg in {"status_code", None}), None)
            target = target.func
        exception = _resolve(target, fn)
        if not (isinstance(exception, type) and issubclass(exception, HTTPException)):
            continue
        status_code = exception.status_code
        if status_code_node:
            status_code = _resolve(status_code_node, fn)
        elif status_code == HTTPException.status_code and exception.__init__ is not HTTPException.__init__:
            continue
        if isinstance(status_code, int):
            yield DetectedRaise(status_code, exception.__name__, code.co_filename, node.lineno)


@cache
def _parse_raises(file: str) -> list[ast.Raise]:
    try:
        with warnings.catch_warnings(action="ignore"):
            tree = ast.parse("".join(linecache.getlines(file)))
    except SyntaxError:
        return []
    return sorted((node for node in ast.walk(tree) if isinstance(node, ast.Raise)), key=lambda node: node.lineno)


def _resolve(node: ast.AST | None, fn: Any) -> Any:
    """Return the value of a constant or a dotted name in ``fn``, ``None`` if it is only known at runtime."""
    with contextlib.suppress(Exception):
        match node:
            case ast.Constant():
                return node.value
            case ast.Name() if node.id in fn.__code__.co_freevars:
                return fn.__closure__[fn.__code__.co_freevars.index(node.id)].cell_contents
            case ast.Name() if node.id not in fn.__code__.co_varnames + fn.__code__.co_cellvars:
                return fn.__globals__.get(node.id)
            case ast.Attribute():
                return getattr(_resolve(node.value, fn), node.attr)
    return None
