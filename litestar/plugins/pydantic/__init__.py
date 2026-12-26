from __future__ import annotations

import inspect
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from inspect import Signature
from typing import TYPE_CHECKING, Annotated, Any, cast

import pydantic
from pydantic import networks
from pydantic_core import PydanticUndefined

from litestar._request_parameters.validation import ExtendedMsgSpecValidationError
from litestar.di import NamedDependency
from litestar.exceptions import ImproperlyConfiguredException
from litestar.plugins import DIPlugin, PluginConfig, TypePlugin
from litestar.plugins.pydantic.dto import PydanticDTO
from litestar.plugins.pydantic.upload_file import PydanticUploadFile
from litestar.plugins.pydantic.utils import is_pydantic_model_class
from litestar.typing import FieldDefinition
from litestar.utils import is_class_and_subclass

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic.json_schema import JsonSchemaMode

    from litestar.config.app import AppConfig
    from litestar.plugins import SerializationMode
    from litestar.plugins.pydantic.types import PydanticV2FieldsListType

__all__ = (
    "PydanticConfig",
    "PydanticDIPlugin",
    "PydanticDTO",
    "PydanticInitPlugin",
    "PydanticPlugin",
    "PydanticSchemaPlugin",
    "PydanticUploadFile",
)

_supported_types: tuple[Any, ...] = (
    pydantic.BaseModel,
    pydantic.SecretStr,
    pydantic.SecretBytes,
    pydantic.ByteSize,
    pydantic.EmailStr,
    pydantic.IPvAnyAddress,
    pydantic.IPvAnyInterface,
    pydantic.IPvAnyNetwork,
    pydantic.Json,
    pydantic.NameEmail,
    pydantic.AnyUrl,
    pydantic.PastDate,
    pydantic.FutureDate,
    pydantic.PastDatetime,
    pydantic.FutureDatetime,
    pydantic.AwareDatetime,
    pydantic.NaiveDatetime,
    *(url for url in (networks.HttpUrl, networks.AnyHttpUrl) if isinstance(url, type)),
)

_MINIMUM_PYDANTIC_VERSION = (2, 11)
_JSON_SCHEMA_MODES: dict[SerializationMode, JsonSchemaMode] = {"decode": "validation", "encode": "serialization"}


def _create_type_encoders() -> dict[Any, Callable[[Any], Any]]:
    """Return the encoders of the pydantic types that are no models"""
    encoders: dict[Any, Callable[[Any], Any]] = {
        pydantic.EmailStr: str,
        pydantic.NameEmail: str,
        pydantic.ByteSize: lambda val: val.real,
        pydantic.types.SecretStr: lambda val: "**********" if val else "",
        pydantic.types.SecretBytes: lambda val: "**********" if val else "",
        pydantic.AnyUrl: str,
    }
    with suppress(ImportError):
        from pydantic_extra_types import color

        encoders[color.Color] = str
    return encoders


