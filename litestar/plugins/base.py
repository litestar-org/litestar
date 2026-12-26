# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import abc
from contextlib import contextmanager
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Generic,
    Literal,
    Protocol,
    Self,
    TypeAlias,
    Union,
    cast,
    runtime_checkable,
)

import msgspec
from typing_extensions import TypeVar

from litestar.exceptions import ImproperlyConfiguredException
from litestar.utils.predicates import is_class_and_subclass

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from inspect import Signature

    from click import Group

    from litestar._openapi.schema_generation import SchemaCreator
    from litestar.app import Litestar
    from litestar.config.app import AppConfig
    from litestar.dto import AbstractDTO
    from litestar.openapi.spec import Reference, Schema
    from litestar.routes import BaseRoute
    from litestar.typing import FieldDefinition

__all__ = (
    "CLIPlugin",
    "ConfigurablePlugin",
    "DIPlugin",
    "InitPlugin",
    "InitPluginProtocol",
    "OpenAPISchemaPlugin",
    "PluginConfig",
    "PluginProtocol",
    "PluginRegistry",
    "ReceiveRoutePlugin",
    "SerializationMode",
    "SerializationPlugin",
    "TypePlugin",
)

SerializationMode: TypeAlias = Literal["encode", "decode"]


@runtime_checkable
class InitPluginProtocol(Protocol):
    """Protocol used to define plugins that affect the application's init process.

    .. deprecated:: 2.15
        Use 'InitPlugin' instead
    """

    __slots__ = ()

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        """Receive the :class:`AppConfig<.config.app.AppConfig>` instance after `on_app_init` hooks have been called.

        Examples:
            .. code-block:: python

                from litestar import Litestar, get
                from litestar.di import Provider
                from litestar.plugins import InitPluginProtocol


                def get_name() -> str:
                    return "world"


                @get("/my-path")
                def my_route_handler(name: str) -> dict[str, str]:
                    return {"hello": name}


                class MyPlugin(InitPluginProtocol):
                    def on_app_init(self, app_config: AppConfig) -> AppConfig:
                        app_config.dependencies["name"] = Provider(
                            get_name, key="name", sync_to_thread=False
                        )
                        app_config.route_handlers.append(my_route_handler)
                        return app_config


                app = Litestar(plugins=[MyPlugin()])

        Args:
            app_config: The :class:`AppConfig <litestar.config.app.AppConfig>` instance.

        Returns:
            The app config object.
        """
        return app_config  # pragma: no cover


class InitPlugin(InitPluginProtocol):
    """Protocol used to define plugins that affect the application's init process."""

    __slots__ = ()

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        """Receive the :class:`AppConfig<.config.app.AppConfig>` instance after `on_app_init` hooks have been called.

        Examples:
            .. code-block:: python

                from litestar import Litestar, get
                from litestar.di import Provider
                from litestar.plugins import InitPluginProtocol


                def get_name() -> str:
                    return "world"


                @get("/my-path")
                def my_route_handler(name: str) -> dict[str, str]:
                    return {"hello": name}


                class MyPlugin(InitPluginProtocol):
                    def on_app_init(self, app_config: AppConfig) -> AppConfig:
                        app_config.dependencies["name"] = Provider(
                            get_name, key="name", sync_to_thread=False
                        )
                        app_config.route_handlers.append(my_route_handler)
                        return app_config


                app = Litestar(plugins=[MyPlugin()])

        Args:
            app_config: The :class:`AppConfig <litestar.config.app.AppConfig>` instance.

        Returns:
            The app config object.
        """
        return app_config  # pragma: no cover


class ReceiveRoutePlugin:
    """Receive routes as they are added to the application."""

    __slots__ = ()

    def receive_route(self, route: BaseRoute) -> None:
        """Receive routes as they are registered on an application."""


class CLIPlugin:
    """Plugin protocol to extend the CLI Server Lifespan."""

    def on_cli_init(self, cli: Group) -> None:
        """Called when the CLI is initialized.

        This can be used to extend or override existing commands.

        Args:
            cli: The root :class:`click.Group` of the Litestar CLI

        Examples:
            .. code-block:: python

                from litestar import Litestar
                from litestar.plugins import CLIPlugin
                from click import Group


                class CLIPlugin(CLIPlugin):
                    def on_cli_init(self, cli: Group) -> None:
                        @cli.command()
                        def is_debug_mode(app: Litestar):
                            print(app.debug)


                app = Litestar(plugins=[CLIPlugin()])
        """

    @contextmanager
    def server_lifespan(self, app: Litestar) -> Iterator[None]:
        yield


