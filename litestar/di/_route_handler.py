from __future__ import annotations

import contextlib
import warnings
from dataclasses import dataclass, replace
from inspect import isclass
from typing import TYPE_CHECKING, Any, Final

from litestar._layers.utils import LayerParameters
from litestar._request_parameters.declarations import (
    RequestParameterDefinition,
    apply_layer_parameters,
    merge_request_parameters,
)
from litestar.connection import WebSocket
from litestar.datastructures import Headers, ImmutableState
from litestar.di._helpers import _describe_provider, _format_key
from litestar.di._provide import Provide
from litestar.di.context import PreparedDIContext
from litestar.di.exceptions import DIRegistrationError, MissingProviderError
from litestar.di.provider import InjectionTarget, Provider, _bound_keywords_of_partial, _CallableForm
from litestar.di.registry import DIRegistry
from litestar.exceptions import DTOFactoryException, ImproperlyConfiguredException, LitestarDeprecationWarning
from litestar.params import QueryParams, RawBody, RequestCookies
from litestar.routes.base import BaseRoute
from litestar.types import Scope
from litestar.utils.helpers import get_name, unwrap_partial
from litestar.utils.signature import ParsedSignature
from litestar.utils.warnings import warn_implicit_sync_to_thread

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable

    from litestar.app import Litestar
    from litestar.connection import ASGIConnection
    from litestar.di.provider import DependencyKey
    from litestar.handlers import BaseRouteHandler
    from litestar.plugins import PluginRegistry
    from litestar.security.guards import ComposableGuard
    from litestar.types import AnyCallable

__all__ = (
    "HandlerInjectionSetup",
    "HandlerInjectionTargets",
    "ProvideConverter",
)