class PydanticPlugin(TypePlugin["PydanticConfig"], DIPlugin):
    """A plugin that provides Pydantic integration."""

    supported_type = pydantic.BaseModel

    def __init__(
        self,
        exclude: PydanticV2FieldsListType | None = None,
        exclude_defaults: bool = False,
        exclude_none: bool = False,
        exclude_unset: bool = False,
        include: PydanticV2FieldsListType | None = None,
        prefer_alias: bool = False,
        validate_strict: bool = False,
        round_trip: bool = False,
    ) -> None:
        """Pydantic Plugin to support serialization / validation of Pydantic types / models.

        The options are those of a :class:`PydanticConfig` on the application layer, where ``prefer_alias`` is its
        ``by_alias``.

        :param exclude: Fields to exclude during serialization
        :param exclude_defaults: Fields to exclude during serialization when they are set to their default value
        :param exclude_none: Fields to exclude during serialization when they are set to ``None``
        :param exclude_unset: Fields to exclude during serialization when they arenot set
        :param include: Fields to exclude during serialization
        :param prefer_alias: Use the ``by_alias=True`` flag when dumping models
        :param validate_strict: Use ``strict=True`` when calling ``.model_validate`` on Pydantic 2.x models
        :param round_trip: use ``round_trip=True`` when calling ``.model_dump``
          and ``.model_dump_json`` on Pydantic 2.x models
        """
        self._config = PydanticConfig(
            by_alias=prefer_alias,
            exclude=exclude,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            exclude_unset=exclude_unset,
            include=include,
            round_trip=round_trip,
            validate_strict=validate_strict,
        )

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        for plugin in app_config.plugins:
            if isinstance(plugin, PydanticPlugin) and plugin._config != self._config:
                raise ImproperlyConfiguredException(
                    f"The pydantic plugins of an application must have the same options: {type(self).__name__} has "
                    f"{self._config!r} and {type(plugin).__name__} has {plugin._config!r}"
                )
        if self._config != PydanticConfig():
            app_config.plugin_configs = [self._config, *(app_config.plugin_configs or ())]
        app_config.type_encoders = {**_create_type_encoders(), **(app_config.type_encoders or {})}
        if app_config.upload_file_class is None:
            app_config.upload_file_class = PydanticUploadFile
        return super().on_app_init(app_config)

    def is_supported_type(self, type_: Any) -> bool:
        return isinstance(type_, _supported_types) or is_class_and_subclass(type_, _supported_types)

    def decode(self, type_: Any, value: Any, config: PydanticConfig | None) -> Any:
        if not is_pydantic_model_class(type_):
            # a pydantic type that is no model is only validated as the field of a model
            raise TypeError(f"Unsupported type: {type(value)!r}")
        try:
            return type_.model_validate(value, strict=(config or self._config).validate_strict)
        except pydantic.ValidationError as e:
            hide_input = type_.model_config.get("hide_input_in_errors", False)
            raise ExtendedMsgSpecValidationError(
                errors=cast("list[dict[str, Any]]", e.errors(include_input=not hide_input))
            ) from e

    def encode(self, value: pydantic.BaseModel, config: PydanticConfig | None) -> Any:
        config = config or self._config
        return value.model_dump(
            by_alias=config.by_alias,
            exclude=config.exclude,
            exclude_defaults=config.exclude_defaults,
            exclude_none=config.exclude_none,
            exclude_unset=config.exclude_unset,
            include=config.include,
            mode="json",
            round_trip=config.round_trip,
        )

    def encode_schema_value_for_mode(
        self, value: pydantic.BaseModel, mode: SerializationMode, config: PydanticConfig | None
    ) -> Any:
        if mode == "decode":
            by_alias = type(value).model_config.get("validate_by_alias", True)
            return value.model_dump(by_alias=by_alias, mode="json", round_trip=True)
        return self.encode(value, config)

    def get_json_schema_for_mode(
        self, type_: Any, mode: SerializationMode, config: PydanticConfig | None
    ) -> dict[str, Any] | None:
        # _json_schema is cached, and its return value might be modified, so we copy it
        return None if is_pydantic_model_class(type_) else deepcopy(_json_schema(type_, _JSON_SCHEMA_MODES[mode]))

    def get_json_schemas_for_mode(
        self, types: Sequence[Any], mode: SerializationMode, config: PydanticConfig | None
    ) -> tuple[Sequence[dict[str, Any]], Mapping[str, dict[str, Any]]]:
        from litestar.plugins.pydantic.plugins._json_schema import generate

        if not _is_supported_pydantic_version(pydantic.VERSION):
            raise ImproperlyConfiguredException(
                "Documenting pydantic models requires pydantic 2.11 or later, but pydantic "
                f"{pydantic.VERSION} is installed"
            )
        return generate(types, _JSON_SCHEMA_MODES[mode], by_alias=bool(config and config.by_alias))

    def has_typed_init(self, type_: Any) -> bool:
        return is_pydantic_model_class(type_)

    def get_typed_init(self, type_: Any) -> tuple[Signature, dict[str, Any]]:
        model_fields = dict(type_.model_fields)
        type_hints = {
            field_name: _maybe_wrap_in_named_dependency(_resolve_field_annotation(field_info))
            for field_name, field_info in model_fields.items()
        }
        parameters = [
            inspect.Parameter(
                name=field_name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                annotation=type_hints[field_name],
                default=inspect.Parameter.empty if field_info.default is PydanticUndefined else field_info.default,
            )
            for field_name, field_info in model_fields.items()
        ]
        return Signature(parameters), type_hints


@dataclass(frozen=True)
class PydanticConfig(PluginConfig):
    """The options of :class:`PydanticPlugin` for a layer.

    .. versionadded:: 3.0
    """

    plugin_class = PydanticPlugin

    by_alias: bool = False
    """Use the ``by_alias=True`` flag when dumping models, and their aliases in the schemas of responses"""
    exclude: PydanticV2FieldsListType | None = None
    """Fields to exclude during serialization"""
    exclude_defaults: bool = False
    """Fields to exclude during serialization when they are set to their default value"""
    exclude_none: bool = False
    """Fields to exclude during serialization when they are set to ``None``"""
    exclude_unset: bool = False
    """Fields to exclude during serialization when they are not set"""
    include: PydanticV2FieldsListType | None = None
    """Fields to include during serialization"""
    round_trip: bool = False
    """Use ``round_trip=True`` when calling ``.model_dump``"""
    validate_strict: bool = False
    """Use ``strict=True`` when calling ``.model_validate``"""

    def alters_schema(self, mode: SerializationMode) -> bool:
        return self.by_alias and mode == "encode"


@cache
def _is_supported_pydantic_version(version: str) -> bool:
    major, minor, *_ = version.split(".")
    return (int(major), int(minor)) >= _MINIMUM_PYDANTIC_VERSION


@cache
def _json_schema(annotation: Any, mode: JsonSchemaMode) -> dict[str, Any]:
    try:
        return pydantic.TypeAdapter(annotation).json_schema(mode=mode)
    except pydantic.PydanticUserError as exc:
        raise ImproperlyConfiguredException(f"Cannot document {annotation!r}: {exc.message}") from exc


def _resolve_field_annotation(field_info: Any) -> Any:
    # model_fields[name] is FieldInfo with `.annotation` (base type) and `.metadata` list
    annotation = getattr(field_info, "annotation", None)
    metadata = getattr(field_info, "metadata", None) or []
    if annotation is None:
        return Any
    if metadata:
        return Annotated[(annotation, *metadata)]
    return annotation


def _maybe_wrap_in_named_dependency(ann: Any) -> Any:
    if not FieldDefinition.from_annotation(ann).is_marker_field:
        return cast("Any", NamedDependency)[ann]
    return ann


# the deprecated plugins are subclasses of the plugin
from litestar.plugins.pydantic.plugins.di import PydanticDIPlugin  # noqa: E402
from litestar.plugins.pydantic.plugins.init import PydanticInitPlugin  # noqa: E402
from litestar.plugins.pydantic.plugins.schema import PydanticSchemaPlugin  # noqa: E402