class SerializationPlugin(abc.ABC):
    """Abstract base class for plugins that extend DTO functionality"""

    @abc.abstractmethod
    def supports_type(self, field_definition: FieldDefinition) -> bool:
        """Given a value of indeterminate type, determine if this value is supported by the plugin.

        Args:
            field_definition: A parsed type.

        Returns:
            Whether the type is supported by the plugin.
        """
        raise NotImplementedError()

    @abc.abstractmethod
    def create_dto_for_type(self, field_definition: FieldDefinition) -> type[AbstractDTO]:
        """Given a parsed type, create a DTO class.

        Args:
            field_definition: A parsed type.

        Returns:
            A DTO class.
        """
        raise NotImplementedError()


class DIPlugin(abc.ABC):
    """Extend dependency injection"""

    @abc.abstractmethod
    def has_typed_init(self, type_: Any) -> bool:
        """Return ``True`` if ``type_`` has type information available for its
        :func:`__init__` method that cannot be extracted from this method's type
        annotations (e.g. a Pydantic BaseModel subclass), and
        :meth:`DIPlugin.get_typed_init` supports extraction of these annotations.
        """
        ...

    @abc.abstractmethod
    def get_typed_init(self, type_: Any) -> tuple[Signature, dict[str, Any]]:
        r"""Return signature and type information about the ``type_``\ s :func:`__init__`
        method.
        """
        ...


class OpenAPISchemaPlugin(abc.ABC):
    """Plugin to extend the support of OpenAPI schema generation for non-library types."""

    @staticmethod
    def is_plugin_supported_type(value: Any) -> bool:
        """Given a value of indeterminate type, determine if this value is supported by the plugin.

        This is called by the default implementation of :meth:`is_plugin_supported_field` for
        backwards compatibility. User's should prefer to override that method instead.

        Args:
            value: An arbitrary value.

        Returns:
            A bool indicating whether the value is supported by the plugin.
        """
        raise NotImplementedError(
            "One of either is_plugin_supported_type or is_plugin_supported_field should be defined. "
            "The default implementation of is_plugin_supported_field calls is_plugin_supported_type "
            "for backwards compatibility. Users should prefer to override is_plugin_supported_field "
            "as it receives a 'FieldDefinition' instance which is more useful than a raw type."
        )

    @abc.abstractmethod
    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        """Given a type annotation, transform it into an OpenAPI schema class.

        Args:
            field_definition: An :class:`OpenAPI <litestar.openapi.spec.schema.Schema>` instance.
            schema_creator: An instance of the openapi SchemaCreator.

        Returns:
            An :class:`OpenAPI <litestar.openapi.spec.schema.Schema>` instance.
        """
        raise NotImplementedError()

    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        """Given a :class:`FieldDefinition <litestar.typing.FieldDefinition>` that represents an indeterminate type,
        determine if this value is supported by the plugin

        Args:
            field_definition: A parsed type.

        Returns:
            Whether the type is supported by the plugin.
        """
        return self.is_plugin_supported_type(field_definition.annotation)

    @staticmethod
    def is_undefined_sentinel(value: Any) -> bool:
        """Return ``True`` if ``value`` should be treated as an undefined field"""
        return False

    @staticmethod
    def is_constrained_field(field_definition: FieldDefinition) -> bool:
        """Return ``True`` if the field should be treated as constrained. If returning
        ``True``, constraints should be defined in the field's extras
        """
        return False


class PluginConfig:
    """The configuration for a plugin of type ``plugin_class``

    .. versionadded:: 3.0
    """

    plugin_class: ClassVar[type[ConfigurablePlugin[Any]]]
    """The class of the plugins that the configuration is for"""

    def merge(self, outer: Any) -> Self:
        """Merge the 'PluginConfig' instance of the layer above with this one. By
        default, return the current config (i.e. closest layer wins)
        """
        return self

    def alters_schema(self, mode: SerializationMode) -> bool:
        """Return whether the JSON schemas that the ``plugin_class`` generates for ``mode``
        may depend on this configuration

        Args:
            mode: ``"decode"`` for the schemas of requests, ``"encode"`` for the schemas of responses
        """
        return True