class HandlerInjectionTargets:
    """The injection targets of a handler: its callables that take dependencies"""

    __slots__ = ("_error_prefix", "_function", "_guards", "_handler", "_targets")

    def __init__(self, handler: BaseRouteHandler) -> None:
        """Create the injection targets of ``handler``, without a target.

        Args:
            handler: The handler
        """
        self._handler = handler
        self._error_prefix = HandlerErrorPrefix.for_handler(handler)
        self._function: InjectionTarget | None = None
        # each with the prefix of the error messages about it: the guards, and the function with the other targets
        self._guards: list[tuple[HandlerErrorPrefix, InjectionTarget]] = []
        self._targets: list[tuple[HandlerErrorPrefix, InjectionTarget]] = []

    def instrument(self, fn: Callable[..., Any], *, kind: str) -> InjectionTarget:
        """Return ``fn`` as an injection target of the handler. The signature of a callable is read as a
        provider's is. The request parameters it declares are validated with the handler's, see
        :attr:`HandlerInjectionSetup.handler_request_parameters`. A parameter that binds one of the handler's
        layer parameters carries that layer parameter's declaration, see
        :func:`~litestar._request_parameters.declarations.apply_layer_parameters`.

        Args:
            fn: The callable, or an :class:`~litestar.di.InjectionTarget` of it
            kind: What the callable is, used with its name in error messages, e.g. ``"hook"``

        Raises:
            ImproperlyConfiguredException: If a parameter of ``fn`` that no :func:`functools.partial` binds
                declares no dependency.
            DIRegistrationError: If the signature of ``fn`` cannot be read.
        """
        error_prefix, target = self._create_target(fn, kind)
        self._targets.append((error_prefix, target))
        return target

    def instrument_guard(self, guard: ComposableGuard) -> InjectionTarget:
        """Return the callable of ``guard`` as an injection target of the handler, as :meth:`instrument` does
        with :attr:`~litestar.security.guards.ComposableGuard.injection_target`. The request parameters it and
        the providers it reaches declare are validated before the others of the handler, see
        :attr:`HandlerInjectionSetup.guard_request_parameters`.

        Raises:
            ImproperlyConfiguredException: If a parameter of the callable that no :func:`functools.partial`
                binds declares no dependency.
            DIRegistrationError: If the signature of the callable cannot be read.
        """
        with self._error_prefix.wrap_config_exception():
            injection_target = guard.injection_target
        error_prefix, target = self._create_target(injection_target, "guard")
        self._guards.append((error_prefix, target))
        return target

    def instrument_function(self) -> InjectionTarget:
        """Return the handler's function as an injection target, with the signature the handler parsed.

        Error messages name the function as the handler. The handler's layers count with it in full: their
        parameters that no callable declares are validated with its request parameters, and the handler's
        registry holds their providers of every scope but ``"handler"``, with the ones they name in turn.

        Raises:
            ImproperlyConfiguredException: If a parameter of the function that no :func:`functools.partial`
                binds declares no dependency.
            DIRegistrationError: If an injection target cannot be created from the function.
        """
        handler = self._handler
        error_prefix, self._function = self._create_target(handler.fn, None, handler.parsed_fn_signature)
        self._targets.append((error_prefix, self._function))
        return self._function

    def create_injection_setup(
        self, app: Litestar, *, connection_class: type[ASGIConnection], accepts_body: bool
    ) -> HandlerInjectionSetup:
        """Return what injecting the instrumented callables takes.

        Args:
            app: The app the handler is registered with
            connection_class: The class of the handler's connection
            accepts_body: Whether the handler takes the request body: whether its function, the callables
                given to :meth:`instrument` and its providers may declare it

        Raises:
            ImproperlyConfiguredException: If the declarations of a request parameter differ, a required
                path parameter is missing from one of the handler's paths, a guard or a provider a guard
                reaches declares the body, or the handler does not accept the body and an injection target
                or a provider declares it.
            DIException: If a provider cannot be registered, the registry's graph is invalid, an injection
                target depends on a key without a provider, or a context of the registry cannot be nested
                in the app's context.
        """
        layer_providers = self._collect_providers(app)
        definitions = self._merge_request_parameters(
            layer_providers, connection_class=connection_class, accepts_body=accepts_body
        )
        registry, connection_seed_keys = self._create_registry(
            app, layer_providers, definitions, connection_class=connection_class, accepts_body=accepts_body
        )
        function = self._function
        # the name of the parameter the handler's function takes its connection with by convention
        connection = "socket" if issubclass(connection_class, WebSocket) else "request"
        for error_prefix, target in (*self._targets, *self._guards):
            _warn_deprecated_request_values(target, error_prefix, connection=connection if target is function else None)
        for provider in layer_providers.providers:
            _warn_deprecated_request_values(
                provider, replace(self._error_prefix, dependencies=(provider.key,)), connection=None
            )
        app_registry = app.dependency_registry
        request_context = PreparedDIContext(
            registry, parent=PreparedDIContext(app_registry) if app_registry is not None else None
        )
        guard_callables: list[InjectionTarget | Provider] = [
            *(target for _, target in self._guards),
            *layer_providers.guard_providers,
        ]
        guard_keys = {parameter.key for callable_ in guard_callables for parameter in callable_.request_parameters}
        return HandlerInjectionSetup(
            registry=registry,
            request_context=request_context,
            handler_context=PreparedDIContext(registry, parent=request_context),
            request_parameter_definitions=definitions,
            guard_request_parameters=tuple(definition for key, definition in definitions.items() if key in guard_keys),
            handler_request_parameters=tuple(
                definition for key, definition in definitions.items() if key not in guard_keys
            ),
            connection_seed_keys=connection_seed_keys,
            takes_dependencies=bool(self._targets or self._guards),
            guards_take_dependencies=bool(self._guards),
            fn_has_dependencies_to_resolve=function is not None
            and any(
                dependency.key not in connection_seed_keys and dependency.key not in definitions
                for dependency in function.dependencies
            ),
        )

    def _create_target(
        self, fn: Callable[..., Any], kind: str | None, signature: ParsedSignature | None = None
    ) -> tuple[HandlerErrorPrefix, InjectionTarget]:
        """Return ``fn`` as an injection target of the handler, with the prefix of the error messages about it:
        the handler's for its function, whose kind is ``None``.
        """
        with self._error_prefix.wrap_config_exception():
            target = fn if isinstance(fn, InjectionTarget) else InjectionTarget(fn, signature=signature)
            signature = apply_layer_parameters(target._signature, self._handler.parameters)
            if signature is not target._signature:
                target = InjectionTarget(target.fn, signature=signature)
        error_prefix = self._error_prefix
        if kind is not None:
            error_prefix = replace(error_prefix, callable_=(kind, get_name(unwrap_partial(target.fn))))
        with error_prefix.wrap_config_exception():
            _check_parameters_declared(target, signature)
        return error_prefix, target

    def _collect_providers(self, app: Litestar) -> _HandlerProviders:
        """Return the providers of the handler's ``dependencies`` its registry holds: the ones the injection
        targets reach (those their dependencies name, and the ones these name in turn) and, with the handler's
        function, the ones of every scope but ``"handler"`` with the ones they name in turn.

        Raises:
            DIRegistrationError: If a provider cannot be created.
        """
        handler = self._handler
        reached: dict[DependencyKey, Provider] = {}

        def reach(keys: Iterable[DependencyKey]) -> None:
            # the chain of keys each pending key is reached through, the key itself last
            pending: list[tuple[DependencyKey, ...]] = [(key,) for key in keys]
            while pending:
                chain = pending.pop()
                key = chain[-1]
                if key in reached or key not in handler.dependencies:
                    continue
                with replace(self._error_prefix, dependencies=chain).wrap_config_exception():
                    reached[key] = provider = _apply_layer_parameters_to_provider(
                        app._provide_converter.convert(handler.dependencies[key], key), handler.parameters
                    )
                pending.extend((*chain, dependency.key) for dependency in provider.dependencies)

        reach(dependency.key for _, target in self._guards for dependency in target.dependencies)
        guard_providers = tuple(reached.values())
        reach(dependency.key for _, target in self._targets for dependency in target.dependencies)
        used = frozenset(reached)
        if self._function is not None:
            reach(key for key, declaration in handler.dependencies.items() if not _has_handler_scope(declaration))
        return _HandlerProviders(
            providers=tuple(reached[key] for key in handler.dependencies if key in reached),
            guard_providers=guard_providers,
            used=used,
        )

    def _merge_request_parameters(
        self, layer_providers: _HandlerProviders, *, connection_class: type[ASGIConnection], accepts_body: bool
    ) -> dict[str, RequestParameterDefinition]:
        """Return the request parameters of the handler, by key, each merged from the parameters of the
        injection targets and ``layer_providers`` and, with the function, the layer parameters that declare
        it, see :func:`~litestar._request_parameters.declarations.merge_request_parameters`.

        Raises:
            ImproperlyConfiguredException: If the declarations of a request parameter differ, a required
                path parameter is missing from one of the handler's paths, a guard or a provider a guard
                reaches declares the body, or without ``accepts_body`` an injection target or a provider
                declares it.
        """
        handler, function = self._handler, self._function
        declaring: list[tuple[str, InjectionTarget | Provider]] = [
            *((error_prefix.describe_callable(), target) for error_prefix, target in self._targets),
            *_describe_providers(layer_providers.providers),
        ]
        guards: list[tuple[str, InjectionTarget | Provider]] = [
            (error_prefix.describe_callable(), target) for error_prefix, target in self._guards
        ]
        with self._error_prefix.wrap_config_exception():
            _check_body_not_declared(guards, "a guard")
            _check_body_not_declared(_describe_providers(layer_providers.guard_providers), "a dependency of a guard")
            if not accepts_body:
                if issubclass(connection_class, WebSocket):
                    taker = "a websocket handler"
                elif function is not None:
                    taker = "a handler whose methods include 'GET'"
                else:
                    taker = "a handler whose function takes no dependencies"
                _check_body_not_declared(declaring, taker)
            return merge_request_parameters(
                [(owner, callable_.request_parameters) for owner, callable_ in (*declaring, *guards)],
                layer_parameters=handler.parameters if function is not None else LayerParameters(),
                paths={path: BaseRoute._parse_path(path)[3].keys() for path in handler.paths},
            )

    def _create_registry(
        self,
        app: Litestar,
        layer_providers: _HandlerProviders,
        definitions: dict[str, RequestParameterDefinition],
        *,
        connection_class: type[ASGIConnection],
        accepts_body: bool,
    ) -> tuple[DIRegistry, tuple[DependencyKey, ...]]:
        """Return the frozen registry of the handler, with the keys it seeds the connection under.

        Raises:
            DIException: If a provider cannot be registered, the registry's graph is invalid, or an injection
                target depends on a key without a provider.
        """
        error_prefix = self._error_prefix
        provider_factory = app._builtin_provider_factory
        connection_seeds = provider_factory.connection_seeds(connection_class)
        targets = [target for _, target in (*self._targets, *self._guards)]
        providers = [
            *(provider_factory.app_seeds if app.dependency_registry is not None else ()),
            *connection_seeds,
            *provider_factory.request_value_providers(accepts_body=accepts_body),
            *(Provider.seed(key, scope="handler") for key in definitions),
            *layer_providers.providers,
        ]
        state_providers = [
            provider_factory.state_provider(key)
            for key in _dependency_keys([*targets, *providers])
            if isinstance(key, type) and issubclass(key, ImmutableState)
        ]
        registry = DIRegistry(error_prefix.format(), [*state_providers, *providers], scopes=app._dependency_scopes)
        try:
            registry.freeze()
        except MissingProviderError as exc:
            if len(exc.path) > 1 and (key := exc.path[-2]) not in layer_providers.used:
                kept_scopes = " and ".join(repr(scope) for scope in registry.scopes if scope != "handler")
                exc.add_note(
                    f"Handler {error_prefix.handler!r} does not use {_format_key(key)}. Its registry holds the providers of "
                    f"scope {kept_scopes} of its layers and what they depend on"
                )
            raise
        for target in targets:
            registry.check_target(target)
        return registry, tuple(seed.key for seed in connection_seeds)


