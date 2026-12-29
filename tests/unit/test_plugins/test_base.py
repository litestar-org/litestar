# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from click import Group

from litestar import Litestar, MediaType, get
from litestar.constants import UNDEFINED_SENTINELS
from litestar.dto import AbstractDTO
from litestar.file_system import FileSystemRegistry
from litestar.plugins import (
    CLIPlugin,
    InitPlugin,
    OpenAPIDocumentPlugin,
    OpenAPISchemaPlugin,
    PluginRegistry,
    SerializationPlugin,
)
from litestar.plugins.attrs import AttrsSchemaPlugin
from litestar.plugins.core import MsgspecDIPlugin
from litestar.plugins.pydantic import PydanticPlugin
from litestar.testing import create_test_client
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from litestar.config.app import AppConfig


def test_plugin_on_app_init() -> None:
    @get("/", media_type=MediaType.TEXT)
    def greet() -> str:
        return "hello world"

    tag = "on_app_init_called"

    def on_startup(app: Litestar) -> None:
        app.state.called = True

    class PluginWithInitOnly(InitPlugin):
        def on_app_init(self, app_config: AppConfig) -> AppConfig:
            app_config.tags.append(tag)
            app_config.on_startup.append(on_startup)
            app_config.route_handlers.append(greet)
            return app_config

    with create_test_client(plugins=[PluginWithInitOnly()]) as client:
        response = client.get("/")
        assert response.text == "hello world"

        assert tag in client.app.tags
        assert client.app.state.called


def test_plugin_registry() -> None:
    class MyCLIPlugin(CLIPlugin):
        def on_cli_init(self, cli: Group) -> None:
            pass

    class MySerializationPlugin(SerializationPlugin):
        def supports_type(self, field_definition: FieldDefinition) -> bool:
            return False

        def create_dto_for_type(self, field_definition: FieldDefinition) -> type[AbstractDTO]:
            raise NotImplementedError()

    cli_plugin = MyCLIPlugin()
    serialization_plugin = MySerializationPlugin()
    openapi_plugin = AttrsSchemaPlugin()
    init_plugin = PydanticPlugin()

    registry = PluginRegistry([cli_plugin, serialization_plugin, openapi_plugin, init_plugin])

    assert registry.openapi == (openapi_plugin,)
    assert registry.cli == (cli_plugin,)
    assert registry.serialization == (serialization_plugin,)
    assert registry.init == (init_plugin,)

    assert openapi_plugin in registry
    assert serialization_plugin in registry
    assert init_plugin in registry
    assert cli_plugin in registry

    assert set(registry) == {openapi_plugin, cli_plugin, init_plugin, serialization_plugin}


def test_plugin_registry_get() -> None:
    class MyCLIPlugin(CLIPlugin):
        def on_cli_init(self, cli: Group) -> None:
            pass

    cli_plugin = MyCLIPlugin()

    with pytest.raises(KeyError, match="No plugin of type 'MyCLIPlugin' registered"):
        PluginRegistry([]).get(MyCLIPlugin)

    assert PluginRegistry([cli_plugin]).get(MyCLIPlugin) is cli_plugin


def test_plugin_registry_stringified_get() -> None:
    class MyCLIPlugin(CLIPlugin):
        def on_cli_init(self, cli: Group) -> None:
            pass

    cli_plugin = MyCLIPlugin()
    pydantic_plugin = PydanticPlugin()
    with pytest.raises(KeyError):
        PluginRegistry([MyCLIPlugin()]).get(
            "litestar2.plugins.pydantic.PydanticPlugin"
        )  # not a fqdn.  should fail # type: ignore[list-item]
        PluginRegistry([]).get("CLIPlugin")  # not a fqdn.  should fail # type: ignore[list-item]

    assert PluginRegistry([cli_plugin, pydantic_plugin]).get(MyCLIPlugin) is cli_plugin
    assert PluginRegistry([cli_plugin, pydantic_plugin]).get(PydanticPlugin) is pydantic_plugin
    assert PluginRegistry([cli_plugin, pydantic_plugin]).get("PydanticPlugin") is pydantic_plugin
    assert (
        PluginRegistry([cli_plugin, pydantic_plugin]).get("litestar.plugins.pydantic.PydanticPlugin") is pydantic_plugin
    )


def test_openapi_schema_plugin_is_constrained_field() -> None:
    assert OpenAPISchemaPlugin.is_constrained_field(FieldDefinition.from_annotation(str)) is False


