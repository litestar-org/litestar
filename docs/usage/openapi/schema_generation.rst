Configuring schema generation
-----------------------------

OpenAPI schema generation is enabled by default. To configure it you can pass an instance of
:class:`OpenAPIConfig <.openapi.OpenAPIConfig>` to the :class:`Litestar <litestar.app.Litestar>` class using the
``openapi_config`` kwarg:

.. code-block:: python

   from litestar import Litestar
   from litestar.openapi import OpenAPIConfig

   app = Litestar(
       route_handlers=[...], openapi_config=OpenAPIConfig(title="My API", version="1.0.0")
   )



Disabling schema generation
+++++++++++++++++++++++++++

If you wish to disable schema generation and not include the schema endpoints in your API, simply pass ``None`` as the
value for ``openapi_config``:

.. code-block:: python

   from litestar import Litestar

   app = Litestar(route_handlers=[...], openapi_config=None)


Serving behind a path prefix
++++++++++++++++++++++++++++

The schema's ``servers`` default to ``[{"url": "/"}]`` and do not follow the ASGI ``root_path``.
If the application is served under a path prefix, for example behind a reverse proxy or with
``uvicorn --root-path /api``, set the prefix in
:attr:`OpenAPIConfig.servers <litestar.openapi.OpenAPIConfig.servers>` so that the UIs send requests to the right URL:

.. code-block:: python

   from litestar import Litestar
   from litestar.openapi import OpenAPIConfig
   from litestar.openapi.spec import Server

   app = Litestar(
       route_handlers=[...],
       openapi_config=OpenAPIConfig(title="My API", version="1.0.0", servers=[Server(url="/api")]),
   )

This value is used everywhere the schema is produced, including :attr:`Litestar.openapi_schema <litestar.app.Litestar.openapi_schema>` and
``litestar schema openapi``.



Configuring schema generation on a route handler
-------------------------------------------------

By default, an `operation <https://spec.openapis.org/oas/latest.html#operation-object>`_ schema is generated for all route
handlers. You can omit a route handler from the schema by setting ``include_in_schema=False``:

.. code-block:: python

   from litestar import get


   @get(path="/some-path", include_in_schema=False)
   def my_route_handler() -> None: ...

You can also modify the generated schema for the route handler using the following kwargs:


``tags``
    A list of strings that correlate to the `tag specification <https://spec.openapis.org/oas/latest.html#tag-object>`_.

``security``:
    A list of dictionaries that correlate to the
    `security requirements specification <https://spec.openapis.org/oas/latest.html#securityRequirementObject>`_. The
    values for this key are string keyed dictionaries with the values being a list of objects.

``summary``
    Text used for the route's schema *summary* section.

``description``
    Text used for the route's schema *description* section.

``response_description``
    Text used for the route's response schema *description* section.

``operation_class``
    A subclass of :class:`Operation <.openapi.spec.operation.Operation>` which can be used to fully
    customize the `operation object <https://spec.openapis.org/oas/v3.1.0#operation-object>`_ for the handler.

``operation_id``
    A string or callable that returns a string, which servers as an identifier used for the route's schema *operationId*.

``deprecated``
    A boolean dictating whether this route should be marked as deprecated in the OpenAPI schema. Defaults
    to ``False``.

``raises``
    A list of exception classes extending from ``litestar.HttpException``. This list should describe all
    exceptions raised within the route handler's function/method. The Litestar ``ValidationException`` will be added
    automatically for the schema if any validation is involved (e.g. there are parameters specified in the
    method/function). For custom exceptions, a `detail` class property should be defined, which will be integrated
    into the OpenAPI schema. If `detail` isn't specified and the exception's status code matches one
    from `stdlib status code <https://docs.python.org/3/library/http.html#http-status-codes>`_, a generic message
    will be applied.

``responses``
    A dictionary of additional status codes and a description of their expected content.
    The expected content should be based on a Pydantic model describing its structure. It can also include
    a description and the expected media type. For example:

.. note::

    `operation_id` will be prefixed with the method name when function is decorated with `HTTPRouteHandler` and multiple
    `http_method`. Will also be prefixed with path strings used in `Routers` and `Controllers` to make sure id is unique.