@dataclass(frozen=True, slots=True)
class HandlerInjectionSetup:
    """What injecting a handler's callables takes"""

    registry: DIRegistry
    """The frozen registry of the handler's providers"""

    request_context: PreparedDIContext
    """Creates the context of a request: of the registry, nested in the app's context if the app has one"""

    handler_context: PreparedDIContext
    """Creates the handler's context: of the registry, nested in the request's context"""

    request_parameter_definitions: dict[str, RequestParameterDefinition]
    """The request parameters of the handler's function, guards, providers and layers, by key, each
    merged from its declarations
    """

    guard_request_parameters: tuple[RequestParameterDefinition, ...]
    """The request parameters the handler's guards and the providers they reach declare"""

    handler_request_parameters: tuple[RequestParameterDefinition, ...]
    """The request parameters of the handler that are none of :attr:`guard_request_parameters`"""

    connection_seed_keys: tuple[DependencyKey, ...]
    """The keys the registry seeds the handler's connection under: its class and each class it inherits
    from up to :class:`~litestar.connection.ASGIConnection`
    """

    takes_dependencies: bool
    """Whether one of the handler's callables takes dependencies"""

    guards_take_dependencies: bool
    """Whether one of the handler's guards takes dependencies"""

    fn_has_dependencies_to_resolve: bool
    """Whether the handler's function has a dependency that is no seed of the handler context"""

    def seed_parameters(self, target: InjectionTarget) -> tuple[tuple[str, DependencyKey], ...]:
        """Return the parameters of ``target`` that take a seed of the handler context, the connection or
        a request parameter, each as its name and the seed's key.
        """
        return tuple(
            (dependency.parameter_name, dependency.key)
            for dependency in target.dependencies
            if dependency.key in self.connection_seed_keys or dependency.key in self.request_parameter_definitions
        )


