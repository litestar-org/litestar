========
Pydantic
========

:class:`~litestar.plugins.pydantic.PydanticPlugin` adds support for
`pydantic <https://docs.pydantic.dev/latest/>`_ models. Litestar adds it to an application
if pydantic is installed.

Configuration
-------------

The options of the plugin are those that pydantic takes when it serializes and validates a
model, such as ``exclude_none`` or ``validate_strict``. Pass them to the plugin, or declare a
:class:`~litestar.plugins.pydantic.PydanticConfig` with ``plugin_configs`` on the application,
a router, a controller or a route handler:

.. literalinclude:: /examples/plugins/pydantic_config.py
    :language: python

``/user`` returns ``{"first_name": "Ada", "nickname": null}`` and ``/public/user`` returns
``{"firstName": "Ada"}``.

The configuration of the closest layer applies, as a whole: the options of the layers above
it, and those passed to the plugin, do not apply with it.

File uploads
------------

A file of a multipart form is an
:class:`UploadFile <litestar.datastructures.UploadFile>`, which Pydantic does not
support natively. When handling file uploads in Pydantic models, use
:class:`~litestar.plugins.pydantic.PydanticUploadFile` instead:

.. literalinclude:: /examples/plugins/pydantic_upload_file.py
    :language: python

The plugin sets ``PydanticUploadFile`` as ``upload_file_class`` on the application,
if ``upload_file_class`` is not already set.

OpenAPI schemas
---------------

The plugin documents subclasses of ``pydantic.BaseModel``, including ``RootModel``, with
the schema that pydantic generates with ``pydantic.TypeAdapter.json_schemas()``, so the
document describes the data pydantic accepts and returns. What that schema contains, and
the options of pydantic that change it, are described in the
`pydantic JSON schema docs <https://docs.pydantic.dev/latest/concepts/json_schema/>`_.

.. important::

    Documenting a pydantic model requires pydantic 2.11 or later

Keys in ``json_schema_extra`` that are not JSON schema keywords Litestar can convert are
left out, as described in :ref:`usage/openapi/schema_generation:Unsupported keys`.

A model with a type that pydantic has no JSON schema for cannot be documented: generating
the document raises an :class:`~litestar.exceptions.ImproperlyConfiguredException` that
names the model.

To document a model with a schema pydantic does not generate, register an
:class:`~litestar.plugins.OpenAPISchemaPlugin` for it. Its schema is used where a route
handler declares the model. Where the model is in another pydantic model, pydantic documents
it.


Request and response schemas
++++++++++++++++++++++++++++

A request has the schema that pydantic generates for validation, and a response the one it
generates for serialization. A model whose two schemas differ has an ``-Input`` and an
``-Output`` component, see
:ref:`usage/openapi/schema_generation:Request and response schemas`.

With ``by_alias`` in the :class:`~litestar.plugins.pydantic.PydanticConfig` of a route
handler, or with the ``prefer_alias`` option of the plugin, the schema of a response has the
aliases of the fields. A model that is returned with and without it has two components,
e.g. ``User`` and ``User_2``.

Other options that change a response, such as ``exclude`` or ``exclude_none``, do not
change its schema, as pydantic does not support passing those options when generating
schemas through its public API. As a result, schemas for such routes may be inaccurate.
To work around this, DTOs can be used, which fully support dynamic filtering with
correct schema generation.

With ``create_examples=True``, the generated example of a model in a request has the names
that the model validates by and no computed fields, and the one in a response is the model
as the route handler serializes it. A request has no example if the model does not accept
it.


Component names
+++++++++++++++

pydantic names the components of its models. ``__schema_name__`` does not apply to a model,
or to a class in a model.

The plugin generates the schemas of requests and those of responses separately. pydantic
tells two models with the same class name apart by their modules, e.g. ``app__a__Item``
and ``app__b__Item``, among the models of requests and among the models of responses, but
not across the two:

- One that is only in requests and one that is only in responses are ``Item-Input`` and
  ``Item-Output``, like the two schemas of one model.
- One that is in requests and responses, next to another that is only in responses, is
  ``Item`` in requests and ``app__a__Item`` in responses.

Each component has the schema of its model. To give one of the models a name of its own
where a route handler declares it, set
:attr:`~litestar.params.KwargDefinition.schema_component_key` there. If that is the name of
a component of pydantic, the one of pydantic gets a number, e.g. ``Item_2``.


Classes in a model
++++++++++++++++++

pydantic documents what is in a model, in components that it names:

- An enum in a model is a component named after the enum, e.g. ``Color``. It is not the
  component of the same enum where Litestar documents it, as the type of a parameter or in
  a dataclass. Such an enum is in the document twice, and the component of Litestar has the
  modules of the enum in its name, e.g. ``app_models_Color``.
- A dataclass or ``TypedDict`` in a model is a component named after the class, e.g.
  ``Address``. Where a route handler uses the class directly, msgspec documents it, in a
  second component with the modules of the class in its name, e.g. ``app_models_Address``,
  or with the ``__schema_name__`` of the class. If that is the name of a component of
  pydantic, the one of pydantic gets a number, e.g. ``Address_2``.


pydantic types outside a model
++++++++++++++++++++++++++++++

A pydantic type that is no model, such as ``EmailStr``, has pydantic's schema where a route
handler declares it. ``Json[T]`` is documented as ``T`` there, the type the server decodes.

.. note::

   Outside a model, the server rejects pydantic types other than ``Json`` as request
   parameters or bodies, so use them inside a model.


pydantic dataclasses and DTOs
+++++++++++++++++++++++++++++

- A pydantic dataclass is decoded and documented by msgspec, like any dataclass. A default
  or a constraint set with ``pydantic.Field`` on one of its fields is not documented, and
  the constraint is not enforced.
- The transfer models of a :class:`~litestar.plugins.pydantic.PydanticDTO` are documented
  by Litestar, like those of any DTO. A key in a field's ``json_schema_extra`` that Litestar
  cannot convert raises a ``ValueError`` there, and a model-level ``json_schema_extra`` is
  ignored.
- A pydantic model that is the type of a field of a DTO transfer model, and not a nested
  transfer model, is documented by pydantic.
