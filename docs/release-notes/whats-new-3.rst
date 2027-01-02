.. py:currentmodule:: litestar


What's changed in 3.0?
======================

This document is an overview of the changes between version **2.11.x** and **3.0**.
For a detailed list of all changes, including changes between versions leading up to the
3.0 release, consult the :doc:`/release-notes/changelog`.

.. note:: The **2.11** release line is unaffected by this change

Imports
-------

+----------------------------------------------------+------------------------------------------------------------------------+
| ``2.x``                                            | ``3.x``                                                                |
+====================================================+========================================================================+
| ``litestar.contrib.attrs``                         | ``litestar.plugins.attrs``                                             |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.htmx``                          | ``litestar_htmx``                                                      |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.jinja``                         | ``litestar.plugins.jinja``                                             |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.jwt``                           | ``litestar.security.jwt``                                              |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.mako``                          | ``litestar.plugins.mako``                                              |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.minijinja``                     | ``litestar.plugins.minijinja``                                         |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.minijnja``                      | ``litestar.plugins.minijinja``                                         |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.opentelemetry``                 | ``litestar.plugins.opentelemetry``                                     |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.piccolo``                       | ``litestar_piccolo``                                                   |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.prometheus``                    | ``litestar.plugins.prometheus``                                        |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.pydantic``                      | ``litestar.plugins.pydantic``                                          |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.repository``                    | ``advanced_alchemy.repository`` / ``.exceptions`` / ``.filters``       |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.contrib.sqlalchemy``                    | ``advanced_alchemy.extensions.litestar``                               |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.pagination.OffsetPagination``           | ``advanced_alchemy.service.OffsetPagination``                          |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.AbstractAsyncRepository``    | ``advanced_alchemy.repository.SQLAlchemyAsyncRepository``              |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.AbstractSyncRepository``     | ``advanced_alchemy.repository.SQLAlchemySyncRepository``               |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.exceptions.ConflictError``   | ``advanced_alchemy.exceptions.IntegrityError``                         |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.exceptions.NotFoundError``   | ``advanced_alchemy.exceptions.NotFoundError``                          |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.exceptions.RepositoryError`` | ``advanced_alchemy.exceptions.RepositoryError``                        |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.filters``                    | ``advanced_alchemy.filters``                                           |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.handlers``                   | ``advanced_alchemy.extensions.litestar.SQLAlchemyPlugin``              |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.testing``                    | ``advanced_alchemy.repository.memory.SQLAlchemyAsyncMockRepository``   |
| (``GenericAsyncMockRepository``)                   |                                                                        |
+----------------------------------------------------+------------------------------------------------------------------------+
| ``litestar.repository.testing``                    | ``advanced_alchemy.repository.memory.SQLAlchemySyncMockRepository``    |
| (``GenericSyncMockRepository``)                    |                                                                        |
+----------------------------------------------------+------------------------------------------------------------------------+


Removal of ``StaticFileConfig``
-------------------------------

The ``StaticFilesConfig`` has been removed, alongside these related parameters and
functions:

- ``Litestar.static_files_config``
- ``Litestar.url_for_static_asset``
- ``Request.url_for_static_asset``

:func:`create_static_files_router` is a drop-in replacement for ``StaticFilesConfig``,
and can simply be added to the ``route_handlers`` like any other regular handler.

Usage of ``url_for_static_assets`` should be replaced with a ``url_for("static", ...)``
call.


Implicit Optional Default Parameters
------------------------------------

In v2, if a handler was typed with an optional parameter it would be implicitly given a default value of ``None``. For
example, if the following handler is called with no query parameter, the value ``None`` would be passed in to the
handler for the ``param`` parameter:

.. code-block:: python

    @get("/")
    def my_handler(param: int | None) -> ...:
        ...

This legacy behavior originates from our history of using Pydantic v1 models to represent handler signatures. In v3, we
no longer make this implicit conversion. If you want to have a default value of ``None`` for an optional parameter, you
must explicitly set it:

.. code-block:: python

    @get("/")
    def my_handler(param: int | None = None) -> ...:
        ...


Path parameters must be marked
------------------------------

Only a parameter marked with :data:`~.params.FromPath` or :class:`~.params.PathParameter`
is read from the path. In v2, a parameter whose name matched a path segment was read from
the path even when it was marked as a query, header or cookie parameter. In v3 it is read
from the location it is marked with:

.. code-block:: python

    @get("/{item_id:int}")
    def my_handler(item_id: FromQuery[int]) -> ...:  # read from the query string
        ...

A parameter named like a path segment that declares no location, such as the deprecated
``item_id: int``, raises :exc:`~.exceptions.ImproperlyConfiguredException` when the
application is created. Declare it as ``item_id: FromPath[int]``.


OpenAPI Controller Replaced by Plugins
--------------------------------------

In version 3.0, the OpenAPI controller pattern, deprecated in v2.8, has been removed in
favor of a more flexible plugin system.

