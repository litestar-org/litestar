from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Literal

import msgspec
from msgspec import Struct

from litestar.plugins import OpenAPISchemaPlugin
from litestar.plugins.core._msgspec import kwarg_definition_from_field
from litestar.types.empty import Empty
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from litestar._openapi.schema_generation import SchemaCreator
    from litestar.openapi.spec import Reference, Schema


class StructSchemaPlugin(OpenAPISchemaPlugin):
    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return not field_definition.is_union and field_definition.is_subclass_of(Struct)

    @staticmethod
    def _is_field_required(field: msgspec.inspect.Field) -> bool:
        return field.required or field.default_factory is Empty

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        # the transfer models of a DTO are documented by Litestar, with the titles, descriptions and examples of the model
        if hasattr(field_definition.annotation, "__schema_group__"):
            return self._own_schema(field_definition, schema_creator)
        return schema_creator.for_msgspec_class(
            field_definition, partial(self._own_schema, field_definition, schema_creator)
        )

    def _own_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        type_hints = field_definition.get_type_hints(
            include_extras=True, resolve_generics=True, namespace=schema_creator.signature_namespace
        )
        struct_info: msgspec.inspect.StructType = msgspec.inspect.type_info(field_definition.type_)  # type: ignore[assignment]
        struct_fields = struct_info.fields

        property_fields = {}
        for field in struct_fields:
            field_definition_kwargs = {}
            if kwarg_definition := kwarg_definition_from_field(field)[0]:
                field_definition_kwargs["kwarg_definition"] = kwarg_definition

            property_fields[field.encode_name] = FieldDefinition.from_annotation(
                annotation=type_hints[field.name],
                name=field.encode_name,
                default=field.default if field.default not in {msgspec.NODEFAULT, msgspec.UNSET} else Empty,
                **field_definition_kwargs,
            )

        required = [field.encode_name for field in struct_fields if self._is_field_required(field=field)]

        # Support tagged unions: https://msgspec.dev/structs#tagged-unions
        # These structs contain a tag_field and a tag. Since these fields are added
        # dynamically, they are not present within the regular struct fields and don't
        # have any type annotation associated with them, so we create a FieldDefinition
        # manually
        if struct_info.tag_field:
            # using a Literal here will set these as a const in the schema
            property_fields[struct_info.tag_field] = FieldDefinition.from_annotation(Literal[struct_info.tag])
            required.append(struct_info.tag_field)

        schema = schema_creator.create_component_schema(
            field_definition,
            required=sorted(required),
            property_fields=property_fields,
        )
        if struct_info.forbid_unknown_fields and not struct_info.array_like:
            schema.additional_properties = False
        return schema
