# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import functools
from functools import partial
from typing import TYPE_CHECKING, Any, NoReturn, cast

from litestar._layers.utils import narrow_dependencies, narrow_parameters, warn_parameters_mapping
from litestar._request_parameters.validation import create_request_param_validaton_fn
from litestar.dto import DTOData
from litestar.exceptions import (
    ImproperlyConfiguredException,
    LitestarException,
    NotAuthorizedException,
    ValidationException,
)
from litestar.middleware.constraints import check_middleware_constraints
from litestar.serialization import default_deserializer, default_serializer
from litestar.types import (
    Dependencies,
    Empty,
    ExceptionHandlersMap,
    Guard,
    Middleware,
    Parameters,
    TypeDecodersSequence,
    TypeEncodersMap,
)
from litestar.utils import ensure_async_callable, get_name, join_paths, normalize_path
from litestar.utils.deprecation import deprecated
from litestar.utils.empty import value_or_default
from litestar.utils.helpers import unwrap_partial
from litestar.utils.scope.state import ScopeState
from litestar.utils.signature import ParsedSignature, add_types_to_signature_namespace, merge_signature_namespaces

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Coroutine, Mapping, Sequence
    from typing import Self

    from litestar._request_parameters.declarations import RequestParameterDefinition
    from litestar.app import Litestar
    from litestar.connection import ASGIConnection
    from litestar.di import DependencyKey, DIContext, InjectionTarget, Provide, Provider
    from litestar.di._route_handler import HandlerInjectionSetup, HandlerInjectionTargets
    from litestar.dto import AbstractDTO
    from litestar.dto._backend import DTOBackend
    from litestar.plugins import PluginConfig
    from litestar.router import Router
    from litestar.routes import BaseRoute
    from litestar.security.guards import ComposableGuard
    from litestar.types import AsyncAnyCallable, Scope
    from litestar.types.callable_types import AnyCallable, AsyncGuard
    from litestar.types.empty import EmptyType
    from litestar.typing import FieldDefinition

__all__ = ("BaseRouteHandler",)