Elimination of ``OpenAPIController`` Subclassing
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Previously, users configured elements such as the root path and styling by subclassing OpenAPIController and setting it
on the ``OpenAPIConfig.openapi_controller`` attribute. As of version 3.0, this pattern has been removed. Instead, users
are required to transition to using UI plugins for configuration.

Migration Steps:

1. Remove any implementations subclassing ``OpenAPIController``.
2. Use the :attr:`OpenAPIConfig.render_plugins` attribute to configure the OpenAPI UI made available to your users.
   If no plugin is supplied, we automatically add the :class:`ScalarRenderPlugin` for the default configuration.
3. Use the :attr:`OpenAPIConfig.openapi_router` attribute for additional configuration.

See the :doc:`/usage/openapi/ui_plugins` documentation for more information on how to configure OpenAPI plugins.

Changes to Endpoint Configuration
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The ``OpenAPIConfig.enabled_endpoints`` attribute is no longer available in version 3.0.0. This attribute previously
enabled a set of endpoints that would serve different OpenAPI UIs. In the new version, only the ``openapi.json``
endpoint is enabled by default, alongside the ``Scalar`` UI plugin as the default.

To adapt to this change, you should explicitly configure any additional endpoints you need by properly setting up the
necessary plugins within the :attr:`OpenAPIConfig.render_plugins` parameter.

Modification to ``root_schema_site`` Handling
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The ``root_schema_site`` attribute, which enabled serving a particular UI at the OpenAPI root path, has been removed in
version 3.0. The new approach automatically assigns the first :class:`OpenAPIRenderPlugin` listed in the
:attr:`OpenAPIConfig.render_plugins` list to serve at the ``/schema`` endpoint, unless a plugin has been defined with
the root path (``/``), in which case that plugin will be used.

For those previously using the ``root_schema_site`` attribute, the migration involves ensuring that the UI intended to
be served at the ``/schema`` endpoint is the first plugin listed in the :attr:`OpenAPIConfig.render_plugins`.


Removal of the ``DTO_CODEGEN`` experimental feature flag
--------------------------------------------------------

The ``ExperimentalFeatures.DTO_CODEGEN`` flag has been removed. The DTO codegen backend
has been enabled by default since ``2.8.0``, so the flag had no effect and only emitted a
warning. Remove it from ``Litestar(experimental_features=...)``.


Removal of the RapiDoc OpenAPI UI plugin
----------------------------------------

The ``RapidocRenderPlugin`` has been removed due to lack of upstream maintenance.

If you were using ``RapidocRenderPlugin``, migrate to one of the other bundled UI plugins
via :attr:`OpenAPIConfig.render_plugins`, e.g. :class:`ScalarRenderPlugin` (the default),
:class:`SwaggerRenderPlugin`, :class:`RedocRenderPlugin` or :class:`StoplightRenderPlugin`.


OpenAPI security schemes of the JWT backends
--------------------------------------------

The security schemes of :class:`~litestar.security.jwt.JWTAuth`,
:class:`~litestar.security.jwt.JWTCookieAuth` and
:class:`~litestar.security.jwt.OAuth2PasswordBearerAuth` did not validate against the
OpenAPI specification in 2.x, because they carried fields their type does not allow. These
fields are gone: ``name`` from the ``http`` schemes, ``in`` from the scheme of
``JWTCookieAuth``, and ``name``, ``in``, ``scheme`` and ``bearerFormat`` from the ``oauth2``
scheme, whose password flow now always has ``scopes``.

``JWTCookieAuth`` and ``OAuth2PasswordBearerAuth`` accept the token in a header or in a
cookie, and document the cookie with a second ``apiKey`` scheme, named after
``openapi_security_scheme_name`` followed by ``Cookie``. The document lists a security
requirement for each, so either is accepted. For ``JWTCookieAuth`` with its defaults:

.. code-block:: json
    :caption: 2.x

    {
      "components": {
        "securitySchemes": {
          "BearerToken": {
            "type": "http",
            "description": "JWT cookie-based authentication and authorization.",
            "name": "token",
            "in": "cookie",
            "scheme": "Bearer",
            "bearerFormat": "JWT"
          }
        }
      },
      "security": [{"BearerToken": []}]
    }

.. code-block:: json
    :caption: 3.0

    {
      "components": {
        "securitySchemes": {
          "BearerToken": {
            "type": "http",
            "description": "JWT cookie-based authentication and authorization.",
            "scheme": "Bearer",
            "bearerFormat": "JWT"
          },
          "BearerTokenCookie": {
            "type": "apiKey",
            "description": "JWT cookie-based authentication and authorization.",
            "name": "token",
            "in": "cookie"
          }
        }
      },
      "security": [{"BearerToken": []}, {"BearerTokenCookie": []}]
    }

What to check when migrating:

- Clients generated from the document may need to be regenerated.
- A ``security`` set on a route handler, controller or router replaces the requirements of
  the application. Where it repeats the requirement of the backend, e.g.
  ``security=[{"BearerToken": []}]``, the cookie is no longer documented for those routes.
  Use ``security=jwt_cookie_auth.security_requirements`` to list both.
