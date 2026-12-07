from __future__ import annotations

from collections.abc import Callable
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Union,
)

__all__ = (
    "Dependencies",
    "ExceptionHandlersMap",
    "Middleware",
    "MiddlewareFactory",
    "Parameters",
    "ParametersMap",
    "PathType",
    "ResponseCookies",
    "ResponseHeaders",
    "Scopes",
    "TypeEncodersMap",
)


if TYPE_CHECKING:
    from collections.abc import Mapping, MutableMapping, Sequence
    from os import PathLike
    from pathlib import Path
    from typing import TypeAlias

    from litestar.datastructures.cookie import Cookie
    from litestar.datastructures.response_header import ResponseHeader
    from litestar.di import Provide, Provider
    from litestar.enums import ScopeType
    from litestar.params import ParameterKwarg

    from .asgi_types import ASGIApp
    from .callable_types import AnyCallable, ExceptionHandler

# keys are names or types. a mapping's key type is invariant, so one keyed by their union would take no dict of names
Dependencies: TypeAlias = "Union[Sequence[Provider], Mapping[Any, Union[Provider, Provide, AnyCallable]]]"
ExceptionHandlersMap: TypeAlias = "MutableMapping[Union[int, type[Exception]], ExceptionHandler]"
Middleware: TypeAlias = Callable[..., "ASGIApp"]
MiddlewareFactory: TypeAlias = Callable[..., Middleware]
ParametersMap: TypeAlias = "Mapping[str, ParameterKwarg]"
Parameters: TypeAlias = "Union[Sequence[ParameterKwarg], ParametersMap]"
PathType: TypeAlias = "Union[Path, PathLike, str]"
ResponseCookies: TypeAlias = "Union[Sequence[Cookie], Mapping[str, str]]"
ResponseHeaders: TypeAlias = "Union[Sequence[ResponseHeader], Mapping[str, str]]"
Scopes: TypeAlias = "set[Literal[ScopeType.HTTP, ScopeType.WEBSOCKET]]"
TypeDecodersSequence: TypeAlias = "Sequence[tuple[Callable[[Any], bool], Callable[[Any, Any], Any]]]"
TypeEncodersMap: TypeAlias = "Mapping[Any, Callable[[Any], Any]]"