@dataclass(frozen=True, slots=True)
class _HandlerProviders:
    """The layer providers of a handler's registry"""

    providers: tuple[Provider, ...]
    """All of them, in the order of the handler's dependencies"""

    guard_providers: tuple[Provider, ...]
    """The ones the guards reach"""

    used: frozenset[DependencyKey]
    """The keys of the ones an injection target reaches"""


class ProvideConverter:
    """Convert the declarations of a handler's ``dependencies`` to providers"""

    __slots__ = ("_plugins", "_providers")

    def __init__(self, plugins: PluginRegistry) -> None:
        """Create a converter, reading the signature of a class a DI plugin supports from that plugin.

        Args:
            plugins: The app's plugins
        """
        self._plugins = plugins
        # keyed by the declaration's id, because a callable need not be hashable. the declaration
        # is kept alive along with its provider, so its id is not reused
        self._providers: dict[tuple[int, DependencyKey], tuple[Provide | AnyCallable, Provider]] = {}

    def convert(self, declaration: Provider | Provide | AnyCallable, key: DependencyKey) -> Provider:
        """Return the provider for ``declaration`` declared under ``key``: a ``Provider`` itself,
        otherwise the same object for every call with the same declaration and key. Its signature
        is resolved, for a class a DI plugin supports from that plugin's description.

        A ``Provide`` becomes a provider with scope ``"app"`` with ``use_cache=True``, ``"handler"``
        otherwise, and its ``sync_to_thread``. A callable becomes a provider with scope
        ``"handler"``; a synchronous one that is not a class runs on the event loop, warning that
        it has no ``sync_to_thread``.

        Raises:
            DIRegistrationError: If a ``Provider``'s key is not ``key``, the provider cannot be
                created from the declaration, e.g. for a ``Provide`` of a synchronous callable
                without ``sync_to_thread``, or its signature cannot be read.
        """
        if isinstance(declaration, Provider):
            if declaration.key != key:
                raise DIRegistrationError(
                    f"Provider {_describe_provider(declaration)} has the key {_format_key(declaration.key)}, "
                    f"but is declared under the key {_format_key(key)}"
                )
            self._resolve_signature(declaration)
            return declaration

        cache_key = (id(declaration), key)
        if (cached := self._providers.get(cache_key)) is not None:
            return cached[1]

        fn: Callable[..., Any]
        if isinstance(declaration, Provide):
            fn = declaration.dependency
            scope = "app" if declaration.use_cache else "handler"
            sync_to_thread = declaration.sync_to_thread
        else:
            fn = declaration
            scope = "handler"
            sync_to_thread = None
            if _CallableForm.from_callable(fn) is _CallableForm.SYNC and not isclass(unwrap_partial(fn)):
                warn_implicit_sync_to_thread(fn)
                sync_to_thread = False
        provider = Provider(fn, key=key, scope=scope, sync_to_thread=sync_to_thread)
        self._resolve_signature(provider)
        self._providers[cache_key] = (declaration, provider)
        return provider

    def _resolve_signature(self, provider: Provider) -> None:
        if provider._resolved:
            return
        target = unwrap_partial(provider.fn)
        plugin = next((plugin for plugin in self._plugins.di if plugin.has_typed_init(target)), None)
        provider.resolve_signature(ParsedSignature.from_signature(*plugin.get_typed_init(target)) if plugin else None)