.. code-block:: python

   from datetime import datetime
   from typing import Optional

   from pydantic import BaseModel

   from litestar import get
   from litestar.openapi.datastructures import ResponseSpec


   class Item(BaseModel): ...


   class ItemNotFound(BaseModel):
       was_removed: bool
       removed_at: Optional[datetime]


   @get(
       path="/items/{pk:int}",
       responses={
           404: ResponseSpec(
               data_container=ItemNotFound, description="Item was removed or not found"
           )
       },
   )
   def retrieve_item(pk: int) -> Item: ...

Besides integer status codes, the keys of ``responses`` can be the status code ranges ``"1XX"``, ``"2XX"``, ``"3XX"``,
``"4XX"`` and ``"5XX"``, or ``"default"`` for all status codes that are not declared otherwise. The ranges are spelled
with an uppercase ``X``, as the OpenAPI specification requires. Any other string key, including a numeric string such
as ``"404"``, raises an :exc:`~litestar.exceptions.ImproperlyConfiguredException`; use an integer for a single status
code. These keys are typed as :data:`~litestar.openapi.ResponseStatusCodeRange`, which can be used to annotate a mapping
that is defined outside of the handler.

.. code-block:: python

   @get(
       path="/items/{pk:int}",
       responses={
           404: ResponseSpec(
               data_container=ItemNotFound, description="Item was removed or not found"
           ),
           "5XX": ResponseSpec(data_container=ServerError, description="Server error"),
           "default": ResponseSpec(data_container=Error, description="Unexpected error"),
       },
   )
   def retrieve_item(pk: FromPath[int]) -> Item: ...

You can also specify ``security`` and ``tags`` on higher level of the application, e.g. on a controller, router, or the
app instance itself. For example:

.. code-block:: python

   from litestar import Litestar, get
   from litestar.openapi import OpenAPIConfig
   from litestar.openapi.spec import Components, SecurityScheme, Tag


   @get(
       "/public",
       tags=["public"],
       security=[{}],  # this endpoint is marked as having optional security
   )
   def public_path_handler() -> dict[str, str]:
       return {"hello": "world"}


   @get("/other", tags=["internal"], security=[{"apiKey": []}])
   def internal_path_handler() -> None: ...


   app = Litestar(
       route_handlers=[public_path_handler, internal_path_handler],
       openapi_config=OpenAPIConfig(
           title="my api",
           version="1.0.0",
           tags=[
               Tag(name="public", description="This endpoint is for external users"),
               Tag(name="internal", description="This endpoint is for internal users"),
           ],
           security=[{"BearerToken": []}],
           components=Components(
               security_schemes={
                   "BearerToken": SecurityScheme(
                       type="http",
                       scheme="bearer",
                   )
               },
           ),
       ),
   )


Accessing the OpenAPI schema in code
------------------------------------

The OpenAPI schema is generated during the :class:`Litestar <litestar.app.Litestar>` app's init method. Once init is finished,
its accessible as ``app.openapi_schema``. As such you can always access it inside route handlers, dependencies, etc. by
access the request instance:

.. code-block:: python

   from litestar import Request, get


   @get(path="/")
   def my_route_handler(request: Request) -> dict:
       schema = request.app.openapi_schema
       return schema.to_schema()


Model schemas
-------------

A model is documented with the schema of the library that validates it, so the document
describes the data the server accepts and returns:

- Dataclasses, ``msgspec.Struct`` subclasses, ``TypedDict``\ s and attrs classes are
  documented with the schema that msgspec generates with
  ``msgspec.json.schema_components()``.
- The models of another library are documented by the plugin of that library. The pydantic
  plugin documents pydantic models with the schema that pydantic generates: see
  :doc:`/usage/plugins/pydantic`.
- A schema plugin you register generates the schema of the types it supports, in place of
  both, where a route handler declares the type and where a class that msgspec documents
  has it.

To change the schema of a model, use the options of its library, as described in
`Customizing msgspec model schemas`_.

In a class that msgspec documents, enums and classes that msgspec does not describe itself,
such as :class:`~litestar.datastructures.UploadFile`, a model of another library or a class
with a schema plugin, are documented as on their own. An enum therefore has one component
there and as a parameter. What is in a model of another library is documented by that
library.

Litestar generates the schema itself for:

- DTO transfer models, i.e. handlers with a ``dto`` or ``return_dto``.
- Classes msgspec has no schema for: a class with a default that msgspec cannot encode to
  JSON, such as a ``Path``, and a class with a collection that msgspec does not know, such
  as ``deque[Item]``.
