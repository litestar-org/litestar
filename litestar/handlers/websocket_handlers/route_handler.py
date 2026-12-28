from __future__ import annotations

from typing import TYPE_CHECKING, Any

from litestar.connection import WebSocket
from litestar.exceptions import ImproperlyConfiguredException
from litestar.handlers import BaseRouteHandler
from litestar.types import Empty
from litestar.types.builtin_types import NoneType
from litestar.utils import deprecated
from litestar.utils.predicates import is_async_callable
from litestar.utils.scope.state import ScopeState

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from litestar import Litestar, Router
    from litestar.di import InjectionTarget
    from litestar.di._route_handler import HandlerInjectionTargets
    from litestar.routes import BaseRoute
    from litestar.types import AsyncAnyCallable, Dependencies, ExceptionHandler, Guard, Middleware, Parameters


class WebsocketRouteHandler(BaseRouteHandler):
    __slots__ = ("_fn_injection_target", "_websocket_class")

    _fn_injection_target: InjectionTarget
    """The handler's function as an injection target. Set on registration"""

    def __init__(
        self,
        path: str | list[str] | None = None,
        *,
        fn: AsyncAnyCallable,
        dependencies: Dependencies | None = None,
        exception_handlers: dict[int | type[Exception], ExceptionHandler] | None = None,
        guards: Sequence[Guard] | None = None,
        middleware: Sequence[Middleware] | None = None,
        name: str | None = None,
        opt: dict[str, Any] | None = None,
        signature_namespace: Mapping[str, Any] | None = None,
        websocket_class: type[WebSocket] | None = None,
        parameters: Parameters | None = None,
        **kwargs: Any,
    ) -> None:
        """Route handler for WebSocket routes.

        Args:
            path: A path fragment for the route handler function or a sequence of path fragments. If not given defaults
                to ``/``
            fn: The handler function

                .. versionadded:: 3.0
            dependencies: A sequence of :class:`Provider <.di.Provider>` instances, or a mapping of names or types to providers, :class:`Provide <.di.Provide>` instances or callables.
            exception_handlers: A mapping of status codes and/or exception types to handler functions.
            guards: A sequence of :class:`Guard <.types.Guard>` callables.
            middleware: A sequence of :class:`Middleware <.types.Middleware>`.
            name: A string identifying the route handler.
            opt: A string keyed mapping of arbitrary values that can be accessed in :class:`Guards <.types.Guard>` or
                wherever you have access to :class:`Request <.connection.Request>` or
                :class:`ASGI Scope <.types.Scope>`.
            signature_namespace: A mapping of names to types for use in forward reference resolution during signature modelling.
            type_encoders: A mapping of types to callables that transform them into types supported for serialization.
            plugin_configs: A sequence of :class:`PluginConfig <.plugins.PluginConfig>` instances
            websocket_class: A custom subclass of :class:`WebSocket <.connection.WebSocket>` to be used as route handler's
                default websocket class.
            parameters: A sequence of :class:`parameter <.params.ParameterKwarg>` definitions that each set ``name``.
                A mapping of them is deprecated.
            **kwargs: Any additional kwarg - will be set in the opt dictionary.
        """
        self._websocket_class = websocket_class

        super().__init__(
            fn=fn,
            path=path,
            dependencies=dependencies,
            exception_handlers=exception_handlers,
            guards=guards,
            middleware=middleware,
            name=name,
            opt=opt,
            signature_namespace=signature_namespace,
            parameters=parameters,
            **kwargs,
        )

    def _get_merge_opts(self, others: tuple[Router, ...]) -> dict[str, Any]:
        merge_opts = super()._get_merge_opts(others)
        merge_opts["websocket_class"] = self._websocket_class or next(
            (o.websocket_class for o in others if o.websocket_class), None
        )

        return merge_opts

    @deprecated("3.0", removal_in="4.0", alternative=".websocket_class property")
    def resolve_websocket_class(self) -> type[WebSocket]:
        """Return the closest custom WebSocket class in the owner graph or the default Websocket class.

        .. deprecated:: 3.0
            Use :attr:`websocket_class` instead

        This method is memoized so the computation occurs only once.

        Returns:
            The default :class:`WebSocket <.connection.WebSocket>` class for the route handler.
        """
        return self.websocket_class

    @property
    def websocket_class(self) -> type[WebSocket]:
        """The :class:`WebSocket <.connection.WebSocket>` class of the route handler."""
        return self._websocket_class or WebSocket

    def _validate_handler_function(self) -> None:
        """Validate the route handler function once it's set by inspecting its return annotations."""
        super()._validate_handler_function()

        if not self.parsed_fn_signature.return_type.is_subclass_of(NoneType):
            raise ImproperlyConfiguredException(f"{self}: WebSocket handlers must return 'None'")

        if not is_async_callable(self.fn):
            raise ImproperlyConfiguredException(f"{self}: WebSocket handler functions must be asynchronous")

    def _instrument_callables(self, injection_targets: HandlerInjectionTargets) -> None:
        super()._instrument_callables(injection_targets)
        self._fn_injection_target = injection_targets.instrument_function()

    def on_registration(self, route: BaseRoute, app: Litestar) -> None:
        super().on_registration(route=route, app=app)

        from litestar.di._route_handler import HandlerInjectionTargets

        injection_targets = HandlerInjectionTargets(self)
        self._instrument_callables(injection_targets)
        self._injection_setup = setup = injection_targets.create_injection_setup(
            app, connection_class=self.websocket_class, accepts_body=False
        )
        self._validate_guard_request_parameters = self._create_guard_request_parameter_validation(
            setup.guard_request_parameters
        )
        self._validate_request_parameters = self._create_request_parameter_validation(setup.handler_request_parameters)

    async def handle(self, connection: WebSocket[Any, Any, Any]) -> None:
        """ASGI app that creates a WebSocket from the passed in args, and then awaits the handler function.

        Args:
            connection: WebSocket connection

        Returns:
            None
        """

        setup = self._injection_setup
        # the seeds of the handler context. the validated request parameters
        # the guards and their dependencies declare, and the socket
        validate = self._validate_guard_request_parameters
        seeds: dict[Any, Any] = await validate(connection) if validate else {}
        for key in setup.connection_seed_keys:
            seeds[key] = connection
        try:
            async with self._create_di_handler_context(connection, seeds) as handler_context:
                if self.guards:
                    await self.authorize_connection(connection=connection)
                if validate := self._validate_request_parameters:
                    values: dict[Any, Any] = await validate(connection)
                    handler_context.seed(values)
                await self.fn(**await handler_context.solve_arguments(self._fn_injection_target))
        finally:
            # the handler context holds the connection, which holds the scope state,
            # forming a reference cycle. clearing this explicitly is a bit faster
            ScopeState.from_scope(connection.scope).handler_dependency_context = Empty


