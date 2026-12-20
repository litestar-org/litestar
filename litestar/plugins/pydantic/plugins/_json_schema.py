import warnings
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import TYPE_CHECKING, Any

import pydantic
from pydantic.json_schema import GenerateJsonSchema

from litestar._openapi.schema_generation.library import TYPE_KEY, Definition, Library, SchemaMode
from litestar.dto.field import DTO_FIELD_META_KEY
from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.plugins.pydantic import _model_dump
from litestar.plugins.pydantic.plugins.init import PydanticInitPlugin
from litestar.plugins.pydantic.utils import is_pydantic_model_instance

if TYPE_CHECKING:
    from litestar._openapi.schema_generation.schema import SchemaCreator

__all__ = ("PYDANTIC",)

_CORE_SCHEMA_KEY = "x-litestar-core-schema"


class _GenerateJsonSchema(GenerateJsonSchema):
    def generate_inner(self, schema: Any) -> dict[str, Any]:
        """Generate the schema. If it becomes a definition, that gets the class it is for, and the reference of
        ``schema``.
        """
        result = super().generate_inner(schema)
        if ref := schema.get("ref"):
            inner = schema
            # the class of a model with a validator or serializer is one level further in
            while "cls" not in inner and "ref" not in inner.get("schema", {"ref": None}):
                inner = inner["schema"]
            cls = inner.get("cls") or (inner["function"] if inner["type"] == "call" else None)
            if (definition := self.definitions.get(self.get_cache_defs_ref_schema(ref)[0])) is not None:
                definition[_CORE_SCHEMA_KEY] = (cls, ref)
        return result

    def is_instance_schema(self, schema: Any) -> dict[str, Any]:
        # Litestar documents a class that Pydantic only checks with 'isinstance'. Not as '$ref', which Pydantic looks up
        # in its own definitions.
        return {TYPE_KEY: schema["cls"]}

    def field_title_should_be_set(self, schema: Any) -> bool:
        # the schema of Litestar has a title, or is a reference
        return schema["type"] != "is-instance" and super().field_title_should_be_set(schema)

    def default_schema(self, schema: Any) -> dict[str, Any]:
        try:
            return super().default_schema(schema)
        except UnicodeDecodeError:
            # Pydantic before 2.14 raises for a default of bytes that are not text, instead of leaving it out
            self.emit_warning(
                "non-serializable-default",
                f"Default value {schema.get('default')} is not JSON serializable; excluding default from JSON schema",
            )
            return self.generate_inner(schema["schema"])

    def handle_invalid_for_json_schema(self, schema: Any, error_info: str) -> dict[str, Any]:
        warnings.warn(
            f"Pydantic cannot generate a JSON schema for {error_info}, so it is documented as any value",
            category=LitestarWarning,
            stacklevel=1,
        )
        return {}


def _generate(types: Sequence[Any], mode: SchemaMode, prefer_alias: bool) -> tuple[dict[Any, str], dict[str, Any]]:
    """Return the reference to the schema of each type, and the definitions by reference"""
    # Pydantic decides which names a request has: the aliases before 2.14, since then what the model validates by
    by_alias: dict[str, Any] = {"by_alias": prefer_alias} if mode == "serialization" else {}
    try:
        schemas, result = pydantic.TypeAdapter.json_schemas(
            [(type_, mode, pydantic.TypeAdapter(type_)) for type_ in types],
            **by_alias,
            ref_template="{model}",
            schema_generator=_GenerateJsonSchema,
        )
    except (pydantic.PydanticUserError, KeyError) as exc:
        if len(types) > 1:
            # the error does not say which model it is about
            for type_ in types:
                _generate([type_], mode, prefer_alias)
        reason = exc.message if isinstance(exc, pydantic.PydanticUserError) else f"the reference {exc} has no target"
        raise ImproperlyConfiguredException(f"Cannot document {types[0]!r}: {reason}") from exc
    return {type_: schema["$ref"] for (type_, _), schema in schemas.items()}, result.get("$defs", {})


def _input_value(model: pydantic.BaseModel) -> Any:
    for by_alias in (True, False):
        value = _model_dump(model, by_alias=by_alias, round_trip=True)
        try:
            accepted = type(model).model_validate(value, strict=False)
        except ValueError:
            continue
        if _model_dump(accepted, by_alias=by_alias, round_trip=True) == value:
            return value
    raise ValueError(f"No JSON dump of {model!r} passes validation")


class _Pydantic(Library):
    name = "pydantic"

    def generate(self, types: Sequence[Any], creator: "SchemaCreator") -> Mapping[Any, Definition]:
        prefer_alias = next(
            (plugin.prefer_alias for plugin in creator.init_plugins if isinstance(plugin, PydanticInitPlugin)), False
        )
        refs, schemas = _generate(types, creator.schema_mode, prefer_alias)
        definitions: dict[str, Definition] = {}
        for name, schema in schemas.items():
            cls, core_ref = schema.pop(_CORE_SCHEMA_KEY)
            for property_schema in schema.get("properties", {}).values():
                property_schema.pop(DTO_FIELD_META_KEY, None)
            # a model is documented by its schema plugin and an enum by Litestar, as on their own
            is_documented_alone = isinstance(cls, type) and issubclass(cls, (pydantic.BaseModel, Enum))
            definitions[name] = Definition(cls, schema, definitions, None if is_documented_alone else name, core_ref)
        generated = {definition.type: definition for definition in definitions.values() if definition.name is None}
        return {**generated, **{type_: definitions[ref] for type_, ref in refs.items()}}

    def to_input_example(self, value: Any) -> Any:
        if is_pydantic_model_instance(value):
            return _input_value(value)
        return super().to_input_example(value)


PYDANTIC = _Pydantic()