- A component named like the cookie scheme, e.g. ``BearerTokenCookie``, now clashes with it.
- A subclass of :class:`~litestar.security.AbstractSecurityConfig` that accepts several
  credentials can return a requirement for each from the new ``security_requirements``
  property. It defaults to the single ``security_requirement``.
- With an ``auth_header`` other than ``Authorization``, ``JWTAuth`` and ``JWTCookieAuth``
  document that header with an ``apiKey`` scheme instead of the ``http`` Bearer scheme, which
  implies the ``Authorization`` header. The value of the header is unchanged: it is still
  ``Bearer <token>``, as the description of the scheme says.
- ``OAuth2PasswordBearerAuth`` documents an ``oauth2`` scheme whatever its ``auth_header``.
  OpenAPI cannot name another header for it, so with a custom ``auth_header`` the document
  does not tell clients which header to use.


OpenAPI model schemas generated with pydantic and msgspec
---------------------------------------------------------

pydantic models are documented by pydantic, and dataclasses, msgspec Structs,
``TypedDict``\ s and attrs classes by msgspec, which changes the shape of components
and splits a model into ``<Name>-Input`` and ``<Name>-Output`` components when its request
and response schemas differ. See :ref:`usage/openapi/schema_generation:Model schemas` and
:doc:`/usage/plugins/pydantic`.

``PydanticSchemaPlugin.for_pydantic_model`` has been removed, and ``to_openapi_schema`` of a
subclass of :class:`~litestar.plugins.pydantic.PydanticSchemaPlugin` is no longer called. To
customize a pydantic model's schema, use pydantic's own options, or register an
:class:`~litestar.plugins.OpenAPISchemaPlugin` for the model. pydantic names the components
of its models: ``__schema_name__`` of a pydantic model is not read. The ``pydantic`` extra
now requires pydantic 2.11 or later.

A pydantic model with a type that pydantic has no JSON schema for cannot be documented. A
field for an uploaded file is typed as
:class:`~litestar.plugins.pydantic.PydanticUploadFile` instead of
:class:`~litestar.datastructures.UploadFile`.

:class:`~litestar.plugins.pydantic.PydanticInitPlugin`,
:class:`~litestar.plugins.pydantic.PydanticSchemaPlugin` and
:class:`~litestar.plugins.pydantic.PydanticDIPlugin` are deprecated. Use
:class:`~litestar.plugins.pydantic.PydanticPlugin`, which each of them now is: its options
apply to validation, serialization and the schemas. The pydantic plugins of an application
must have the same options.

A :class:`~litestar.params.KwargDefinition` on a field of a model that pydantic or msgspec
documents is not read. Use ``pydantic.Field`` or ``msgspec.Meta``, which the library also
enforces.

IP networks and interfaces are documented with the ``ipv4-cidr`` and ``ipv6-cidr`` formats
instead of ``ipv4`` and ``ipv6``, and with pydantic's own formats in a pydantic model.
Component schemas of DTOs that forbid unknown fields set ``additionalProperties`` to
``false``.


Deprecated ``app`` parameter for ``Response.to_asgi_response`` has been removed
-------------------------------------------------------------------------------

The parameter ``app`` for :meth:`~response.Response.to_asgi_response` has been removed.
If you need access to the app instance inside a custom ``to_asgi_response`` method,
replace the usages of ``app`` with ``request.app``.


Deprecated scope state utilities removed
----------------------------------------

Litestar has previously made available utilities for storing and retrieving data in the ASGI scope state. These
utilities have been removed in version 3.0.0. If you need to store data in the ASGI scope state, you should use do so
using a namespace that is unique to your application and unlikely to conflict with other applications.

The following utilities have been removed:

- ``get_litestar_scope_state``
- ``set_litestar_scope_state``
- ``delete_litestar_scope_state``


Deprecated utility function ``is_sync_or_async_generator`` removed
------------------------------------------------------------------

The utility function ``is_sync_or_async_generator`` has been removed as it is no longer used internally.

If you were relying on this utility, you can define it yourself as follows:

.. code-block:: python

    from inspect import isasyncgenfunction, isgeneratorfunction

    def is_sync_or_async_generator(obj: Any) -> bool:
        return isgeneratorfunction(obj) or isasyncgenfunction(obj)


Deprecated ``DTOField`` declaration via Pydantic's ``Field.extra`` removed
--------------------------------------------------------------------------

Declaring a :class:`~.dto.field.DTOField` through Pydantic's ``Field.extra``, that is
``Field(**dto_field("read-only"))``, is no longer supported. The mark was already being
ignored in 2.x and only produced a deprecation warning.

Remove the declaration: it leaves an internal key in the field's ``json_schema_extra``,
which can make OpenAPI schema generation fail.

Before:

.. code-block:: python

    import pydantic

    from litestar.dto import dto_field


    class User(pydantic.BaseModel):
        id: int = pydantic.Field(**dto_field("read-only"))