@dataclass
class HandlerErrorPrefix:
    handler: str
    paths: list[str]
    dependencies: tuple[DependencyKey, ...] = ()
    callable_: tuple[str, str] | None = None
    """The kind and the name of the callable the message is about, if it is not the handler's function"""

    @classmethod
    def for_handler(cls, handler: BaseRouteHandler) -> HandlerErrorPrefix:
        """Return the prefix naming ``handler`` by its ``name`` option, or its function's name, and its paths."""
        return cls(handler=handler.name or handler.handler_name, paths=sorted(handler.paths))

    def format(self, msg: str | None = None) -> str:
        paths = ",".join(sorted(self.paths))
        out = f"[paths={paths!r}, handler={self.handler!r}"
        if self.callable_:
            out += f", {self.callable_[0]}={self.callable_[1]!r}"
        if self.dependencies:
            out += f", dependencies={' -> '.join(_format_key(key) for key in reversed(self.dependencies))}"
        out += "]"
        if msg:
            out = f"{out} {msg}"
        return out

    def describe_callable(self) -> str:
        """Return a description of the callable the message is about, used in error messages"""
        kind, name = self.callable_ or ("handler", self.handler)
        return f"{kind} {name!r}"

    @contextlib.contextmanager
    def wrap_config_exception(self) -> Generator[None]:
        try:
            yield
        except ImproperlyConfiguredException as exc:
            new_msg = self.format(exc.detail)
            raise ImproperlyConfiguredException(new_msg) from exc
        except DIRegistrationError as exc:
            raise DIRegistrationError(self.format(str(exc))) from exc

    @contextlib.contextmanager
    def wrap_dto_exception(self) -> Generator[None]:
        """Prefix the message of a :class:`~litestar.exceptions.DTOFactoryException` raised in the block and re-raise
        the same exception, keeping its class, attributes and traceback.
        """
        try:
            yield
        except DTOFactoryException as exc:
            detail = exc.detail
            if not detail:
                exc.detail = self.format()
                raise
            prefixed = self.format(detail)
            exc.detail = prefixed
            exc.args = tuple(arg.replace(detail, prefixed, 1) if isinstance(arg, str) else arg for arg in exc.args)
            raise