- Dataclasses, ``TypedDict``\ s and attrs classes that msgspec cannot decode, such as one
  with a field that is a union of two dataclasses.

A :class:`~litestar.params.KwargDefinition` on a field of a model that a library documents
is not read. Use the metadata of the library, such as ``msgspec.Meta``, which the library
also enforces.

``to_openapi_schema`` of the schema plugins for dataclasses, ``Struct``\ s and
``TypedDict``\ s and of :class:`~litestar.plugins.attrs.AttrsSchemaPlugin` returns a reference
to the component of the class. A schema plugin that calls one of these plugins, or a
subclass of one that calls ``super().to_openapi_schema()``, can return the reference, wrap
it, e.g. in a ``oneOf``, or read the schema it refers to with
``schema_creator.schema_registry.from_reference()``.


Request and response schemas
++++++++++++++++++++++++++++

A model can have one schema in a request and another in a response. A pydantic model with a
``computed_field``, for example, only has that field in a response. When the two schemas
differ, the model gets two components: ``<Name>-Input``, used by request bodies and
parameters, and ``<Name>-Output``, used by responses. A model with the same schema in both
directions, or used in one direction only, has a single ``<Name>`` component. A model that
contains a split model is split as well, also if another library documents it.


Customizing msgspec model schemas
+++++++++++++++++++++++++++++++++

Use the options described in the
`msgspec JSON schema docs <https://jcristharif.com/msgspec/jsonschema.html>`_: the class
docstring becomes the description, ``msgspec.Meta`` sets constraints, ``title``,
``description`` and ``examples``, and ``Meta(extra_json_schema=...)`` adds keys to the
schema.

.. literalinclude:: /examples/openapi/customize_msgspec_model_schema.py
    :caption: Customizing a msgspec model schema
    :language: python

``Stock`` is only returned, so the document has a single ``Stock`` component:

.. code-block:: json

   {
       "properties": {
           "sku": {
               "type": "string",
               "pattern": "^[A-Z]{3}-[0-9]{4}$",
               "examples": ["CHR-0001"]
           },
           "quantity": {
               "type": "integer",
               "minimum": 0,
               "description": "Units in the warehouse"
           },
           "warehouse": {
               "anyOf": [{"type": "string"}, {"type": "null"}],
               "deprecated": true
           }
       },
       "type": "object",
       "required": ["sku", "quantity"],
       "title": "Stock",
       "description": "Stock level of a product."
   }

msgspec's schema differs from the schema Litestar generates for other types in these ways:

- ``Decimal`` is a string with ``format: decimal``.
- ``datetime`` and ``time`` have no format. A ``datetime`` with ``Meta(tz=True)`` has
  ``format: date-time``, and a request has to give its offset.
- ``set`` and ``frozenset`` are arrays, with ``uniqueItems`` since msgspec 0.22.
- ``bytes`` is a string with ``contentEncoding: base64``.

In a class that Litestar documents because of a default that msgspec cannot encode, the
defaults are encoded with the ``type_encoders`` of the route handler. A default that
they cannot encode is left out. A class that route handlers with different
``type_encoders`` share has the defaults of the handler that generated the component.

A schema plugin you register is used for the classes that msgspec does not describe itself,
not for the types it does describe, such as a ``datetime`` or ``UUID`` field.


Naming components
+++++++++++++++++

A component is named after its class, and after the class or function the class is defined
in: ``Outer.Nested`` or ``create_app.Item``. If two classes have the same name, both names
get the modules that differ: two models named ``Item`` in the modules ``app.a`` and
``app.b`` become ``a_Item`` and ``b_Item``. Classes with the same module and name, such as
classes built by a factory function, cannot be told apart by name, so the second one gets a
``_2`` suffix.

Set ``__schema_name__`` on a class to choose the name of its component. It also sets the
component's title. Litestar reads it from the class itself, so subclasses do not inherit it.
A split model keeps the suffixes, e.g. ``IdContainer-Input``.

.. literalinclude:: /examples/openapi/customize_model_name.py
    :caption: Naming a component
    :language: python

The above results in this component:

