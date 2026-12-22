# pyright: reportUnnecessaryTypeIgnoreComment=false

import ast
import contextlib
import inspect
import tokenize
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

    An exception raised with a ``status_code`` argument is yielded as a class of the same name with that status code.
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
    while fn is not None:
        fn = unwrap_partial(unwrap_partial(fn))
        function = fn if inspect.isroutine(fn) else getattr(fn, "__init__" if isinstance(fn, type) else "__call__")
        yield from _detect_raises_of_function(getattr(function, "__func__", function))
        fn = getattr(fn, "__wrapped__", None) or getattr(function, "__wrapped__", None)


@lru_cache
def _detect_raises_of_function(fn: "Callable[..., Any]") -> tuple[type[HTTPException], ...]:
    try:
        source = inspect.getsource(fn.__code__)
        tree = ast.parse(f"if True:\n{source}" if source[0].isspace() else source)
    except (AttributeError, OSError, SyntaxError, tokenize.TokenError):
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
        status_code = exception.status_code
        if status_code_node:
            status_code = _resolve(status_code_node, fn)
        elif status_code == HTTPException.status_code and exception.__init__ is not HTTPException.__init__:
            continue
        if isinstance(status_code, int):
            exceptions.append(_with_status_code(exception, int(status_code)))  # type: ignore[arg-type]
    return tuple(exceptions)


def _resolve(node: ast.AST | None, fn: "Callable[..., Any]") -> Any:
    """Return the value of a constant or a dotted name in ``fn``, ``None`` if it is only known at runtime."""
    match node:
        case ast.Constant():
            return node.value
        case ast.Name() if node.id not in fn.__code__.co_varnames + fn.__code__.co_cellvars:
            closure = dict(zip(fn.__code__.co_freevars, fn.__closure__ or (), strict=True))
            if node.id not in closure:
                return fn.__globals__.get(node.id)
            try:
                return closure[node.id].cell_contents
            except ValueError:
                return None
        case ast.Attribute():
            with contextlib.suppress(Exception):
                return getattr(_resolve(node.value, fn), node.attr)
    return None


@cache
def _with_status_code(exception: type[HTTPException], status_code: int) -> type[HTTPException]:
    if exception.status_code == status_code:
        return exception
    detail = getattr(exception, "detail", "")
    return type(exception.__name__, (HTTPException,), {"status_code": status_code, "detail": detail})
