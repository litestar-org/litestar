.. _plugins:

=======
Plugins
=======

Litestar supports a plugin system that allows you to extend the functionality of the framework.


A plugin is a class that inherits from one or more of the base classes below. Instances of it are passed to the
``plugins`` argument of the :class:`app <litestar.app.Litestar>`.


InitPlugin
----------

``InitPlugin`` defines an interface that allows for customization of the application's initialization process.
Init plugins can define dependencies, add route handlers, configure middleware, and much more!

Implementations of these plugins must define a single method:
:meth:`on_app_init(self, app_config: AppConfig) -> AppConfig: <litestar.plugins.InitPlugin.on_app_init>`

The method accepts and must return an :class:`AppConfig <litestar.config.app.AppConfig>` instance, which can be modified
and is later used to instantiate the application.

This method is invoked after any ``on_app_init`` hooks have been called, and each plugin is invoked in the order that
they are provided in the ``plugins`` argument of the :class:`app <litestar.app.Litestar>`. Because of this, plugin
authors should make it clear in their documentation if their plugin should be invoked before or after other plugins.

Example
+++++++

The following example shows a simple plugin that adds a route handler, and a dependency to the application.

.. literalinclude:: /examples/plugins/init_plugin_protocol.py
   :language: python
   :caption: ``InitPlugin`` implementation example

The ``MyPlugin`` class is an implementation of the :class:`InitPlugin <litestar.plugins.InitPlugin>`. It
defines a single method, ``on_app_init()``, which takes an :class:`AppConfig <litestar.config.app.AppConfig>` instance
as an argument and returns same.

In the ``on_app_init()`` method, the dependency mapping is updated to include a new dependency named ``"name"``, which
is provided by the ``get_name()`` function, and ``route_handlers`` is updated to include the ``route_handler()``
function. The modified :class:`AppConfig <litestar.config.app.AppConfig>` instance is then returned.

SerializationPlugin
---------------------------

The :class:`~litestar.plugins.SerializationPlugin` defines a contract for plugins that
provide serialization functionality for data types that are otherwise unsupported by the
framework.

Implementations of these plugins must define the following methods.

1. :meth:`supports_type(self, field_definition: FieldDefinition) -> bool: <litestar.plugins.SerializationPlugin>`

The method takes a :class:`FieldDefinition <litestar.typing.FieldDefinition>` instance as an argument and returns a :class:`bool`
indicating whether the plugin supports serialization for that type.

2. :meth:`create_dto_for_type(self, field_definition: FieldDefinition) -> type[AbstractDTO]: <litestar.plugins.SerializationPlugin.create_dto_for_type>`

This method accepts a :class:`FieldDefinition <litestar.typing.FieldDefinition>` instance as an argument and must return a
:class:`AbstractDTO <litestar.dto.base_dto.AbstractDTO>` implementation that can be used to serialize and deserialize
the type.

During application startup, if a data or return annotation is encountered that is not a supported type, is supported by
the plugin, and doesn't otherwise have a ``dto`` or ``return_dto`` defined, the plugin is used to create a DTO type for
that annotation.

Example
+++++++

The following example shows a minimal ``SerializationPlugin`` implementation that mirrors the pattern used by
``advanced-alchemy``'s :class:`~advanced_alchemy.extensions.litestar.SQLAlchemySerializationPlugin`:

.. literalinclude:: /examples/plugins/serialization_plugin_protocol.py
   :language: python
   :caption: ``SerializationPlugin`` implementation example

``CompanySerializationPlugin.supports_type()`` returns a :class:`bool` indicating whether the plugin should be used for
a given type. The example unwraps collection annotations (``list[Company]``, ``tuple[Company, ...]``, etc.) so that a
handler returning either ``Company`` or a collection of ``Company`` instances is recognised as the same underlying model.

``CompanySerializationPlugin.create_dto_for_type()`` receives the same :class:`FieldDefinition <litestar.typing.FieldDefinition>`
and must return an :class:`AbstractDTO <litestar.dto.base_dto.AbstractDTO>` subclass. It first unwraps any collection
wrapper to recover the concrete model type, checks the ``_type_dto_map`` cache, and if no DTO has been built yet,
parametrises :class:`DataclassDTO <litestar.dto.dataclass_dto.DataclassDTO>` with the annotation, caches it, and returns it. Caching keeps a single
DTO class per model so handlers that reference the same model type reuse the same serializer.