After:

.. code-block:: python

    from typing import Annotated

    import pydantic

    from litestar.dto import DTOField


    class User(pydantic.BaseModel):
        id: Annotated[int, DTOField(mark="read-only")]


Removal of the ``litestar.pagination`` module
---------------------------------------------

The ``litestar.pagination`` module has been removed, together with the internal OpenAPI
schema plugin that gave its containers a schema of their own:

- ``ClassicPagination``
- ``OffsetPagination``
- ``CursorPagination``
- ``AbstractSyncClassicPaginator``
- ``AbstractAsyncClassicPaginator``
- ``AbstractSyncOffsetPaginator``
- ``AbstractAsyncOffsetPaginator``
- ``AbstractSyncCursorPaginator``
- ``AbstractAsyncCursorPaginator``

``OffsetPagination`` has a direct replacement: Litestar re-exported Advanced Alchemy's
container whenever the package was installed, so for an application that already depended
on it the class is the same one and only the import changes, to
``from advanced_alchemy.service import OffsetPagination``. It is exported from
``advanced_alchemy.service``, not from ``advanced_alchemy.extensions.litestar``. An
application that did not depend on Advanced Alchemy has to add it, directly or through the
``litestar[sqlalchemy]`` extra, or declare the same four-field container itself --
``items``, ``limit``, ``offset`` and ``total`` -- which serialises identically. Note that
Advanced Alchemy declares ``items`` as a ``Sequence[T]``, where the removed fallback
declared it as a ``list[T]``.

The other two containers and the six paginator base classes have no replacement in
Litestar or in Advanced Alchemy. Declare the container you need as a generic dataclass of
your own, and implement the paginating logic in the handler, or in a dependency whose
parameter is marked with :data:`~litestar.di.NamedDependency`. OpenAPI schema generation
resolves a generic dataclass wrapping a collection the same way, and DTOs still apply to
the models it holds.

.. code-block:: python

    from dataclasses import dataclass
    from typing import Generic, TypeVar

    T = TypeVar("T")


    @dataclass
    class ClassicPagination(Generic[T]):
        items: list[T]
        page_size: int
        current_page: int
        total_pages: int

``CursorPagination`` was generic over the cursor type first and the item type second, so a
handler annotated it as ``CursorPagination[str, Person]``:

.. code-block:: python

    C = TypeVar("C", int, str, UUID)


    @dataclass
    class CursorPagination(Generic[C, T]):
        items: list[T]
        results_per_page: int
        cursor: Optional[C]

The OpenAPI document changes for every paginated handler, including those of applications
that never imported ``litestar.pagination``, since the removed plugin matched Advanced
Alchemy's ``OffsetPagination`` as well. The response schema is now a reusable component
referenced with ``$ref``, named after the container and its type argument, instead of a
schema inlined per handler, with a ``required`` entry for each field and without the
per-field descriptions the plugin wrote. Behaviour and the response body are unchanged,
but regenerate any client generated from the document.


Removal of semantic HTTP route handler classes
-----------------------------------------------

The semantic ``HTTPRouteHandler`` classes have been removed in favour of functional
decorators. ``route``, ``get``, ``post``, ``patch``, ``put``, ``head`` and ``delete``
are now all decorator functions returning :class:`~.handlers.HTTPRouteHandler`
instances.

As a result, customizing the decorators directly is not possible anymore. Instead, to
use a route handler decorator with a custom route handler class, the ``handler_class``
parameter to the decorator function can be used:

Before:

.. code-block:: python

    class my_get_handler(get):
        ... # custom handler

    @my_get_handler()
    async def handler() -> Any:
        ...

After:

.. code-block:: python

    class MyHTTPRouteHandler(HTTPRouteHandler):
        ... # custom handler


    @get(handler_class=MyHTTPRouteHandler)
    async def handler() -> Any:
        ...


Deprecated ``app`` parameter for ``Response.to_asgi_response`` has been removed
-------------------------------------------------------------------------------

The parameter ``app`` for :meth:`~response.Response.to_asgi_response` has been removed.
If you need access to the app instance inside a custom ``to_asgi_response`` method,
replace the usages of ``app`` with ``request.app``.


Removal of deprecated ``litestar.middleware.exceptions`` module and ``ExceptionHandlerMiddleware``
--------------------------------------------------------------------------------------------------

The deprecated ``litestar.middleware.exceptions`` module and the
``ExceptionHandlerMiddleware`` have been removed. Since ``ExceptionHandlerMiddleware``
has been applied automatically behind the scenes if necessary, no action is required.


Update MessagePack media type to ``application/vnd.msgpack``
------------------------------------------------------------

Change the default media type of ``MessagePack`` from ``application/x-msgpack`` to the
newly introduced official ``application/vnd.msgpack``.

https://www.iana.org/assignments/media-types/application/vnd.msgpack


Deprecated ``resolve_`` methods on route handlers
-------------------------------------------------

