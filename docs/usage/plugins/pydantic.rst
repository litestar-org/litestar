========
Pydantic
========

:class:`~litestar.plugins.pydantic.PydanticPlugin` adds support for
`pydantic <https://docs.pydantic.dev/latest/>`_ models. Litestar adds it to an application
if pydantic is installed.

OpenAPI schemas
---------------

:class:`~litestar.plugins.pydantic.PydanticSchemaPlugin`, a part of the plugin, documents
subclasses of ``pydantic.BaseModel``, including ``RootModel``, and the dataclasses and
``TypedDict``\ s nested in them. It uses the schema pydantic generates, with
``pydantic.TypeAdapter.json_schemas()``, so the document describes the data pydantic
accepts and returns. :ref:`usage/openapi/schema_generation:Model schemas` describes what holds
for the models of every library, such as how components are named.

Documenting a pydantic model requires pydantic 2.11 or later; with an older version,
generating the document raises an
:class:`~litestar.exceptions.ImproperlyConfiguredException` that names the requirement.

Models that are nested in each other more than about 50 times exceed Python's default recursion
limit when pydantic generates their schemas, and the document cannot be generated. An application
with such models has to raise the limit with :func:`sys.setrecursionlimit`.


Customizing the schema of a model
+++++++++++++++++++++++++++++++++

Use the options described in the
`pydantic JSON schema docs <https://docs.pydantic.dev/latest/concepts/json_schema/>`_: the
model docstring becomes the description, ``Field`` sets descriptions, constraints and
examples, ``json_schema_extra`` (a dict or a callable) adds keys to a model or field schema,
and ``WithJsonSchema`` replaces the schema of a type.

.. literalinclude:: /examples/openapi/customize_pydantic_model_schema.py
    :caption: Customizing a pydantic model schema
    :language: python

``Product`` is used in both directions and ``label`` only exists in responses, so the
document has a ``Product-Input`` and a ``Product-Output`` component. ``Product-Output`` looks
like this, and ``Product-Input`` is the same without ``label``:

.. code-block:: json

   {
       "properties": {
           "name": {
               "type": "string",
               "maxLength": 50,
               "title": "Name",
               "description": "Display name"
           },
           "sku": {
               "type": "string",
               "pattern": "^[A-Z]{3}-[0-9]{4}$",
               "title": "Sku"
           },
           "price": {
               "type": "integer",
               "exclusiveMinimum": 0,
               "title": "Price",
               "description": "Price in cents"
           },
           "label": {"type": "string", "title": "Label", "readOnly": true}
       },
       "type": "object",
       "required": ["name", "sku", "price", "label"],
       "title": "Product",
       "description": "A product in the catalogue.",
       "examples": [{"name": "Chair", "price": 4900, "sku": "CHR-0001"}]
   }

To document a model with a schema pydantic does not generate, register a schema plugin for
it, or subclass :class:`~litestar.plugins.pydantic.PydanticSchemaPlugin` and override
``to_openapi_schema``: return your own schema, or the value of
``super().to_openapi_schema()`` to keep pydantic's component. A schema the subclass returns
for a model is also used where the model is nested in a pydantic model.

``__schema_name__`` names the component of a model, as for any class. It also sets the
component's title, unless the model sets ``model_config["title"]``.

.. literalinclude:: /examples/openapi/customize_pydantic_model_name.py
    :caption: Naming the component of a pydantic model
    :language: python


Request and response schemas
++++++++++++++++++++++++++++

A model has one schema in a request and another in a response if pydantic validates and
serializes it differently: a ``computed_field`` is only returned, an alias may only apply
when validating, and a ``Decimal`` is accepted as a number or a string but returned as a
string. Such a model has an ``-Input`` and an ``-Output`` component.

pydantic's ``json_schema_mode_override`` setting applies to the model that sets it: with
``"serialization"``, the model has its response schema in a request as well, and a single
component. The models nested in it are documented as without the setting.

With ``create_examples=True``, the generated example of a model in a request uses the names
that validation accepts and leaves out computed fields. If validation accepts no dump of the
example, the request has no example.


What pydantic documents
+++++++++++++++++++++++

pydantic's schema differs from the schema Litestar generates for other types in these
ways:

- Properties carry pydantic's titles, e.g. ``"title": "Name"``.
- ``model_config["example"]`` is not read; use ``json_schema_extra={"examples": [...]}``.
- A request schema has one name for a field, the one pydantic documents: the alias, or the
  field name with ``validate_by_alias=False``. Before pydantic 2.14 it is always the alias.
  Response schemas use aliases if the ``prefer_alias`` option of
  :class:`~litestar.plugins.pydantic.PydanticPlugin` or
  :class:`~litestar.plugins.pydantic.PydanticInitPlugin` is set.
- ``bytes`` is a string with ``format: binary``, or with ``format: base64url`` if the
  model's ``val_json_bytes`` or ``ser_json_bytes`` setting is ``base64``.
- ``set`` and ``frozenset`` are arrays with ``uniqueItems``.
- pydantic types have pydantic's schema inside and outside a model:

  - ``AnyUrl`` has ``format: uri`` and ``minLength: 1``, and ``HttpUrl`` also
    ``maxLength: 2083``.
  - ``IPvAnyAddress``, ``IPvAnyInterface`` and ``IPvAnyNetwork`` have the formats
    ``ipvanyaddress``, ``ipvanyinterface`` and ``ipvanynetwork``.
  - ``NameEmail`` has ``format: name-email``.
  - ``SecretStr`` and ``SecretBytes`` are ``writeOnly`` strings with ``format: password``.
  - ``ByteSize`` is a non-negative integer, or in request schemas also a size string such
    as ``"1kb"``.
  - ``Json[T]`` inside a model is a string with ``contentMediaType: application/json`` in
    requests and ``T`` in responses; outside a model it is documented as ``T``, the type the
    server decodes.
  - ``PastDate`` and similar types have no description.
- A dataclass or ``TypedDict`` in a model is a component that pydantic names after the class,
  e.g. ``Point``. ``__schema_name__`` of the class sets the title of that component, and not
  its name.
- A type alias in a model, declared with ``type`` or ``TypeAliasType``, is a component named
  after the alias, e.g. ``Ids``. An alias of an enum is not one, and an alias of a model only
  from pydantic 2.14 on: the field refers to the component of the enum or the model.
- Two of these components with the same name are told apart by their modules, in pydantic's
  form or in Litestar's, e.g. ``app__a__Point`` or ``a_Point``, or by a number, e.g. ``Ids_2``.
- A dataclass used inside a pydantic model and directly by a handler has two components,
  one generated by pydantic and one by msgspec, e.g. ``Address`` and ``Address_2``.
- A class that pydantic only checks with ``isinstance``, which a model allows with
  ``arbitrary_types_allowed``, is documented by Litestar: by the schema plugin you register
  for it, and as any value without one. A generic class, such as a generic ``Struct``, is
  documented without its type arguments.
- A type with a validator that pydantic has no schema for, e.g. a custom type with a plain
  ``__get_pydantic_core_schema__``, is documented as any value, with a
  :class:`~litestar.exceptions.LitestarWarning`. Give it a schema with ``WithJsonSchema``.
- Keys in ``json_schema_extra`` that are not JSON schema keywords Litestar can convert are
  left out, as described in :ref:`usage/openapi/schema_generation:Unsupported keys`.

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