.. code-block:: json

   {
       "IdContainer": {
           "properties": {
               "id": {"type": "string", "format": "uuid"}
           },
           "type": "object",
           "required": ["id"],
           "title": "IdContainer"
       }
   }


.. important::

    This only applies to schemas Litestar generates itself. If a type is documented
    via a plugin, the naming is left to that plugin.

:attr:`~.params.KwargDefinition.schema_component_key` on a request body or parameter gives
that use site its own copy of the component, under the given key. The key gets the
``-Input`` and ``-Output`` suffixes only when it is used in both directions on a split model:

.. code-block:: python

   from typing import Annotated

   from litestar import post
   from litestar.params import Body


   @post("/ids")
   async def create_id(data: Annotated[IdModel, Body(schema_component_key="NewId")]) -> None: ...

Two classes or use sites with the same explicit name, from ``__schema_name__`` or
``schema_component_key``, raise :class:`~litestar.exceptions.ImproperlyConfiguredException`.
A class whose automatic name is the explicit name of another one gets its module in its
name.


Unsupported keys
++++++++++++++++

In a schema that a library generates, keys that a model adds, such as those of msgspec's
``Meta(extra_json_schema=...)`` on a field, are kept only if they are JSON schema keywords
Litestar can convert. Other keys, such as specification extensions (``x-*``), ``$comment``,
``nullable``, ``externalDocs`` or ``xml``, are left out of the document, with one
:class:`~litestar.exceptions.LitestarWarning` per model and key. In a schema Litestar
generates itself, such as that of a DTO transfer model, msgspec's ``extra_json_schema`` is
ignored.



Customizing ``Operation`` class
-------------------------------

You can customize the `operation object <https://spec.openapis.org/oas/v3.1.0#operation-object>`_ used for a path in
the generated OpenAPI schemas by creating a subclass of :class:`Operation <.openapi.spec.operation.Operation>`.

This option can be helpful in situations where request data needs to be manually parsed as
Litestar will not know how to create the OpenAPI operation data by default.

.. literalinclude:: /examples/openapi/customize_operation_class.py
    :caption: Customize Components Example
    :language: python


The above example will result in an OpenAPI schema object that looks like this:

.. code-block:: json

    {
        "info": { "title": "Litestar API", "version": "1.0.0" },
        "openapi": "3.0.3",
        "servers": [{ "url": "/" }],
        "paths": {
            "/": {
                "post": {
                    "tags": ["ok"],
                    "summary": "Route",
                    "description": "Requires OK, Returns OK",
                    "operationId": "Route",
                    "requestBody": {
                        "content": {
                            "text": {
                                "schema": { "type": "string", "title": "Body", "example": "OK" }
                            }
                        },
                        "description": "OK is the only accepted value",
                        "required": false
                    },
                    "responses": {
                        "201": {
                            "description": "Document created, URL follows",
                            "headers": {}
                        }
                    },
                    "deprecated": false,
                    "x-codeSamples": [
                        {
                            "lang": "Python",
                            "source": "import requests; requests.get('localhost/example')",
                            "label": "Python"
                        },
                        {
                            "lang": "cURL",
                            "source": "curl -XGET localhost/example",
                            "label": "curl"
                        }
                    ]
                }
            }
        },
        "components": { "schemas": {} }
    }

.. attention::

   OpenAPI Vendor Extension fields need to start with `x-` and should not be processed with the default field name
   converter. To work around this, Litestar will honor an `alias` field provided to the
   `dataclass.field <https://docs.python.org/3/library/dataclasses.html#dataclasses.field>`_ metadata
   when generating the field name in the schema.


Generating examples
-------------------

Litestar can automatically generate examples for the ``example`` section of a schema.
To enable this feature, you'll need to have the
`polyfactory <https://polyfactory.litestar.dev/>`_ library installed, which is included
as a package extra under ``litestar[polyfactory`` and ``litestar[full]``.

Once installed, you can turn on example generation via the OpenAPI config:

.. literalinclude:: /examples/openapi/generating_examples.py
    :language: python

Examples are generated for request bodies, responses and parameters. The example of a
model, an enum or a DTO is added where the type is used, next to the reference to its
component, and not to the component:

.. code-block:: json

   {"allOf": [{"$ref": "#/components/schemas/Pet"}], "examples": [{"name": "Rex"}]}

The fields of a component have no generated examples. The component of a model that a library
documents has the examples declared through the model's library.