All ``resolve_`` methods on the route handlers
(e.g. ``HTTPRouteHandler.resolve_response_headers``) have been
deprecated and will be removed in ``4.0``. The attributes can now safely be accessed
directly (e.g. `HTTPRouteHandlers.response_headers`).


Moved routing related methods from ``Router`` to ``Litestar``
-------------------------------------------------------------

:class:`~litestar.router.Router` now only holds route handlers and configuration, while
the actual routing is done in :class:`~litestar.app.Litestar`. With this, several
methods and properties have been moved from ``Router`` to ``Litestar``:

- ``route_handler_method_map``
- ``get_route_handler_map``
- ``routes``


Removal of  ``CLIPluginProtocol``
---------------------------------

The :class:`~typing.Protocol` ``CLIPluginProtocol`` has been removed in favour
of the abstract ``CLIPluginProtocol``. The functionality and interface remain the same,
the only difference being that plugins that wish to provide this functionality are now
required to inherit from :class:`~.plugins.CLIPlugin`.


Removal of ``OpenAPISchemaPluginProtocol``
------------------------------------------

The :class:`~typing.Protocol` ``OpenAPISchemaPluginProtocol`` has been removed in favour
of the abstract :class:`~litestar.plugins.OpenAPISchemaPlugin`. The functionality and
interface remain the same, the only difference being that plugins that wish to provide
this functionality are now required to inherit from
:class:`~.plugins.OpenAPISchemaPlugin`.


Dropped support for starlette middleware protocol
-------------------------------------------------

The `starlette middleware protocol <https://starlette.dev/middleware/>`_ is no longer
supported.

Only the "factory" pattern will now be supported, i.e. a callable that receives an ASGI
callable as its only argument and returns another ASGI callable:

.. code-block:: python

    def middleware(app: ASGIApp) -> ASGIApp:
        ...


.. seealso::
    :doc:`/usage/middleware/index`


Built-in middleware migrated to ``ASGIMiddleware``
--------------------------------------------------

Litestar's built-in middleware have been moved from the legacy ``AbstractMiddleware`` and
``MiddlewareProtocol`` bases onto :class:`~litestar.middleware.ASGIMiddleware`.
``CORSMiddleware``, ``ResponseCacheMiddleware``, ``CSRFMiddleware``,
``CompressionMiddleware``, ``AllowedHostsMiddleware``, ``RateLimitMiddleware``,
``PrometheusMiddleware``, ``SessionMiddleware``,
``OpenTelemetryInstrumentationMiddleware`` and
:class:`~litestar.middleware.authentication.AbstractAuthenticationMiddleware` with its
JWT and session subclasses have made this move.
``ResponseCacheMiddleware`` and ``CSRFMiddleware`` have also been moved into
``litestar.middleware._internal``, removing them from the public API; for CSRF this
includes the ``litestar.middleware.csrf`` module and its ``generate_csrf_token`` /
``generate_csrf_hash`` helpers.

These classes are constructed by Litestar itself from their configuration objects (for
CSRF, via a ``from_config`` classmethod on the middleware), so applications that only
configure them - for CORS, via
:class:`~litestar.config.cors.CORSConfig`, for response caching, via
:class:`~litestar.config.response_cache.ResponseCacheConfig` and the handler-level
``cache`` argument, for CSRF, via :class:`~litestar.config.csrf.CSRFConfig`, for
compression, via :class:`~litestar.config.compression.CompressionConfig`, and for
allowed hosts, via :class:`~litestar.config.allowed_hosts.AllowedHostsConfig` - are
unaffected. Their ``exclude`` patterns are still matched against the request path;
``CSRFConfig``, ``CompressionConfig`` and ``AllowedHostsConfig`` additionally accept
``exclude_path_pattern``, which is matched against the handler's path (e.g.
``/user/{user_id:int}``) at startup,
as described in :attr:`~litestar.middleware.ASGIMiddleware.exclude_path_pattern`.

``CompressionMiddleware`` keeps its ``CompressionConfig``-based constructor (minus the
``app`` argument), since the config remains part of the public ``CompressionFacade``
protocol, which is unchanged. Subclasses set via
:attr:`~litestar.config.compression.CompressionConfig.middleware_class` must rename
``__call__`` to ``handle``, which receives the next ASGI app as an additional
``next_app`` argument in place of ``self.app``.

``SessionMiddleware`` keeps its backend-based constructor (minus the ``app`` argument),
since the session backends remain a public extension point that receives the
configuration unchanged. The ``middleware`` property of the session configurations now
returns a ``SessionMiddleware`` instance instead of a ``DefineMiddleware``, so
``middleware=[session_config.middleware]`` keeps working, while code reaching into
``session_config.middleware.kwargs["backend"]`` must use
``session_config.middleware.backend`` instead. The ``exclude`` patterns of the session
configurations are still matched against the request path; the new
``exclude_path_pattern`` option matches against the handler's path (e.g.
``/user/{user_id:int}``) at startup.

