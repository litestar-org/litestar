OpenAPI
=======

Litestar has first class OpenAPI support offering the following features:

- Automatic `OpenAPI 3.1.0 Schema <https://spec.openapis.org/oas/v3.1.0>`_ generation, which is available as both YAML
  and JSON.
- Builtin support for static documentation site generation using several different libraries.
- Full configuration using pre-defined type-safe dataclasses.


Litestar includes a complete implementation of the `latest version of the OpenAPI specification <https://spec.openapis.org/oas/latest.html>`_
using Python dataclasses. This implementation is used as a basis for generating OpenAPI specs,
supporting :func:`~dataclasses.dataclass`, :class:`~typing.TypedDict`,
as well as Pydantic and msgspec models, and any 3rd party entities
for which a :ref:`plugin <plugins>` is implemented.

This is also highly configurable - and users can customize the OpenAPI spec in a variety of ways - ranging from passing
configuration globally to setting
:ref:`specific kwargs on route <usage/openapi/schema_generation:Configuring schema generation on a route handler>`
handler decorators.

Default schemas
---------------

The generated schema is served as JSON at ``/openapi.json``, relative to
:attr:`OpenAPIConfig.path <litestar.openapi.OpenAPIConfig.path>`. With the default path, this is
``/schema/openapi.json``. Use this URL to import the schema into third party tools, such as the Scalar API client or
Postman.

To also serve the schema as YAML at ``/openapi.yaml`` and ``/openapi.yml``, add
:class:`YamlRenderPlugin <litestar.openapi.plugins.YamlRenderPlugin>` to
:attr:`OpenAPIConfig.render_plugins <litestar.openapi.OpenAPIConfig.render_plugins>`. This requires the
``litestar[yaml]`` extra.

.. toctree::

    schema_generation
    ui_plugins
