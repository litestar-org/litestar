# pyright: reportUnnecessaryTypeIgnoreComment=false

import ast
import inspect
from functools import cache, lru_cache
from typing import TYPE_CHECKING, Any

from litestar.di import InjectionTarget, Provider
from litestar.exceptions import HTTPException
from litestar.utils.helpers import unwrap_partial

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from litestar.handlers.http_handlers import HTTPRouteHandler

__all__ = ("detect_raises",)


def detect_raises(route_handler: "HTTPRouteHandler") -> "Iterator[type[HTTPException]]":
    """Yield the HTTP exceptions in the ``raise`` statements of a handler's function, its guards and the
    dependencies these use.

    An exception raised with a ``status_code`` argument is yielded as a subclass with that status code.
    """
    from litestar.security.guards import ComposableGuard

    registry = route_handler._injection_setup.registry
    callables: list[Any] = [
        route_handler._fn_injection_target,
        *(guard.injection_target if isinstance(guard, ComposableGuard) else guard for guard in route_handler.guards),
    ]
    for callable_ in callables:
        fn = callable_
        if isinstance(callable_, (InjectionTarget, Provider)):
            fn = callable_.fn
            providers = (registry.get_provider(dependency.key) for dependency in callable_.dependencies)
            callables.extend(
                provider for provider in providers if provider and provider.fn and provider not in callables
            )
        yield from _detect_raises_of_callable(fn)


def _detect_raises_of_callable(fn: Any) -> "Iterator[type[HTTPException]]":
    fn = unwrap_partial(unwrap_partial(fn))
    if isinstance(fn, type):
        fn = fn.__init__  # type: ignore[misc]
    elif not inspect.isroutine(fn):
        fn = fn.__call__
    while fn is not None:
        yield from _detect_raises_of_function(getattr(fn, "__func__", fn))
        fn = getattr(fn, "__wrapped__", None)


@lru_cache
def _detect_raises_of_function(fn: "Callable[..., Any]") -> tuple[type[HTTPException], ...]:
    try:
        source = inspect.getsource(fn.__code__)
        tree = ast.parse(f"if True:\n{source}" if source[0].isspace() else source)
    except (AttributeError, OSError, SyntaxError):
        return ()

    exceptions = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue
        target, status_code_node = node.exc, None
        if isinstance(target, ast.Call):
            status_code_node = next((kw.value for kw in target.keywords if kw.arg == "status_code"), None)
            target = target.func
        exception = _resolve(target, fn)
        if not (isinstance(exception, type) and issubclass(exception, HTTPException)):
            continue
        status_code = _resolve(status_code_node, fn) if status_code_node else exception.status_code
        if isinstance(status_code, int):
            exceptions.append(_with_status_code(exception, int(status_code)))  # type: ignore[arg-type]
    return tuple(exceptions)


def _resolve(node: ast.AST | None, fn: "Callable[..., Any]") -> Any:
    """Return the value of a constant or a dotted name in ``fn``, ``None`` if it is only known at runtime."""
    match node:
        case ast.Constant():
            return node.value
        case ast.Name():
            closure = dict(zip(fn.__code__.co_freevars, fn.__closure__ or (), strict=True))
            return closure[node.id].cell_contents if node.id in closure else fn.__globals__.get(node.id)
        case ast.Attribute():
            return getattr(_resolve(node.value, fn), node.attr, None)
    return None


@cache
def _with_status_code(exception: type[HTTPException], status_code: int) -> type[HTTPException]:
    if exception.status_code == status_code:
        return exception
    return type(exception.__name__, (exception,), {"status_code": status_code})