class BaseRouteHandler:
    """Base route handler.

    Serves as a subclass for all route handlers
    """

    __slots__ = (
        "_dto",
        "_dto_data_backend",
        "_dto_return_backend",
        "_injection_setup",
        "_instrumented_guards",
        "_parsed_data_field",
        "_parsed_fn_signature",
        "_parsed_return_field",
        "_return_dto",
        "_validate_guard_request_parameters",
        "_validate_request_parameters",
        "dependencies",
        "exception_handlers",
        "fn",
        "guards",
        "middleware",
        "name",
        "opt",
        "parameters",
        "paths",
        "plugin_configs",
        "signature_namespace",
        "type_decoders",
        "type_encoders",
    )

    _injection_setup: HandlerInjectionSetup
    """What injecting the handler's callables takes. Set on registration"""

    _instrumented_guards: tuple[AsyncGuard, ...]
    """The handler's guards as they are called with the connection and the handler, in
    the same order as 'BaseRouteHandler.guards'. Set on registration
    """

    _validate_guard_request_parameters: Callable[[ASGIConnection], Coroutine[Any, Any, dict[str, Any]]] | None
    """The validation pass over the request parameters the handler's guards and the dependencies of the
    guards declare, see :func:`~litestar._request_parameters.validation.create_request_param_validaton_fn`.
    ``None`` if there are none. Set on registration
    """

    _validate_request_parameters: Callable[[ASGIConnection], Coroutine[Any, Any, dict[str, Any]]] | None
    """The validation pass over the request parameters of the handler's function, dependencies and layers,
    see :func:`~litestar._request_parameters.validation.create_request_param_validaton_fn`. ``None`` if
    there are none. Set on registration
    """

    _dto_data_backend: DTOBackend | None
    """The backend of the handler's data DTO. Set on registration"""

    _dto_return_backend: DTOBackend | None
    """The backend of the handler's return DTO. Set on registration"""

    def __init__(
        self,
        path: str | Sequence[str] | None = None,
        *,
        fn: AsyncAnyCallable,
        dependencies: Dependencies | None = None,
        dto: type[AbstractDTO] | None | EmptyType = Empty,
        exception_handlers: ExceptionHandlersMap | None = None,
        guards: Sequence[Guard] | None = None,
        middleware: Sequence[Middleware] | None = None,
        name: str | None = None,
        opt: Mapping[str, Any] | None = None,
        return_dto: type[AbstractDTO] | None | EmptyType = Empty,
        signature_namespace: Mapping[str, Any] | None = None,
        signature_types: Sequence[Any] | None = None,
        parameters: Parameters | None = None,
        type_decoders: TypeDecodersSequence | None = None,
        type_encoders: TypeEncodersMap | None = None,
        plugin_configs: Sequence[PluginConfig] | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize ``HTTPRouteHandler``.

        Args:
            path: A path fragment for the route handler function or a sequence of path fragments. If not given defaults
                to ``/``
            fn: The handler function

                .. versionadded:: 3.0
            dependencies: A sequence of :class:`Provider <.di.Provider>` instances, or a mapping of names or types to providers, :class:`Provide <.di.Provide>` instances or callables.
            dto: :class:`AbstractDTO <.dto.base_dto.AbstractDTO>` to use for (de)serializing and
                validation of request data.
            exception_handlers: A mapping of status codes and/or exception types to handler functions.
            guards: A sequence of :class:`Guard <.types.Guard>` callables.
            middleware: A sequence of :class:`Middleware <.types.Middleware>`.
            name: A string identifying the route handler.
            opt: A string keyed mapping of arbitrary values that can be accessed in :class:`Guards <.types.Guard>` or
                wherever you have access to :class:`Request <.connection.Request>` or
                :class:`ASGI Scope <.types.Scope>`.
            return_dto: :class:`AbstractDTO <.dto.base_dto.AbstractDTO>` to use for serializing
                outbound response data.
            signature_namespace: A mapping of names to types for use in forward reference resolution during signature
                modelling.
            signature_types: A sequence of types for use in forward reference resolution during signature modelling.
                These types will be added to the signature namespace using their ``__name__`` attribute.
            type_decoders: A sequence of tuples, each composed of a predicate testing for type identity and a msgspec hook for deserialization.
            type_encoders: A mapping of types to callables that transform them into types supported for serialization.
            plugin_configs: A sequence of :class:`PluginConfig <.plugins.PluginConfig>` instances
            parameters: A sequence of :class:`parameter <.params.ParameterKwarg>` definitions that each set ``name``.
                A mapping of them is deprecated.
            **kwargs: Any additional kwarg - will be set in the opt dictionary.
        """
        self._parsed_fn_signature: ParsedSignature | EmptyType = Empty
        self._parsed_return_field: FieldDefinition | EmptyType = Empty
        self._parsed_data_field: FieldDefinition | None = None
        self._dto_data_backend = None
        self._dto_return_backend = None

        self.dependencies = narrow_dependencies(dependencies)
        """The dependencies of the handler, including those of its controller, routers and app once registered"""
        self._dto = dto
        self._return_dto = return_dto
        self.exception_handlers = exception_handlers or {}
        """The exception handlers of the handler, including those of its controller, routers and app once registered"""
        self.guards: tuple[AsyncGuard | ComposableGuard, ...] = (
            tuple(ensure_async_callable(guard) for guard in guards) if guards else ()
        )  # pyright: ignore[reportAttributeAccessIssue]
        """The guards of the handler, including those of its controller, routers and app once registered"""
        self.middleware = tuple(middleware) if middleware else ()
        """The middleware of the handler, including those of its controller, routers and app once registered"""
        self.name = name
        self.opt = dict(opt or {})
        self.opt.update(**kwargs)
        self.signature_namespace = add_types_to_signature_namespace(
            signature_types or [], dict(signature_namespace or {})
        )
        """The signature namespace of the handler, including those of its controller, routers and app once registered"""
        self.type_decoders = type_decoders or ()
        """The type decoders of the handler, including those of its controller, routers and app once registered"""
        self.type_encoders = type_encoders or {}
        """The type encoders of the handler, including those of its controller, routers and app once registered"""
        self.plugin_configs = tuple(plugin_configs or ())
        self.paths = (
            {normalize_path(p) for p in path} if path and isinstance(path, list) else {normalize_path(path or "/")}  # type: ignore[arg-type]
        )
        self.fn = fn
        warn_parameters_mapping(parameters)
        self.parameters = narrow_parameters(parameters)

    def _get_merge_opts(self, others: tuple[Router, ...]) -> dict[str, Any]:
        """Get kwargs for .merge.

        This is effectively the same as doing:

        for other in others:
            handler = handler.merge(other)

        The downside of that approach is that it creates a bunch of intermediate
        instances requires every subclass that adds properties to re-implement all the
        merging logic.
        With this approach, the subclass can instead override this method, call
        super()._get_merge_opts(), and extend the dict returned by it.

        The downside here is that we don't get type safety (as long as annotating
        **kwargs with TypedDicts isn't supported anyway).

        The plan is for this to go away in version 4, where we can move to fully static
        handler config, separating the logic and configuration entirely.
        """
        path = (
            functools.reduce(
                lambda a, b: join_paths([a, b]),
                (o.path for o in reversed(others)),
            )
            if others
            else ""
        )
        merge_opts: dict[str, Any] = {
            "fn": self.fn,
            "name": self.name,
            "path": [join_paths([path, p]) for p in self.paths],
        }
        parameters = [self.parameters]

        other: BaseRouteHandler | Router
        for other in (self, *others):  # type: ignore[assignment]
            merge_opts["dependencies"] = {**other.dependencies, **merge_opts.get("dependencies", {})}
            merge_opts["exception_handlers"] = {**other.exception_handlers, **merge_opts.get("exception_handlers", {})}
            merge_opts["guards"] = (*other.guards, *merge_opts.get("guards", ()))

            merge_opts["middleware"] = (*other.middleware, *merge_opts.get("middleware", ()))
            merge_opts["opt"] = {**other.opt, **merge_opts.get("opt", {})}
            merge_opts["type_decoders"] = (*merge_opts.get("type_decoders", ()), *other.type_decoders)
            merge_opts["type_encoders"] = {**other.type_encoders, **merge_opts.get("type_encoders", {})}
            merge_opts["plugin_configs"] = (*other.plugin_configs, *merge_opts.get("plugin_configs", ()))
            merge_opts["signature_namespace"] = merge_signature_namespaces(
                dict(other.signature_namespace), merge_opts.get("signature_namespace", {})
            )

            # '.dto' on the router is the dto config value supplied by the users,
            # whereas '.dto' on the handler is the fully resolved dto. The dto config on
            # the handler is stored under '._dto', so we have to do this little workaround
            if other is not self:
                other = cast("Router", other)  # mypy cannot narrow with the 'is not self' check
                merge_opts["dto"] = value_or_default(merge_opts.get("dto", Empty), other.dto)
                merge_opts["return_dto"] = value_or_default(merge_opts.get("return_dto", Empty), other.return_dto)
                try:
                    parameters.append(narrow_parameters(other.parameters))
                except ImproperlyConfiguredException as exc:
                    raise ImproperlyConfiguredException(
                        f"{exc.detail}, on the layer with the path {other.path!r}"
                    ) from exc

        # from the outermost layer inwards: a parameter stays replaced when a closer layer replaces its replacement
        merge_opts["parameters"] = functools.reduce(lambda outer, layer: layer.over(outer), reversed(parameters))
        # from the outermost layer inwards as well: a configuration is merged with the one for the same plugin class
        # that applies around its layer
        plugin_configs: dict[Any, PluginConfig] = {}
        for config in merge_opts["plugin_configs"]:
            outer = plugin_configs.pop(config.plugin_class, None)
            plugin_configs[config.plugin_class] = config if outer is None else config.merge(outer)
        merge_opts["plugin_configs"] = tuple(plugin_configs.values())
        merge_opts["dto"] = value_or_default(self._dto, merge_opts.get("dto", Empty))
        merge_opts["return_dto"] = value_or_default(self._return_dto, merge_opts.get("return_dto", Empty))

        return merge_opts

    def _with_changes(self, **kwargs: Any) -> Self:
        """Return a new instance of the handler, replacing attributes specified in **kwargs"""
        opts = self._get_merge_opts(())
        opts.update(kwargs)
        return type(self)(**opts)

    def merge(self, *others: Router) -> Self:
        return type(self)(**self._get_merge_opts(others))

    @property
    def handler_id(self) -> str:
        """A unique identifier used for generation of DTOs."""
        return f"{self!s}::{id(self)}"

    @property
    def default_deserializer(self) -> Callable[[Any, Any], Any]:
        """Get a default deserializer for the route handler.

        Returns:
            A default deserializer for the route handler.

        """
        return partial(default_deserializer, type_decoders=self.type_decoders)

    @property
    def default_serializer(self) -> Callable[[Any], Any]:
        """Get a default serializer for the route handler.

        Returns:
            A default serializer for the route handler.

        """
        return partial(default_serializer, type_encoders=self.type_encoders)

    @property
    def parsed_fn_signature(self) -> ParsedSignature:
        """Return the parsed signature of the handler function.

        This method is memoized so the computation occurs only once.

        Returns:
            A ParsedSignature instance
        """
        if self._parsed_fn_signature is Empty:
            self._parsed_fn_signature = ParsedSignature.from_fn(unwrap_partial(self.fn), self.signature_namespace)

        return self._parsed_fn_signature

    @property
    def parsed_return_field(self) -> FieldDefinition:
        if self._parsed_return_field is Empty:
            self._parsed_return_field = self.parsed_fn_signature.return_type
        return self._parsed_return_field

    @property
    def parsed_data_field(self) -> FieldDefinition | None:
        """The request body of an HTTP handler, or the data a websocket listener receives. Set on registration"""
        return self._parsed_data_field

    @property
    def handler_name(self) -> str:
        """Get the name of the handler function.

        Raises:
            ImproperlyConfiguredException: if handler fn is not set.

        Returns:
            Name of the handler function
        """
        return get_name(unwrap_partial(self.fn))

    def _raise_not_registered(self) -> NoReturn:
        raise LitestarException(
            f"Handler {self!r}: Accessing this attribute is unsafe until the handler has been "
            "registered with an application, as it may yield different results after registration."
        )

    @deprecated("3.0", removal_in="4.0", alternative=".type_encoders attribute")
    def resolve_type_encoders(self) -> TypeEncodersMap:
        """Return a merged type_encoders mapping.

        .. deprecated:: 3.0
            Use :attr:`type_encoders` instead

        Returns:
            A dict of type encoders
        """

        return self.type_encoders

    @deprecated("3.0", removal_in="4.0", alternative=".type_decoders attribute")
    def resolve_type_decoders(self) -> TypeDecodersSequence:
        """Return the merged type_decoders.

        .. deprecated:: 3.0
            Use :attr:`type_decoders` instead

        Returns:
            A sequence of type decoders
        """

        return self.type_decoders

    @deprecated("3.0", removal_in="4.0", alternative=".parameter_field_definitions property")
    def resolve_layered_parameters(self) -> dict[str, FieldDefinition]:
        return self.parameter_field_definitions

    @property
    def parameter_field_definitions(self) -> dict[str, FieldDefinition]:
        """Return all parameters declared above the handler.

        One given in a mapping is keyed by its key in it, one given in a sequence by the
        :attr:`~litestar.di.RequestParameter.key` of the request parameter it declares.
        """
        return {
            key: parameter.field_definition
            for key, parameter in (*self.parameters.keyed.items(), *self.parameters.named.items())
        }

    @deprecated("3.0", removal_in="4.0", alternative=".guards attribute")
    def resolve_guards(self) -> tuple[Guard, ...]:
        """Return all guards in the handlers scope, starting from highest to current layer.

        .. deprecated:: 3.0
            Use :attr:`guards` instead
        """

        return self.guards

    @deprecated("3.0", removal_in="4.0", alternative=".dependencies attribute")
    def resolve_dependencies(self) -> dict[DependencyKey, Provider | Provide | AnyCallable]:
        """Return all dependencies correlating to handler function's kwargs that exist in the handler's scope.

        .. deprecated:: 3.0
            Use :attr:`dependencies` instead
        """

        return self.dependencies

    @deprecated("3.0", removal_in="4.0", alternative=".middleware attribute")
    def resolve_middleware(self) -> tuple[Middleware, ...]:
        """Return registered middlewares

        .. deprecated:: 3.0
            Use :attr:`middleware` instead
        """

        return self.middleware

    @deprecated("3.0", removal_in="4.0", alternative=".exception_handlers attribute")
    def resolve_exception_handlers(self) -> ExceptionHandlersMap:
        """Resolve the exception_handlers by starting from the route handler and moving up.

        .. deprecated:: 3.0
            Use :attr:`exception_handlers` instead

        This method is memoized so the computation occurs only once.
        """

        return self.exception_handlers

    @deprecated("3.0", removal_in="4.0", alternative=".signature_namespace attribute")
    def resolve_signature_namespace(self) -> dict[str, Any]:
        """Build the route handler signature namespace dictionary by going from top to bottom

        .. deprecated:: 3.0
            Use :attr:`signature_namespace` instead
        """

        return self.signature_namespace

    @property
    def data_dto(self) -> type[AbstractDTO] | None:
        """The :class:`DTO <.dto.base_dto.AbstractDTO>` for the request data. Set on registration"""
        if self._dto is Empty:
            self._raise_not_registered()
        return self._dto

    @deprecated("3.0", removal_in="4.0", alternative=".data_dto attribute")
    def resolve_data_dto(self) -> type[AbstractDTO] | None:
        return self.data_dto

    def _resolve_data_dto(self, app: Litestar) -> type[AbstractDTO] | None:
        """Resolve the data_dto by starting from the route handler and moving up.
        If a handler is found it is returned, otherwise None is set.
        This method is memoized so the computation occurs only once.

        Returns:
            An optional :class:`DTO type <.dto.base_dto.AbstractDTO>`
        """
        data_dto: type[AbstractDTO] | None = None
        if (_data_dto := self._dto) is not Empty:
            data_dto = _data_dto
        elif self.parsed_data_field and (
            plugin_for_data_type := next(
                (
                    plugin
                    for plugin in app.plugins.serialization
                    if self.parsed_data_field.match_predicate_recursively(plugin.supports_type)
                ),
                None,
            )
        ):
            data_dto = plugin_for_data_type.create_dto_for_type(self.parsed_data_field)

        if self.parsed_data_field and data_dto and self._dto_data_backend is None:
            self._dto_data_backend = data_dto.create_for_field_definition(
                field_definition=self.parsed_data_field,
                handler_id=self.handler_id,
            )

        return data_dto

    @property
    def return_dto(self) -> type[AbstractDTO] | None:
        """The :class:`DTO <.dto.base_dto.AbstractDTO>` for the response data. Set on registration"""
        if self._return_dto is Empty:
            self._raise_not_registered()
        return self._return_dto

    @deprecated("3.0", removal_in="4.0", alternative=".return_dto attribute")
    def resolve_return_dto(self) -> type[AbstractDTO] | None:
        return self.return_dto

    def _resolve_return_dto(self, app: Litestar, data_dto: type[AbstractDTO] | None) -> type[AbstractDTO] | None:
        """Resolve the return_dto by starting from the route handler and moving up.
        If a handler is found it is returned, otherwise None is set.
        This method is memoized so the computation occurs only once.

        Returns:
            An optional :class:`DTO type <.dto.base_dto.AbstractDTO>`
        """
        if (_return_dto := self._return_dto) is not Empty:
            return_dto: type[AbstractDTO] | None = _return_dto
        elif data_dto is not None and data_dto.is_supported_model_type_field(self.parsed_return_field):
            return_dto = data_dto
        elif plugin_for_return_type := next(
            (
                plugin
                for plugin in app.plugins.serialization
                if self.parsed_return_field.match_predicate_recursively(plugin.supports_type)
            ),
            None,
        ):
            return_dto = plugin_for_return_type.create_dto_for_type(self.parsed_return_field)
        else:
            return_dto = data_dto

        if return_dto and return_dto.is_supported_model_type_field(self.parsed_return_field):
            if self._dto_return_backend is None:
                self._dto_return_backend = return_dto.create_for_field_definition(
                    field_definition=self.parsed_return_field,
                    handler_id=self.handler_id,
                )
            resolved_return_dto = return_dto
        else:
            resolved_return_dto = None

        return resolved_return_dto

    def _create_di_request_context(self, app_ctx: DIContext | None, scope: Scope) -> DIContext:
        """Return the request's dependency context, not yet entered: nested in ``app_ctx`` if the app has one, and
        resolving through the handler's registry. It is stored in the scope state.
        """
        request_ctx = self._injection_setup.request_context.create(app_ctx)
        ScopeState.from_scope(scope).dependency_context = request_ctx
        return request_ctx

    def _instrument_callables(self, injection_targets: HandlerInjectionTargets) -> None:
        """Instrument the handler's callables that take dependencies as ``injection_targets`` and keep the
        injection target of each: here the guards that are a :class:`~litestar.security.guards.ComposableGuard`.
        A subclass instruments its own callables in an override that calls this method.
        """
        from litestar.security.guards import ComposableGuard

        self._instrumented_guards = tuple(
            partial(
                self._call_guard_with_context,
                guard=guard,
                injection_target=injection_targets.instrument_guard(guard),
            )
            if isinstance(guard, ComposableGuard)
            else guard
            for guard in self.guards
        )

    @staticmethod
    async def _call_guard_with_context(
        connection: ASGIConnection,
        route_handler: BaseRouteHandler,
        guard: ComposableGuard,
        injection_target: InjectionTarget,
    ) -> None:
        context = cast("DIContext", ScopeState.from_scope(connection.scope).handler_dependency_context)
        await guard(**await context.solve_arguments(injection_target))

    def _create_request_parameter_validation(
        self, definitions: Collection[RequestParameterDefinition], data_dto: type[AbstractDTO] | None = None
    ) -> Callable[[ASGIConnection], Coroutine[Any, Any, dict[str, Any]]] | None:
        """Return the validation pass over ``definitions``, see
        :func:`~litestar._request_parameters.validation.create_request_param_validaton_fn`. ``None`` without
        definitions.

        Args:
            definitions: The request parameters to validate
            data_dto: The DTO decoding the body, if there is one
        """
        if not definitions:
            return None
        return create_request_param_validaton_fn(definitions, data_dto=data_dto, type_decoders=self.type_decoders)

    def _create_guard_request_parameter_validation(
        self, definitions: Collection[RequestParameterDefinition]
    ) -> Callable[[ASGIConnection], Coroutine[Any, Any, dict[str, Any]]] | None:
        """Return the validation pass over ``definitions``, the request parameters the guards and the
        dependencies of the guards declare. It raises a :exc:`~litestar.exceptions.NotAuthorizedException` for a
        missing or invalid parameter. ``None`` without definitions.
        """
        validate = self._create_request_parameter_validation(definitions)
        if validate is None:
            return None

        async def validate_unauthorized_if_invalid(connection: ASGIConnection) -> dict[str, Any]:
            try:
                return await validate(connection)
            except ValidationException as exc:
                # a request that is not authorized does not get to know what the guards expect
                raise NotAuthorizedException from exc

        return validate_unauthorized_if_invalid

    def _create_di_handler_context(self, connection: ASGIConnection, seeds: dict[Any, Any]) -> DIContext:
        """Return the handler's dependency context for ``connection``, not yet entered: nested in the request's
        and seeded with ``seeds``, the seeds that have a value so far. It is stored in the scope state.
        """
        scope_state = ScopeState.from_scope(connection.scope)
        request_ctx = cast("DIContext", scope_state.dependency_context)
        scope_state.handler_dependency_context = handler_ctx = self._injection_setup.handler_context.create(
            request_ctx, seeds, allow_lazy_seeds=True
        )
        return handler_ctx

    async def authorize_connection(self, connection: ASGIConnection) -> None:
        """Ensure the connection is authorized by running all the route guards in scope."""
        for guard in self._instrumented_guards:
            await guard(connection, self)

    def on_registration(self, route: BaseRoute, app: Litestar) -> None:
        """Called once per handler when the app object is instantiated.

        Args:
            route: The route this handler is being registered on
            app: The application instance

        Returns:
            None
        """

        self._apply_plugin_configs(app)
        self._dto = self._resolve_data_dto(app=app)
        self._return_dto = self._resolve_return_dto(app=app, data_dto=self._dto)

        self._validate_handler_function()

        check_middleware_constraints(self.middleware)

    def _apply_plugin_configs(self, app: Litestar) -> None:
        from litestar.plugins import TypePlugin

        for config in self.plugin_configs:
            plugins = app.plugins.get_configurable(config.plugin_class)
            if not plugins:
                raise ImproperlyConfiguredException(
                    f"{self} declares the plugin configuration {config!r}, but the application has no plugin of the "
                    f"class {config.plugin_class.__name__}"
                )
            # 'Litestar._apply_type_plugins' adds the type decoder and the type encoder of a type plugin as partials
            # of its 'decode' and 'encode'
            for plugin in plugins:
                if not isinstance(plugin, TypePlugin):
                    continue
                self.type_decoders = tuple(
                    (predicate, partial(plugin.decode, config=config))
                    if isinstance(decoder, partial) and decoder.func == plugin.decode
                    else (predicate, decoder)
                    for predicate, decoder in self.type_decoders
                )
                encoder = self.type_encoders.get(plugin.supported_type)
                if isinstance(encoder, partial) and encoder.func == plugin.encode:
                    self.type_encoders = {
                        **self.type_encoders,
                        plugin.supported_type: partial(plugin.encode, config=config),
                    }

    def _validate_handler_function(self) -> None:
        """Validate the route handler function once set by inspecting its return annotations."""
        if self.parsed_data_field is not None and self.parsed_data_field.is_subclass_of(DTOData) and not self.data_dto:
            raise ImproperlyConfiguredException(
                f"Handler function {self.handler_name} has a data parameter that is a subclass of DTOData but no "
                "DTO has been registered for it."
            )

    def __str__(self) -> str:
        """Return a unique identifier for the route handler.

        Returns:
            A string
        """
        target: type[AsyncAnyCallable] | AsyncAnyCallable  # pyright: ignore[reportInvalidTypeForm]
        target = unwrap_partial(self.fn)
        if not hasattr(target, "__qualname__"):
            target = type(target)
        return f"{target.__module__}.{target.__qualname__}"