Custom authentication middleware built on ``AbstractAuthenticationMiddleware`` keeps
implementing ``authenticate_request``, but is now registered as an instance instead of
through ``DefineMiddleware``, and the ``app`` argument is gone from the constructor:

.. code-block:: python

    # before
    middleware = DefineMiddleware(MyAuthenticationMiddleware, exclude="schema")

    # after
    middleware = MyAuthenticationMiddleware(exclude="schema")

The ``middleware`` property of :class:`~litestar.security.jwt.JWTAuth`,
:class:`~litestar.security.jwt.JWTCookieAuth`,
:class:`~litestar.security.jwt.OAuth2PasswordBearerAuth` and
:class:`~litestar.security.session_auth.SessionAuth` returns a middleware instance.
``SessionAuth.on_app_init`` now installs the session middleware and the authentication
middleware as two application-level middleware; ``SessionAuth.middleware`` returns the
authentication middleware only. The ``exclude`` patterns of these configurations are
still matched against the request path; the new ``exclude_path_pattern`` option matches
against the handler's path (e.g. ``/user/{user_id:int}``) at startup.

Code that composed one of the others directly into an ASGI stack must drop the ``app``
argument, pass the settings as keyword arguments rather than a configuration object, and
apply the instance to the next ASGI app:

.. code-block:: python

    # before
    middleware = CORSMiddleware(app=next_app, config=cors_config)

    # after
    middleware = CORSMiddleware(
        allow_origins=cors_config.allow_origins,
        allow_methods=cors_config.allow_methods,
        allow_headers=cors_config.allow_headers,
        allow_credentials=cors_config.allow_credentials,
        allow_origin_regex=cors_config.allow_origin_regex,
        expose_headers=cors_config.expose_headers,
        max_age=cors_config.max_age,
    )
    asgi_app = middleware(next_app)

The settings are copied on construction, so mutating ``CORSConfig`` after the application
has been created no longer affects the middleware.

Because ``ASGIMiddleware.__call__`` returns a closure rather than the middleware
instance, a middleware stack can no longer be introspected by walking the ``.app``
attribute of each layer.

Subclasses must also rename ``__call__`` to ``handle``, which receives the next ASGI app
as an additional ``next_app`` argument in place of ``self.app``.

For rate limiting and Prometheus metrics,
:class:`~litestar.middleware.rate_limit.RateLimitMiddleware` and
:class:`~litestar.plugins.prometheus.PrometheusMiddleware` are now directly
constructible, making the :class:`~litestar.middleware.rate_limit.RateLimitConfig` and
:class:`~litestar.plugins.prometheus.PrometheusConfig` objects obsolete: their
``middleware`` properties are deprecated and will be removed in ``4.0``. Pass a
configured middleware instance to the middleware list instead, e.g.
``middleware=[RateLimitMiddleware(rate_limit=("minute", 10))]``. The ``exclude``
patterns are still matched against the request path; the new ``exclude_path_pattern``
argument matches against the handler's path (e.g. ``/user/{user_id:int}``) at startup.

:class:`~litestar.plugins.opentelemetry.OpenTelemetryInstrumentationMiddleware` keeps its
:class:`~litestar.plugins.opentelemetry.OpenTelemetryConfig`-based constructor (minus the
``app`` argument), like ``CompressionMiddleware``. Applications that use
:class:`~litestar.plugins.opentelemetry.OpenTelemetryPlugin` or
``middleware=[config.middleware]`` are unaffected. Subclasses set via
:attr:`~litestar.plugins.opentelemetry.OpenTelemetryConfig.middleware_class` must rename
``__call__`` to ``handle``.

.. seealso::
    :ref:`asgi-middleware-migration`


.. _asgi-middleware-migration:

Removal of ``AbstractMiddleware`` and ``MiddlewareProtocol``
------------------------------------------------------------

The legacy middleware API has been removed in favour of
:class:`~litestar.middleware.ASGIMiddleware`:

- ``AbstractMiddleware``, deprecated since 2.15. Subclasses should extend
  ``ASGIMiddleware`` instead, implementing ``handle`` rather than ``__call__``. Note that
  ``exclude``, which was matched against the request path, has no direct equivalent:
  ``exclude_path_pattern`` is matched against the handler's path on application startup,
  and ``should_bypass_for_scope`` can be used to match the request path.
- ``MiddlewareProtocol``. Middleware classes that take the next ASGI app in their
  constructor and implement ``__call__`` keep working without it, but extending
  ``ASGIMiddleware`` is recommended.

**From MiddlewareProtocol**

.. tab-set::

    .. tab-item:: MiddlewareProtocol

        .. code-block:: python

            from litestar.middleware import MiddlewareProtocol
            from litestar.types import ASGIApp, Receive, Scope, Send


            class MyMiddleware(MiddlewareProtocol):
                def __init__(self, app: ASGIApp) -> None:
                    self.app = app

                async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
                    # do stuff
                    await self.app(scope, receive, send)

    .. tab-item:: ASGIMiddleware

        .. literalinclude:: /examples/middleware/middleware_protocol_migration_new.py
            :language: python


