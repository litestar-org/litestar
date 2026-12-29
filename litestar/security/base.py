from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import field
from typing import TYPE_CHECKING, Any, Generic, TypeVar, cast

from litestar import Response
from litestar._layers.utils import narrow_dependencies
from litestar.middleware._utils import build_exclude_path_pattern, should_bypass_operation
from litestar.openapi.spec import Operation
from litestar.plugins import OpenAPIDocumentPlugin
from litestar.utils.sync import ensure_async_callable

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from litestar.config.app import AppConfig
    from litestar.connection import ASGIConnection
    from litestar.enums import MediaType, OpenAPIMediaType
    from litestar.handlers import HTTPRouteHandler
    from litestar.middleware.authentication import AbstractAuthenticationMiddleware
    from litestar.openapi.spec import Components, SecurityRequirement
    from litestar.types import (
        ControllerRouterHandler,
        Dependencies,
        Guard,
        Method,
        ResponseCookies,
        Scopes,
        SyncOrAsyncUnion,
        TypeEncodersMap,
    )

__all__ = ("AbstractSecurityConfig",)

UserType = TypeVar("UserType")
AuthType = TypeVar("AuthType")


class AbstractSecurityConfig(ABC, Generic[UserType, AuthType]):
    """A base class for Security Configs - this class can be used on the application level
    or be manually configured on the router / controller level to provide auth.
    """

    authentication_middleware_class: type[AbstractAuthenticationMiddleware]
    """The authentication middleware class to use.

    Must inherit from
    :class:`AbstractAuthenticationMiddleware <litestar.middleware.authentication.AbstractAuthenticationMiddleware>`
    """
    guards: Iterable[Guard] | None = None
    """An iterable of guards to call for requests, providing authorization functionalities."""
    exclude: str | list[str] | None = None
    """A pattern or list of patterns to skip in the authentication middleware, matched against the request path."""
    exclude_path_pattern: str | list[str] | None = None
    """A pattern or list of patterns to skip in the authentication middleware, matched against the handler path at
    startup.

    See :attr:`~litestar.middleware.ASGIMiddleware.exclude_path_pattern`.
    """
    exclude_opt_key: str = "exclude_from_auth"
    """An identifier to use on routes to disable authentication and authorization checks for a particular route."""
    exclude_http_methods: Sequence[Method] | None = field(default_factory=lambda: cast("Sequence[Method]", ["OPTIONS"]))
    """A sequence of http methods that do not require authentication. Defaults to ['OPTIONS']"""
    scopes: Scopes | None = None
    """ASGI scopes processed by the authentication middleware, if ``None``, both ``http`` and ``websocket`` will be
    processed."""
    route_handlers: Iterable[ControllerRouterHandler] | None = None
    """An optional iterable of route handlers to register."""
    dependencies: Dependencies | None = None
    """A sequence of :class:`Provider <.di.Provider>` instances, or a mapping of names or types to providers, :class:`Provide <.di.Provide>` instances or callables."""
    retrieve_user_handler: Callable[[Any, ASGIConnection], SyncOrAsyncUnion[Any | None]]
    """Callable that receives the ``auth`` value from the authentication middleware and returns a ``user`` value.

    Notes:
        - User and Auth can be any arbitrary values specified by the security backend.
        - The User and Auth values will be set by the middleware as ``scope["user"]`` and ``scope["auth"]`` respectively.
          Once provided, they can access via the ``connection.user`` and ``connection.auth`` properties.
        - The callable can be sync or async. If it is sync, it will be wrapped to support async.

    """
    type_encoders: TypeEncodersMap | None = None
    """A mapping of types to callables that transform them into types supported for serialization."""

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        """Handle app init by injecting middleware, guards etc. into the app. This method can be used only on the app
        level.

        Args:
            app_config: An instance of :class:`AppConfig <.config.app.AppConfig>`

        Returns:
            The :class:`AppConfig <.config.app.AppConfig>`.
        """
        app_config.middleware.insert(0, self.middleware)

        if app_config.openapi_config:
            app_config.plugins.append(SecurityOpenAPIPlugin(self))

        if self.guards:
            app_config.guards.extend(self.guards)

        if self.dependencies:
            app_config.dependencies.update(narrow_dependencies(self.dependencies))

        if self.route_handlers:
            app_config.route_handlers.extend(self.route_handlers)

        if self.type_encoders is None:
            self.type_encoders = app_config.type_encoders

        return app_config

    def create_response(
        self,
        content: Any | None,
        status_code: int,
        media_type: MediaType | OpenAPIMediaType | str,
        headers: dict[str, Any] | None = None,
        cookies: ResponseCookies | None = None,
    ) -> Response[Any]:
        """Create a response object.

        Handles setting the type encoders mapping on the response.

        Args:
            content: A value for the response body that will be rendered into bytes string.
            status_code: An HTTP status code.
            media_type: A value for the response 'Content-Type' header.
            headers: A string keyed dictionary of response headers. Header keys are insensitive.
            cookies: A list of :class:`Cookie <litestar.datastructures.Cookie>` instances to be set under
                the response 'Set-Cookie' header.

        Returns:
            A response object.
        """
        return Response(
            content=content,
            status_code=status_code,
            media_type=media_type,
            headers=headers,
            cookies=cookies,
            type_encoders=self.type_encoders,
        )

    def __post_init__(self) -> None:
        self.retrieve_user_handler = ensure_async_callable(self.retrieve_user_handler)

    @property
    @abstractmethod
    def openapi_components(self) -> Components:
        """Create OpenAPI documentation for the JWT auth schema used.

        Returns:
            An :class:`Components <litestar.openapi.spec.components.Components>` instance.
        """
        raise NotImplementedError

    @property
    @abstractmethod
    def security_requirement(self) -> SecurityRequirement:
        """Return OpenAPI 3.1.

        :data:`SecurityRequirement <.openapi.spec.SecurityRequirement>` for the auth
        backend.

        Returns:
            An OpenAPI 3.1 :data:`SecurityRequirement <.openapi.spec.SecurityRequirement>` dictionary.
        """
        raise NotImplementedError

    @property
    @abstractmethod
    def middleware(self) -> AbstractAuthenticationMiddleware:
        """Create an instance of the config's ``authentication_middleware_class`` attribute with any required kwargs.

        Returns:
            An instance of the config's ``authentication_middleware_class``.
        """
        raise NotImplementedError


class SecurityOpenAPIPlugin(OpenAPIDocumentPlugin):
    """Contribute a security config's scheme and per-operation requirement."""

    __slots__ = ("config", "exclude_pattern", "handler_exclude_pattern")

    def __init__(self, config: AbstractSecurityConfig[Any, Any]) -> None:
        self.config = config
        self.exclude_pattern = build_exclude_path_pattern(exclude=config.exclude, warn=False)
        self.handler_exclude_pattern = build_exclude_path_pattern(exclude=config.exclude_path_pattern, warn=False)

    def get_openapi_components(self) -> Components | None:
        return self.config.openapi_components

    def get_openapi_operation(self, route_handler: HTTPRouteHandler, http_method: str, path: str) -> Operation | None:
        config = self.config
        if route_handler.security:
            return None
        if self.handler_exclude_pattern and any(self.handler_exclude_pattern.search(p) for p in route_handler.paths):
            return None
        if should_bypass_operation(
            http_method=http_method,
            path=path,
            opt=route_handler.opt,
            exclude_http_methods=config.exclude_http_methods,
            exclude_opt_key=config.exclude_opt_key,
            exclude_path_pattern=self.exclude_pattern,
            scopes=config.scopes,
        ):
            return None
        return Operation(security=[config.security_requirement])