def test_openapi_schema_plugin_is_undefined_sentinel() -> None:
    for value in UNDEFINED_SENTINELS:
        assert OpenAPISchemaPlugin.is_undefined_sentinel(value) is False


def test_openapi_document_plugin_in_public_namespaces() -> None:
    """``OpenAPIDocumentPlugin`` is exported from both ``litestar.plugins`` and ``litestar.plugins.base``."""
    import litestar.plugins as plugins_pkg
    import litestar.plugins.base as plugins_base

    assert "OpenAPIDocumentPlugin" in plugins_pkg.__all__
    assert "OpenAPIDocumentPlugin" in plugins_base.__all__
    assert plugins_pkg.OpenAPIDocumentPlugin is plugins_base.OpenAPIDocumentPlugin


def test_openapi_document_plugin_slots_are_minimal() -> None:
    """``__slots__`` is empty — the base class is a marker; subclasses define their own state."""
    assert OpenAPIDocumentPlugin.__slots__ == ()
    # Subclasses without __dict__ or own __slots__ cannot grow ad-hoc attributes.
    plugin = OpenAPIDocumentPlugin()
    with pytest.raises(AttributeError):
        plugin.foo = 1  # type: ignore[attr-defined]


def test_openapi_document_plugin_default_methods_return_none() -> None:
    """A bare subclass returns ``None`` from both default contribution methods."""

    class Bare(OpenAPIDocumentPlugin):
        pass

    plugin = Bare()
    assert plugin.get_openapi_components() is None
    # The default ``get_openapi_operation`` ignores its argument; pass ``None``.
    assert plugin.get_openapi_operation(None, "GET", "/") is None  # type: ignore[arg-type]


def test_openapi_document_plugin_subclass_isinstance() -> None:
    """Subclasses are detectable via ``isinstance`` so the registry can collect them."""

    class Concrete(OpenAPIDocumentPlugin):
        pass

    assert isinstance(Concrete(), OpenAPIDocumentPlugin)


def test_plugin_registry_openapi_document_collected() -> None:
    """Registering an ``OpenAPIDocumentPlugin`` instance exposes it via the registry."""

    class MyDocumentPlugin(OpenAPIDocumentPlugin):
        pass

    document_plugin = MyDocumentPlugin()
    schema_plugin = AttrsSchemaPlugin()

    registry = PluginRegistry([document_plugin, schema_plugin])

    assert registry.openapi_document == (document_plugin,)
    # Schema plugins remain collected separately and are not aliased into the new collection.
    assert registry.openapi == (schema_plugin,)


def test_plugin_registry_openapi_document_preserves_registration_order() -> None:
    """Registration order is preserved across multiple ``OpenAPIDocumentPlugin`` instances."""

    class A(OpenAPIDocumentPlugin):
        pass

    class B(OpenAPIDocumentPlugin):
        pass

    class C(OpenAPIDocumentPlugin):
        pass

    a, b, c = A(), B(), C()
    registry = PluginRegistry([a, b, c])

    assert registry.openapi_document == (a, b, c)


def test_plugin_registry_openapi_document_excludes_non_document_plugins() -> None:
    """Non-``OpenAPIDocumentPlugin`` instances are not collected into ``openapi_document``."""

    class MyCLIPlugin(CLIPlugin):
        def on_cli_init(self, cli: Group) -> None:
            pass

    registry = PluginRegistry([MyCLIPlugin(), AttrsSchemaPlugin(), PydanticPlugin()])

    assert registry.openapi_document == ()


@pytest.mark.parametrize(("pydantic_plugin",), [(PydanticPlugin(),), (None,)])
@pytest.mark.parametrize(("attrs_plugin",), [(AttrsSchemaPlugin(),), (None,)])
def test_app_get_default_plugins(
    pydantic_plugin: PydanticPlugin | None, attrs_plugin: AttrsSchemaPlugin | None
) -> None:
    plugins = [p for p in (pydantic_plugin, attrs_plugin) if p is not None]
    default_plugins = Litestar._get_default_plugins(plugins)  # type: ignore[arg-type]
    assert {type(p) for p in default_plugins} == {
        PydanticPlugin,
        AttrsSchemaPlugin,
        MsgspecDIPlugin,
        FileSystemRegistry,
    }
    assert pydantic_plugin is None or pydantic_plugin in default_plugins
