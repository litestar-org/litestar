# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import functools
from functools import partial
from typing import TYPE_CHECKING, Any, NoReturn, cast

from litestar._layers.utils import narrow_dependencies, narrow_parameters, warn_parameters_mapping
from litestar._request_parameters.validation import create_request_param_validaton_fn
from litestar.dto._applicability import read_dto_declaration, resolve_data_backend, resolve_return_backend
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
        "_inherited_dto",
        "_inherited_return_dto",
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
        self._dto = dto
        self._return_dto = return_dto
        self._inherited_dto: type[AbstractDTO] | None | EmptyType = Empty
        self._inherited_return_dto: type[AbstractDTO] | None | EmptyType = Empty
        self.exception_handlers = exception_handlers or {}
        self.guards: tuple[AsyncGuard | ComposableGuard, ...] = (
            tuple(ensure_async_callable(guard) for guard in guards) if guards else ()
        )  # pyright: ignore[reportAttributeAccessIssue]
        self.middleware = tuple(middleware) if middleware else ()
        self.name = name
        self.opt = dict(opt or {})
        self.opt.update(**kwargs)
        self.signature_namespace = add_types_to_signature_namespace(
            signature_types or [], dict(signature_namespace or {})
        )
        self.type_decoders = type_decoders or ()
        self.type_encoders = type_encoders or {}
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

        The ``dto`` and ``return_dto`` of the closest layer in ``others`` that declares them are carried as
        ``inherited_dto`` and ``inherited_return_dto``, which are not constructor keywords: :meth:`_from_merge_opts`
        removes them from the opts and assigns them to the created handler.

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

        inherited_dto = self._inherited_dto
        inherited_return_dto = self._inherited_return_dto
        other: BaseRouteHandler | Router
        for other in (self, *others):  # type: ignore[assignment]
            merge_opts["dependencies"] = {**other.dependencies, **merge_opts.get("dependencies", {})}
            merge_opts["exception_handlers"] = {**other.exception_handlers, **merge_opts.get("exception_handlers", {})}
            merge_opts["guards"] = (*other.guards, *merge_opts.get("guards", ()))

            merge_opts["middleware"] = (*other.middleware, *merge_opts.get("middleware", ()))
            merge_opts["opt"] = {**other.opt, **merge_opts.get("opt", {})}
            merge_opts["type_decoders"] = (*merge_opts.get("type_decoders", ()), *other.type_decoders)
            merge_opts["type_encoders"] = {**other.type_encoders, **merge_opts.get("type_encoders", {})}
            merge_opts["signature_namespace"] = merge_signature_namespaces(
                dict(other.signature_namespace), merge_opts.get("signature_namespace", {})
            )

            # '.dto' on the router is the dto config value supplied by the users,
            # whereas '.dto' on the handler is the fully resolved dto. The dto config on
            # the handler is stored under '._dto', so we have to do this little workaround
            if other is not self:
                other = cast("Router", other)  # mypy cannot narrow with the 'is not self' check
                inherited_dto = value_or_default(inherited_dto, other.dto)
                inherited_return_dto = value_or_default(inherited_return_dto, other.return_dto)
                try:
                    parameters.append(narrow_parameters(other.parameters))
                except ImproperlyConfiguredException as exc:
                    raise ImproperlyConfiguredException(
                        f"{exc.detail}, on the layer with the path {other.path!r}"
                    ) from exc

        # from the outermost layer inwards: a parameter stays replaced when a closer layer replaces its replacement
        merge_opts["parameters"] = functools.reduce(lambda outer, layer: layer.over(outer), reversed(parameters))
        merge_opts["dto"] = self._dto
        merge_opts["return_dto"] = self._return_dto
        merge_opts["inherited_dto"] = inherited_dto
        merge_opts["inherited_return_dto"] = inherited_return_dto

        return merge_opts

    def _with_changes(self, **kwargs: Any) -> Self:
        """Return a new instance of the handler, replacing attributes specified in **kwargs"""
        opts = self._get_merge_opts(())
        opts.update(kwargs)
        return self._from_merge_opts(opts)

    def merge(self, *others: Router) -> Self:
        return self._from_merge_opts(self._get_merge_opts(others))

    def _from_merge_opts(self, opts: dict[str, Any]) -> Self:
        inherited_dto = opts.pop("inherited_dto", Empty)
        inherited_return_dto = opts.pop("inherited_return_dto", Empty)
        handler = type(self)(**opts)
        handler._inherited_dto = inherited_dto
        handler._inherited_return_dto = inherited_return_dto
        return handler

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

        Returns:
            A dict of type encoders
        """

        return self.type_encoders

    @deprecated("3.0", removal_in="4.0", alternative=".type_decoders attribute")
    def resolve_type_decoders(self) -> TypeDecodersSequence:
        """Return a merged type_encoders mapping.

        Returns:
            A dict of type encoders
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
        """Return all guards in the handlers scope, starting from highest to current layer."""

        return self.guards

    @deprecated("3.0", removal_in="4.0", alternative=".dependencies attribute")
    def resolve_dependencies(self) -> dict[DependencyKey, Provider | Provide | AnyCallable]:
        """Return all dependencies correlating to handler function's kwargs that exist in the handler's scope."""

        return self.dependencies

    @deprecated("3.0", removal_in="4.0", alternative=".middleware attribute")
    def resolve_middleware(self) -> tuple[Middleware, ...]:
        """Return registered middlewares"""

        return self.middleware

    @deprecated("3.0", removal_in="4.0", alternative=".exception_handlers attribute")
    def resolve_exception_handlers(self) -> ExceptionHandlersMap:
        """Resolve the exception_handlers by starting from the route handler and moving up.

        This method is memoized so the computation occurs only once.
        """

        return self.exception_handlers

    @deprecated("3.0", removal_in="4.0", alternative=".signature_namespace attribute")
    def resolve_signature_namespace(self) -> dict[str, Any]:
        """Build the route handler signature namespace dictionary by going from top to bottom"""

        return self.signature_namespace

    @property
    def data_dto(self) -> type[AbstractDTO] | None:
        if (declared := read_dto_declaration(self, is_data_field=True)[0]) is Empty:
            self._raise_not_registered()
        return declared

    @deprecated("3.0", removal_in="4.0", alternative=".data_dto attribute")
    def resolve_data_dto(self) -> type[AbstractDTO] | None:
        return self.data_dto

    def _resolve_data_dto(self, app: Litestar) -> type[AbstractDTO] | None:
        """Resolve the data DTO from the handler's declaration, the layers above it and the serialization plugins,
        and build :attr:`_dto_data_backend` if it applies to the handler's data.

        Returns:
            An optional :class:`DTO type <.dto.base_dto.AbstractDTO>`
        """
        data_dto, self._dto_data_backend = resolve_data_backend(self, app)
        return data_dto

    @property
    def return_dto(self) -> type[AbstractDTO] | None:
        if (declared := read_dto_declaration(self, is_data_field=False)[0]) is Empty:
            self._raise_not_registered()
        return declared

    @deprecated("3.0", removal_in="4.0", alternative=".return_dto attribute")
    def resolve_return_dto(self) -> type[AbstractDTO] | None:
        return self.return_dto

    def _resolve_return_dto(self, app: Litestar, data_dto: type[AbstractDTO] | None) -> type[AbstractDTO] | None:
        """Resolve the return DTO from the handler's declaration, the layers above it, ``data_dto`` and the
        serialization plugins, and build :attr:`_dto_return_backend`.

        Returns:
            The :class:`DTO type <.dto.base_dto.AbstractDTO>` that applies to the return value, if any
        """
        return_dto, self._dto_return_backend = resolve_return_backend(self, app, data_dto)
        return return_dto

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
        return create_request_param_validaton_fn(
            definitions,
            data_dto=data_dto,
            type_decoders=self.type_decoders,
            data_passes_none=bool(data_dto and self._dto_data_backend and self._dto_data_backend._passes_none),
        )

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

        from litestar.di._route_handler import HandlerErrorPrefix

        with HandlerErrorPrefix.for_handler(self).wrap_dto_exception():
            data_dto = self._resolve_data_dto(app=app)
            self._return_dto = self._resolve_return_dto(app=app, data_dto=data_dto)
            self._dto = data_dto if self._dto_data_backend is not None else None

        self._validate_handler_function()

        check_middleware_constraints(self.middleware)

    def _validate_handler_function(self) -> None:
        """Hook to validate the route handler function when the handler is registered. It does nothing here;
        subclasses override it.
        """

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
