from __future__ import annotations

import warnings
from inspect import isasyncgenfunction, isclass, isfunction, isgeneratorfunction, ismethod
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from typing_extensions import Annotated, TypeAlias

from litestar.exceptions import ImproperlyConfiguredException, LitestarDeprecationWarning
from litestar.types import Empty
from litestar.utils import ensure_async_callable
from litestar.utils.deprecation import deprecated
from litestar.utils.helpers import unwrap_partial
from litestar.utils.predicates import is_async_callable
from litestar.utils.warnings import (
    warn_implicit_sync_to_thread,
    warn_sync_to_thread_with_async_callable,
    warn_sync_to_thread_with_generator,
)

if TYPE_CHECKING:
    from litestar._signature import SignatureModel
    from litestar.types import AnyCallable
    from litestar.utils.signature import ParsedSignature

__all__ = (
    "NamedDependency",
    "Provide",
)


T = TypeVar("T")


class Dependency:
    def __init__(self, kind: Literal["named"] = "named") -> None:
        # currently only 'named' kind is supported, and this value isn't used. 3.0 will
        # introduce the 'type' kind
        self.kind = kind


NamedDependency: TypeAlias = Annotated[T, Dependency(kind="named")]
"""
Mark a parameter for name-based dependency injection.

The name of the function parameter will be used as the name for the dependency to inject.
"""


def _warn_deprecated_sync_to_thread(form: str) -> None:
    warnings.warn(
        f"{form}. Deprecated in litestar 2.26.0. Litestar 3.0 raises an exception for it",
        category=LitestarDeprecationWarning,
        stacklevel=3,
    )


def _get_callable_kinds(dependency: AnyCallable | type[Any]) -> tuple[bool, bool, bool]:
    """Return whether ``dependency`` is a synchronous callable, a sync generator function and an
    async generator function.
    """
    is_class_dependency = isclass(dependency)
    is_function = isfunction(dependency)
    is_method = ismethod(dependency)
    is_callable_instance = not is_class_dependency and not is_function and not is_method
    if is_class_dependency or is_callable_instance:
        check_target = dependency.__call__  # type: ignore[operator]
    else:
        check_target = dependency
    return (
        is_class_dependency or not is_async_callable(dependency),  # pyright: ignore
        isgeneratorfunction(check_target),
        isasyncgenfunction(check_target),
    )


def _provide_callable(dependency: AnyCallable) -> Provide:
    """Return the ``Provide`` of a dependency declared as a callable: a synchronous callable
    has ``sync_to_thread=False``, with a warning that it is not set.
    """
    if callable(dependency):
        has_sync_callable, has_sync_generator, has_async_generator = _get_callable_kinds(dependency)
        if has_sync_callable and not has_sync_generator and not has_async_generator:
            warn_implicit_sync_to_thread(dependency, stacklevel=3)
            return Provide(dependency, sync_to_thread=False)
    return Provide(dependency)


class Provide:
    """Wrapper class for dependency injection"""

    __slots__ = (
        "_has_async_generator_dependency",
        "_has_sync_callable",
        "_has_sync_generator_dependency",
        "_parsed_fn_signature",
        "_signature_model",
        "_value",
        "dependency",
        "sync_to_thread",
        "use_cache",
    )

    dependency: AnyCallable
    _parsed_fn_signature: ParsedSignature
    _signature_model: type[SignatureModel]

    def __init__(
        self,
        dependency: AnyCallable | type[Any],
        use_cache: bool = False,
        sync_to_thread: bool | None = None,
    ) -> None:
        """Initialize ``Provide``

        Args:
            dependency: Callable to call or class to instantiate. The result is then injected as a dependency.
            use_cache: Cache the dependency return value. Defaults to False.
            sync_to_thread: Run sync code in an async thread. Defaults to False.
        """
        if not callable(dependency):
            raise ImproperlyConfiguredException("Provider dependency must be a callable value")

        (
            has_sync_callable,
            self._has_sync_generator_dependency,
            self._has_async_generator_dependency,
        ) = _get_callable_kinds(dependency)

        has_generator_dependency = self._has_sync_generator_dependency or self._has_async_generator_dependency

        if has_generator_dependency and use_cache:
            raise ImproperlyConfiguredException(
                "Cannot cache generator dependency, consider using Lifespan Context instead."
            )

        if sync_to_thread is not None:
            if has_generator_dependency:
                warn_sync_to_thread_with_generator(dependency, stacklevel=3)  # type: ignore[arg-type]
                _warn_deprecated_sync_to_thread(
                    f"Provide of generator function {dependency} with sync_to_thread={sync_to_thread}"
                )
            elif not has_sync_callable:
                warn_sync_to_thread_with_async_callable(dependency, stacklevel=3)  # pyright: ignore
                _warn_deprecated_sync_to_thread(
                    f"Provide of asynchronous callable {dependency} with sync_to_thread={sync_to_thread}"
                )
        elif has_sync_callable and not has_generator_dependency:
            warn_implicit_sync_to_thread(dependency, stacklevel=3)  # pyright: ignore
            if not isclass(unwrap_partial(dependency)):
                _warn_deprecated_sync_to_thread(
                    f"Provide of synchronous callable {dependency} without 'sync_to_thread'"
                )

        if sync_to_thread and has_sync_callable:
            self.dependency = ensure_async_callable(dependency)  # pyright: ignore
            self._has_sync_callable = False
        else:
            self.dependency = dependency  # pyright: ignore
            self._has_sync_callable = has_sync_callable

        self.sync_to_thread = bool(sync_to_thread)
        self.use_cache = use_cache
        self._value: Any = Empty

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def has_async_generator_dependency(self) -> bool:
        return self._has_async_generator_dependency

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def has_sync_callable(self) -> bool:
        return self._has_sync_callable

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def has_sync_generator_dependency(self) -> bool:
        return self._has_sync_generator_dependency

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def parsed_fn_signature(self) -> ParsedSignature:
        return self._parsed_fn_signature

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def signature_model(self) -> type[SignatureModel]:
        return self._signature_model

    @property
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def value(self) -> Any:
        return self._value

    @value.setter
    @deprecated("2.26.0", removal_in="3.0", kind="property")
    def value(self, value: Any) -> None:
        self._value = value

    async def __call__(self, **kwargs: Any) -> Any:
        """Call the provider's dependency."""

        if self.use_cache and self._value is not Empty:
            return self._value

        if self._has_sync_callable:
            value = self.dependency(**kwargs)
        else:
            value = await self.dependency(**kwargs)

        if self.use_cache:
            self._value = value

        return value

    def __eq__(self, other: Any) -> bool:
        # check if memory address is identical, otherwise compare attributes
        return other is self or (
            isinstance(other, self.__class__)
            and other.dependency == self.dependency
            and other.use_cache == self.use_cache
            and other._value == self._value
        )