def websocket(
    path: str | list[str] | None = None,
    *,
    dependencies: Dependencies | None = None,
    exception_handlers: dict[int | type[Exception], ExceptionHandler] | None = None,
    guards: list[Guard] | None = None,
    middleware: list[Middleware] | None = None,
    name: str | None = None,
    opt: dict[str, Any] | None = None,
    signature_namespace: Mapping[str, Any] | None = None,
    websocket_class: type[WebSocket] | None = None,
    handler_class: type[WebsocketRouteHandler] = WebsocketRouteHandler,
    **kwargs: Any,
) -> Callable[[AsyncAnyCallable], WebsocketRouteHandler]:
    """Create a :class:`WebsocketRouteHandler`.

    Args:
        path: A path fragment for the route handler function or a sequence of path fragments. If not given defaults
            to ``/``
        dependencies: A sequence of :class:`Provider <.di.Provider>` instances, or a mapping of names or types to providers, :class:`Provide <.di.Provide>` instances or callables.
        exception_handlers: A mapping of status codes and/or exception types to handler functions.
        guards: A sequence of :class:`Guard <.types.Guard>` callables.
        middleware: A sequence of :class:`Middleware <.types.Middleware>`.
        name: A string identifying the route handler.
        opt: A string keyed mapping of arbitrary values that can be accessed in :class:`Guards <.types.Guard>` or
            wherever you have access to :class:`Request <.connection.Request>` or
            :class:`ASGI Scope <.types.Scope>`.
        signature_namespace: A mapping of names to types for use in forward reference resolution during signature modelling.
        type_encoders: A mapping of types to callables that transform them into types supported for serialization.
        plugin_configs: A sequence of :class:`PluginConfig <.plugins.PluginConfig>` instances
        websocket_class: A custom subclass of :class:`WebSocket <.connection.WebSocket>` to be used as route handler's
            default websocket class.
        parameters: A sequence of :class:`parameter <.params.ParameterKwarg>` definitions that each set ``name``.
            A mapping of them is deprecated.
        handler_class: Route handler class instantiated by the decorator
        **kwargs: Any additional kwarg - will be set in the opt dictionary.
    """

    def decorator(fn: AsyncAnyCallable) -> WebsocketRouteHandler:
        return handler_class(
            path=path,
            fn=fn,
            dependencies=dependencies,
            exception_handlers=exception_handlers,
            guards=guards,
            middleware=middleware,
            name=name,
            opt=opt,
            signature_namespace=signature_namespace,
            websocket_class=websocket_class,
            **kwargs,
        )

    return decorator