**From AbstractMiddleware**

.. tab-set::

    .. tab-item:: AbstractMiddleware

        .. code-block:: python

            import anyio

            from litestar import Litestar
            from litestar.middleware import AbstractMiddleware, DefineMiddleware
            from litestar.types import ASGIApp, Receive, Scope, Scopes, Send


            class TimeoutMiddleware(AbstractMiddleware):
                def __init__(
                    self,
                    app: ASGIApp,
                    timeout: float,
                    exclude: str | list[str] | None = None,
                    exclude_opt_key: str | None = None,
                    scopes: Scopes | None = None,
                ):
                    self.timeout = timeout
                    super().__init__(app=app, exclude=exclude, exclude_opt_key=exclude_opt_key, scopes=scopes)

                async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
                    with anyio.move_on_after(self.timeout):
                        await self.app(scope, receive, send)


            app = Litestar(middleware=[DefineMiddleware(TimeoutMiddleware, timeout=5)])

    .. tab-item:: ASGIMiddleware

        .. literalinclude:: /examples/middleware/abstract_middleware_migration_new.py
            :language: python

Middleware that isn't a class can keep using a factory function, binding its arguments
as described in :ref:`passing-arguments-to-middleware`.


Removal of ``SerializationPluginProtocol``
------------------------------------------

The :class:`~typing.Protocol` ``SerializationPluginProtocol`` has been removed in favour
of the abstract :class:`~litestar.plugins.SerializationPlugin`. The functionality and
interface remain the same, the only difference being that plugins that wish to provide
this functionality are now required to inherit from
:class:`~.plugins.SerializationPlugin`.


Removal of ``body`` in streaming responses
-------------------------------------------

The unsupported ``body`` parameter of :class:`~.ASGIStreamingResponse`
and :class:`.ASGIFileResponse` has been removed.

This does not change any behaviour, as this parameter was previously ignored.


``polyfactory`` package removed from default dependencies
----------------------------------------------------------

The `polyfactory <https://polyfactory.litestar.dev/>`_ library has been moved from the
default dependencies to the ``litestar[polyfactory]`` package extra. It
is also included in ``litestar[full]``.


``pyyaml`` package removed from default dependencies
----------------------------------------------------

The `PyYAML <https://pyyaml.org/wiki/PyYAMLDocumentation>`_ library, used to render the
OpenAPI schema as YAML has been moved from the default dependencies to the
``litestar[yaml]`` package extra.


``litestar-htmx`` package removed from default dependencies
-----------------------------------------------------------

The `litestar-htmx <https://github.com/litestar-org/litestar-htmx/>`_ package powering
the :doc:`HTMX plugin </usage/htmx>` has been moved to the ``litestar[htmx]`` extra.


``click``, ``rich`` and ``rich-click`` packages removed from default dependencies
---------------------------------------------------------------------------------

The `click <https://click.palletsprojects.com/>`_, `rich <https://rich.readthedocs.io>`_
and `rich-click <https://github.com/ewels/rich-click>`_ libraries powering the
:doc:`CLI </usage/cli>` have been moved from the default dependencies to the
``litestar[cli]`` package extra. They are also included in ``litestar[uvicorn]``,
``litestar[granian]``, ``litestar[standard]``, and ``litestar[full]``.

Installing ``litestar`` on its own therefore no longer provides the ``litestar`` command.
Invoking it without the extra raises a
:class:`MissingDependencyException <litestar.exceptions.MissingDependencyException>`
naming the extra to install:

.. code-block:: shell
    :caption: Install the CLI

    pip install 'litestar[cli]'


``uvicorn`` split out of ``cli``
--------------------------------

``uvicorn[standard]`` is no longer bundled in ``litestar[cli]``. ``python-dotenv`` is
now included directly in ``litestar[cli]`` so ``.env`` loading and ``--env-file`` keep
working without Uvicorn. Install ``litestar[uvicorn]`` for the CLI with Uvicorn, or
``litestar[standard]`` for the CLI, Uvicorn, and ``jinja2``.


``granian`` optional dependency extra added
-------------------------------------------

A ``litestar[granian]`` extra has been added, installing ``litestar[cli]`` and
``litestar-granian``. Register ``GranianPlugin()`` in
``Litestar(plugins=[...])`` so ``litestar run`` uses Granian.


``httpx`` package removed from default dependencies
----------------------------------------------------

The `httpx <https://www.python-httpx.org/>`_ library, on which the
:doc:`test clients </usage/testing>` are based, has been moved from the default
dependencies to the ``litestar[testing]`` package extra. It is also included in
``litestar[full]``. The extra requires ``httpx>=0.29``.

Importing anything from :mod:`litestar.testing` without the extra installed raises a
:class:`MissingDependencyException <litestar.exceptions.MissingDependencyException>`
naming the extra to install:

.. code-block:: shell
    :caption: Install the testing extra

    pip install 'litestar[testing]'