ConfigT = TypeVar("ConfigT", bound="PluginConfig | None", default=None)


class ConfigurablePlugin(Generic[ConfigT]):
    """A plugin that can be configured on layers via their ``plugin_configs``

    .. versionadded:: 3.0
    """


class TypePlugin(InitPlugin, ConfigurablePlugin[ConfigT]):
    """Support a type Litestar does not know.

    .. versionadded:: 3.0
    """

    supported_type: ClassVar[Any]
    """The type to support"""

    def is_supported_type(self, type_: Any) -> bool:
        """Return whether the plugin supports ``type_``"""
        if isinstance(type_, type):
            return issubclass(type_, self.supported_type)
        return is_class_and_subclass(type_, self.supported_type)

    def decode(self, type_: Any, value: Any, config: ConfigT | None) -> Any:
        """Decode the raw ``value`` into ``type_``.

        Args:
            type_: The "target type" as declared; :attr:`supported_type` or a subclass thereof
            value: The raw value to decode
            config: The configuration that the layers of the handler declare for the plugin

        Raises:
            ValueError: If ``value`` is invalid. The error message will be included in the response
        """
        raise NotImplementedError

    def encode(self, value: Any, config: ConfigT | None) -> Any:
        """Encode ``value`` into a type that's natively supported by Litestar.

        Args:
            value: An instance of :attr:`supported_type`
            config: The configuration that the layers of the handler declare for the plugin
        """
        raise NotImplementedError

    def encode_schema_value_for_mode(self, value: Any, mode: SerializationMode, config: ConfigT | None) -> Any:
        """Encode a ``value`` inside an OpenAPI schema, according to ``mode``, if it differs.
        By default, return from :meth:`encode`.

        Args:
            value: An instance of :attr:`supported_type`
            mode: ``"decode"`` for the value of a request, ``"encode"`` for the value of a response
            config: The configuration that the layers of the handler declare for the plugin
        """
        return self.encode(value, config)

    def get_json_schema(self, type_: Any, config: ConfigT | None) -> dict[str, Any] | None:
        """Return the JSON schema of ``type_``.

        Args:
            type_: The type as declared; :attr:`supported_type` or a subclass thereof
            config: The configuration that the layers of the handler declare for the plugin

        Returns:
            The JSON schema, without a ``$ref``. ``None`` if :meth:`get_json_schemas` generates the schema of ``type_``
        """
        return None

    def get_json_schemas(
        self, types: Sequence[Any], config: ConfigT | None
    ) -> tuple[Sequence[dict[str, Any]], Mapping[str, dict[str, Any]]]:
        """Return the JSON schemas of all ``types``.

        Args:
            types: The types as declared that :meth:`get_json_schema` returned ``None`` for
            config: The configuration that the layers of the handlers declare for the plugin

        Returns:
            The JSON schema of each type, in the order of ``types``, and the definitions by name that they refer to as
            ``#/$defs/<name>``. A definition is a component with its name
        """
        raise NotImplementedError

    def get_json_schema_for_mode(
        self, type_: Any, mode: SerializationMode, config: ConfigT | None
    ) -> dict[str, Any] | None:
        """Return the JSON schema of ``type_`` for ``mode``, if the schemas of requests
        and responses differ. By default, return the schema of :meth:`get_json_schema`.

        Args:
            type_: The type as declared; :attr:`supported_type` or a subclass thereof
            mode: ``"decode"`` for the value of a request, ``"encode"`` for the value of a response
            config: The configuration that the layers of the handler declare for the plugin
        """
        return self.get_json_schema(type_, config)

    def get_json_schemas_for_mode(
        self, types: Sequence[Any], mode: SerializationMode, config: ConfigT | None
    ) -> tuple[Sequence[dict[str, Any]], Mapping[str, dict[str, Any]]]:
        """Return the JSON schemas of ``types`` for ``mode``, if the schemas of requests
        and responses differ. By default, return the schemas of :meth:`get_json_schemas`

        Args:
            types: The types as declared that :meth:`get_json_schema_for_mode` returned ``None`` for
            mode: ``"decode"`` for the values of requests, ``"encode"`` for the values of responses
            config: The configuration that the layers of the handlers declare for the plugin

        Returns:
            The JSON schema of each type, in the order of ``types``, and the definitions by name that they refer to as
            ``#/$defs/<name>``. A definition is a component with its name
        """
        return self.get_json_schemas(types, config)

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        try:
            is_custom_type = isinstance(msgspec.inspect.type_info(self.supported_type), msgspec.inspect.CustomType)
        except TypeError:
            is_custom_type = False
        if not is_custom_type:
            raise ImproperlyConfiguredException(
                f"{type(self).__name__} supports {self.supported_type!r}, which msgspec decodes and encodes without it"
            )
        return app_config