For a production-grade implementation using SQLAlchemy models instead of dataclasses, refer to the
``advanced-alchemy`` library documentation.


DIPlugin
--------

:class:`~litestar.plugins.DIPlugin` can be used to extend Litestar's dependency
injection by providing information about injectable types.

Its main purpose it to facilitate the injection of callables with unknown signatures,
for example Pydantic's ``BaseModel`` classes; These are not supported natively since,
while they are callables, their type information is not contained within their callable
signature (their :func:`__init__` method).


.. literalinclude:: /examples/plugins/di_plugin.py
   :language: python
   :caption: Dynamically generating signature information for a custom type

ReceiveRoutePlugin
------------------

:class:`~litestar.plugins.ReceiveRoutePlugin` allows you to receive routes as they are registered on the application.
This can be useful for plugins that need to perform actions based on the routes being added, such as generating
documentation, validating route configurations, or tracking route statistics.

Implementations of this plugin must define a single method:
:meth:`receive_route(self, route: BaseRoute) -> None: <litestar.plugins.ReceiveRoutePlugin.receive_route>`

The method receives a :class:`BaseRoute <litestar.routes.BaseRoute>` instance as routes are registered on the application.
This happens during the application initialization process, after routes are created but before the application starts.

Example
+++++++

The following example shows a simple plugin that logs information about each route as it's registered:

.. code-block:: python

    from litestar.plugins import ReceiveRoutePlugin
    from litestar.routes import BaseRoute

    class RouteLoggerPlugin(ReceiveRoutePlugin):
        def receive_route(self, route: BaseRoute) -> None:
            print(f"Route registered: {route.path}")


CLIPlugin
---------

:class:`~litestar.plugins.CLIPlugin` allows you to add commands to the Litestar CLI, and to run code before and after the
server runs. See :ref:`usage/cli:Extending the CLI`.


OpenAPISchemaPlugin
-------------------

:class:`~litestar.plugins.OpenAPISchemaPlugin` allows you to define the OpenAPI schema of types that are otherwise
unsupported by the framework.

Implementations of this plugin must define the following methods:

1. :meth:`is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool: <litestar.plugins.OpenAPISchemaPlugin.is_plugin_supported_field>`

2. :meth:`to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference: <litestar.plugins.OpenAPISchemaPlugin.to_openapi_schema>`


OpenAPIDocumentPlugin
---------------------

:class:`~litestar.plugins.OpenAPIDocumentPlugin` is a small extension point for contributing fragments
to the generated OpenAPI document after routes have been resolved. It is distinct from
:class:`~litestar.plugins.OpenAPISchemaPlugin`, which is used to extend OpenAPI schema generation
for non-library Python types; this plugin contributes finished document pieces.

Implementations may override either or both default methods:

- :meth:`get_openapi_components(self) -> Components | None <litestar.plugins.OpenAPIDocumentPlugin.get_openapi_components>`
  returns components that are merged into ``components`` on the document. Key collisions raise
  :class:`~litestar.exceptions.ImproperlyConfiguredException`.
- :meth:`get_openapi_operation(self, route_handler, http_method, path) -> Operation | None <litestar.plugins.OpenAPIDocumentPlugin.get_openapi_operation>`
  returns a partial :class:`~litestar.openapi.spec.Operation` merged into that operation. Returning ``None``
  contributes nothing for that operation.

Plugins are invoked in registration order.

Example
+++++++

The following example shows a plugin that contributes a ``BearerJWT`` security scheme and applies
it to every operation:

.. literalinclude:: /examples/plugins/openapi_document_plugin.py
   :language: python
   :caption: ``OpenAPIDocumentPlugin`` implementation example


Built-in plugins
----------------

.. toctree::
    :titlesonly:

    flash_messages
    problem_details
    pydantic

See also :doc:`/usage/htmx`, :doc:`/usage/metrics/opentelemetry` and :doc:`/usage/metrics/prometheus`.