``rich-click>=1.9`` is now required by the CLI
-----------------------------------------------

The ``litestar[cli]`` extra now requires ``rich-click>=1.9``, which is needed for the
themed :doc:`CLI </usage/cli>` output. Previously ``rich-click`` was capped at ``<1.9``,
which silently disabled the theme, as the underlying option only exists from 1.9 onwards.

This only affects applications that additionally pin ``rich-click<1.9`` themselves.


Improved file system handling / fsspec integration
---------------------------------------------------

A more coherent :doc:`file system </usage/file_systems>` integration was added, with
improved support for `fsspec <https://filesystem-spec.readthedocs.io/en/latest/>`_.
This new implementation is more stable, performant and consistent, and includes new
features such as random access to all supported file systems as well as streaming
(optionally with offsets, even if the underlying file system does not support it
natively).

.. seealso::
    :doc:`/usage/file_systems`


Removal of ``resolve_symlinks`` parameter to ``create_static_files_router``
---------------------------------------------------------------------------

``resolve_symlinks`` parameter of
:func:`~litestar.static_files.create_static_files_router` has been removed in favour of
the new
:paramref:`~litestar.static_files.create_static_files_router.allow_symlinks_outside_directory`
parameter.

.. attention::
    This has been intentionally made a breaking change because the new parameter has
    slightly different behaviour and defaults to ``False`` instead of ``True``.


Middleware configuration constraints
-------------------------------------

:class:`~litestar.middleware.ASGIMiddleware`\ s can now express constraints for how
they are applied in the middleware stack, which are then validated on application
startup.

.. seealso::

    :ref:`usage/middleware/creating-middleware:Configuration constraints`


``copy_scope`` defaults to ``True`` for ASGI handlers
-----------------------------------------------------

Every :func:`~.handlers.asgi` handler, mounted or not, now receives a copy of the ASGI
``scope``, so the wrapped application can no longer add, replace or remove top-level scope
keys seen by the outer application. In 2.x the default was ``None``, which passed the
original scope through, warned at registration and warned again when the wrapped
application mutated the scope. Both warnings are gone.

The copy is shallow, so nested values such as ``scope["state"]`` are still shared with the
outer scope.

Set ``copy_scope=False`` where the wrapped application is meant to communicate with the
outer application through the scope:

.. code-block:: python

    @asgi("/some/sub-path", is_mount=True, copy_scope=False)
    async def my_asgi_app(scope: Scope, receive: Receive, send: Send) -> None: ...

You need the opt-out if the wrapped application writes a top-level scope key the outer
application reads, such as ``scope["user"]``, or calls
:meth:`~.connection.ASGIConnection.set_session` or
:meth:`~.connection.ASGIConnection.clear_session`, both of which rebind
``scope["session"]``. A mounted Starlette or FastAPI application also sets
``scope["endpoint"]`` and ``scope["route"]``, which outer Sentry or OpenTelemetry layers
read after the response to name the transaction. All of these now fail silently.

``copy_scope`` is set per handler; there is no router- or application-level equivalent, so
an application with several mounts opts out on each handler. A ``handler_class`` subclass
that pinned ``copy_scope`` by passing it to ``super().__init__()`` must now accept it as a
parameter and forward it, because :func:`~.handlers.asgi` always passes it.

.. seealso::

    :ref:`usage/routing/handlers:ASGI route handler considerations`


Channels subscriber backlog is limited by default
--------------------------------------------------

``subscriber_max_backlog`` of :class:`~litestar.channels.plugin.ChannelsPlugin` defaults
to ``1000`` events. In 2.x the backlog of a subscriber was unlimited, so a recipient that
did not consume its events, such as a WebSocket client that stopped reading, made it grow
without bound.

With the default ``backoff`` strategy, new events are dropped for a subscriber while its
backlog is full. A subscriber that processes its events without waiting still receives a
burst of more events than the limit; one that has to wait while processing an event
receives about as many events of such a burst as its backlog holds. Of a history of more
entries than the limit, the newest are kept.

To get the previous behaviour, remove the limit:

.. code-block:: python

    channels = ChannelsPlugin(backend=..., channels=[...], subscriber_max_backlog=None)

.. seealso::

    :doc:`/usage/channels`


Emitting an event without listeners is ignored
----------------------------------------------

:meth:`Litestar.emit <litestar.app.Litestar.emit>` and
:meth:`SimpleEventEmitter.emit <litestar.events.SimpleEventEmitter.emit>` no longer raise
an :exc:`~litestar.exceptions.ImproperlyConfiguredException` if no listener is registered
for the event ID; the event is dropped. In 2.x, code emitting an optional event, such as
a plugin, had to know whether the application listened to it.

A misspelled event ID is no longer reported, and a ``try``/``except
ImproperlyConfiguredException`` around ``emit()`` is now dead code. Define event IDs once,
for example as constants, to catch typos before runtime.

.. seealso::

    :doc:`/usage/events`