PluginProtocol = Union[
    CLIPlugin,
    InitPluginProtocol,
    OpenAPISchemaPlugin,
    ReceiveRoutePlugin,
    SerializationPlugin,
    DIPlugin,
]

PluginT = TypeVar("PluginT", bound=PluginProtocol)
ConfigurablePluginT = TypeVar("ConfigurablePluginT", bound="ConfigurablePlugin[Any]")


class PluginRegistry:
    __slots__ = {  # noqa: RUF023
        "init": "Plugins that implement InitPlugin",
        "openapi": "Plugins that implement OpenAPISchemaPlugin",
        "receive_route": "ReceiveRoutePlugin instances",
        "serialization": "Plugins that implement SerializationPlugin",
        "cli": "Plugins that implement CLIPlugin",
        "di": "DIPlugin instances",
        "_configurable": None,
        "_plugins_by_type": None,
        "_plugins": None,
        "_get_plugins_of_type": None,
    }

    def __init__(self, plugins: list[PluginProtocol]) -> None:
        self._plugins_by_type = {type(p): p for p in plugins}
        self._plugins = frozenset(plugins)
        self.init = tuple(p for p in plugins if isinstance(p, InitPluginProtocol))
        self.openapi = tuple(p for p in plugins if isinstance(p, OpenAPISchemaPlugin))
        self.receive_route = tuple(p for p in plugins if isinstance(p, ReceiveRoutePlugin))
        self.serialization = tuple(p for p in plugins if isinstance(p, SerializationPlugin))
        self.cli = tuple(p for p in plugins if isinstance(p, CLIPlugin))
        self.di = tuple(p for p in plugins if isinstance(p, DIPlugin))
        # performance: a configuration finds its plugins with one lookup, instead of a check of every plugin
        self._configurable: dict[type, tuple[ConfigurablePlugin[Any], ...]] = {}
        for plugin in plugins:
            if isinstance(plugin, ConfigurablePlugin):
                for cls in type(plugin).__mro__:
                    if issubclass(cls, ConfigurablePlugin):
                        self._configurable[cls] = (*self._configurable.get(cls, ()), plugin)

    def get_configurable(self, plugin_class: type[ConfigurablePluginT]) -> tuple[ConfigurablePluginT, ...]:
        """Return the registered plugins that are instances of ``plugin_class``, a class of configurable plugins."""
        return cast("tuple[ConfigurablePluginT, ...]", self._configurable.get(plugin_class, ()))

    def get(self, type_: type[PluginT] | str) -> PluginT:
        """Return the registered plugin of ``type_``.

        This should be used with subclasses of the plugin protocols.
        """
        if isinstance(type_, str):
            for plugin in self._plugins:
                _name = plugin.__class__.__name__
                _module = plugin.__class__.__module__
                _qualname = (
                    f"{_module}.{plugin.__class__.__qualname__}"
                    if _module is not None and _module != "__builtin__"
                    else plugin.__class__.__qualname__
                )
                if type_ in {_name, _qualname}:
                    return cast("PluginT", plugin)
            raise KeyError(f"No plugin of type {type_!r} registered")
        try:
            return cast("PluginT", self._plugins_by_type[type_])  # type: ignore[index]
        except KeyError as e:
            raise KeyError(f"No plugin of type {type_.__name__!r} registered") from e

    def __iter__(self) -> Iterator[PluginProtocol]:
        return iter(self._plugins)

    def __contains__(self, item: PluginProtocol) -> bool:
        return item in self._plugins