def _has_handler_scope(declaration: Provider | Provide | AnyCallable) -> bool:
    if isinstance(declaration, Provider):
        return declaration.scope == "handler"
    return not (isinstance(declaration, Provide) and declaration.use_cache)


def _check_parameters_declared(target: InjectionTarget, signature: ParsedSignature) -> None:
    """Raise if a parameter of ``signature``, the signature ``target`` was created with, neither declares a
    dependency nor is bound by a :func:`functools.partial`.

    Raises:
        ImproperlyConfiguredException: If such a parameter exists.
    """
    declared = {dependency.parameter_name for dependency in target.dependencies}
    bound_by_partial = _bound_keywords_of_partial(target.fn)
    for name in signature.parameters:
        if name not in declared and name not in bound_by_partial:
            raise ImproperlyConfiguredException(f"Missing declaration for parameter {name!r}")


def _apply_layer_parameters_to_provider(provider: Provider, layer_parameters: LayerParameters) -> Provider:
    """Return ``provider`` if none of its parameters binds one of ``layer_parameters``, otherwise a
    provider of the same callable, kind, key, scope and ``sync_to_thread`` whose parameters that
    bind a layer parameter carry that layer parameter's declaration, see
    :func:`~litestar._request_parameters.declarations.apply_layer_parameters`.
    """
    signature = provider._signature
    if signature is None:  # a seed
        return provider
    applied = apply_layer_parameters(signature, layer_parameters)
    if applied is signature:
        return provider
    return type(provider)(
        provider.fn,
        kind=provider.kind,
        scope=provider.scope,
        key=provider.key,
        sync_to_thread=provider.sync_to_thread if provider._form is _CallableForm.SYNC else None,
        signature=applied,
    )


def _dependency_keys(callables: Iterable[InjectionTarget | Provider]) -> set[DependencyKey]:
    return {dependency.key for callable_ in callables for dependency in callable_.dependencies}


def _check_body_not_declared(callables: Iterable[tuple[str, InjectionTarget | Provider]], taker: str) -> None:
    """Raise if one of ``callables`` declares the body.

    Args:
        callables: The callables, each with a description used in error messages
        taker: A description of what does not take the body, used in error messages

    Raises:
        ImproperlyConfiguredException: If a parameter declares the body or the raw body.
    """
    for owner, callable_ in callables:
        body_parameter_names = {
            parameter.parameter_name for parameter in callable_.request_parameters if parameter.is_body
        }
        for dependency in callable_.dependencies:
            if dependency.key is RawBody or dependency.parameter_name in body_parameter_names:
                body = "the raw request body" if dependency.key is RawBody else "the request body"
                raise ImproperlyConfiguredException(
                    f"Parameter {dependency.parameter_name!r} of {owner} declares {body}, which {taker} does not take"
                )


_DEPRECATED_REQUEST_VALUES: Final[dict[Any, tuple[str, str]]] = {
    Headers: ("Headers", "headers"),
    QueryParams: ("QueryParams", "query_params"),
    RequestCookies: ("RequestCookies", "cookies"),
    Scope: ("Scope", "scope"),
}


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _warn_deprecated_request_values(
    callable_: InjectionTarget | Provider, prefix: HandlerErrorPrefix, *, connection: str | None
) -> None:
    deprecated = [
        (dependency.parameter_name, *_DEPRECATED_REQUEST_VALUES[dependency.key])
        for dependency in callable_.dependencies
        if dependency.key in _DEPRECATED_REQUEST_VALUES
    ]
    if not deprecated:
        return
    names = _join([repr(name) for name, _, _ in deprecated])
    types = _join([repr(type_name) for _, type_name, _ in deprecated])
    attributes = _join([repr(f"{connection or 'connection'}.{attribute}") for _, _, attribute in deprecated])
    if len(deprecated) == 1:
        message = f"Parameter {names} declares {types}, which is deprecated. Use {attributes}"
    else:
        message = f"Parameters {names} declare {types}, which are deprecated. Use {attributes}"
    if connection is None:
        message += " with 'connection: ASGIConnection'"
    warnings.warn(prefix.format(f"{message} instead"), LitestarDeprecationWarning, stacklevel=2)


def _describe_providers(providers: Iterable[Provider]) -> list[tuple[str, InjectionTarget | Provider]]:
    return [(f"provider {_format_key(provider.key)}", provider) for provider in providers]
