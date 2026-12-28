# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import abc
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Generic, Literal, Protocol, Self, Union, cast, runtime_checkable

import msgspec
from typing_extensions import TypeVar

from litestar.exceptions import ImproperlyConfiguredException
from litestar.utils.predicates import is_class_and_subclass

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from inspect import Signature

    from click import Group

    from litestar._openapi.schema_generation import SchemaCreator
    from litestar.app import Litestar
    from litestar.config.app import AppConfig
    from litestar.dto import AbstractDTO
    from litestar.handlers import BaseRouteHandler
    from litestar.openapi.spec import Reference, Schema
    from litestar.routes import BaseRoute
    from litestar.typing import FieldDefinition

__all__ = (
    "CLIPlugin",
    "CheckFinding",
    "CheckPlugin",
    "ConfigurablePlugin",
    "DIPlugin",
    "InitPlugin",
    "InitPluginProtocol",
    "OpenAPISchemaPlugin",
    "PluginConfig",
    "PluginProtocol",
    "PluginRegistry",
    "ReceiveRoutePlugin",
    "SerializationPlugin",
    "TypePlugin",
)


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


@dataclass(frozen=True, kw_only=True)
class CheckFinding:
    """A problem found by a :class:`CheckPlugin`.

    .. versionadded:: 3.0.0
    """

    code: str
    """Identifier of the kind of problem. Starts with the name of the check, e.g. ``openapi.schema-error``."""
    message: str
    """Description of the problem. Does not name the route handler, which is shown separately."""
    level: Literal["error", "warning"]
    """``error`` for a certain problem, ``warning`` for one that may be a false positive."""
    route_handler: BaseRouteHandler | None = None
    """The route handler concerned. The finding is ignored if its ``opt["check_ignore"]`` contains :attr:`code`."""
    file: str | None = None
    """The file the problem is located in."""
    line: int | None = None
    """The line of :attr:`file` the problem is located at."""


class CheckPlugin(abc.ABC):
    """Add a check to the ``litestar check`` command.

    The docstring of :meth:`check` is the help text of the subcommand.

    .. versionadded:: 3.0.0
    """

    __slots__ = ()

    check_name: str
    """Name of the subcommand that runs the check, as in ``litestar check <check_name>``."""

    @abc.abstractmethod
    def check(self, app: Litestar) -> Iterable[CheckFinding]:
        """Return the problems found in ``app``."""
        raise NotImplementedError()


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
    CheckPlugin,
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
        "check": "CheckPlugin instances",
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
        self.check = tuple(p for p in plugins if isinstance(p, CheckPlugin))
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
