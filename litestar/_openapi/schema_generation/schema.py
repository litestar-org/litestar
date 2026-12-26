# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import math
from collections import OrderedDict, defaultdict, deque
from collections.abc import Hashable, Iterable, Mapping, MutableMapping, MutableSequence, Sequence
from copy import copy
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, IPv6Address, IPv6Interface, IPv6Network
from pathlib import Path
from re import Pattern
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Self,
    cast,
    get_args,
)
from uuid import UUID

import msgspec

from litestar._openapi.datastructures import SchemaRegistry
from litestar._openapi.schema_generation.constrained_fields import (
    create_date_constrained_field_schema,
    create_numerical_constrained_field_schema,
    create_string_constrained_field_schema,
)
from litestar._openapi.schema_generation.utils import (
    _should_create_literal_schema,
    get_json_schema_formatted_examples,
    nullable_scalar,
)
from litestar.datastructures import SecretBytes, SecretString, UploadFile
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi.spec.enums import OpenAPIFormat, OpenAPIType
from litestar.openapi.spec.reference import Reference
from litestar.openapi.spec.schema import Schema, SchemaDataContainer
from litestar.params import BodyKwarg, KwargDefinition
from litestar.plugins import OpenAPISchemaPlugin
from litestar.serialization.msgspec_hooks import get_serializer
from litestar.types import Empty
from litestar.types.builtin_types import NoneType
from litestar.typing import FieldDefinition
from litestar.utils.helpers import get_name
from litestar.utils.predicates import (
    is_class_and_subclass,
    is_undefined_sentinel,
)
from litestar.utils.typing import (
    get_origin_or_inner_type,
    make_non_optional_union,
    unwrap_annotation,
    unwrap_new_type,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from litestar._openapi.datastructures import OpenAPIContext
    from litestar.openapi.spec import Example
    from litestar.plugins import PluginConfig, TypePlugin
    from litestar.plugins.base import SerializationMode
    from litestar.types import TypeDecodersSequence, TypeEncodersMap

KWARG_DEFINITION_ATTRIBUTE_TO_OPENAPI_PROPERTY_MAP: dict[str, str] = {
    "content_encoding": "content_encoding",
    "description": "description",
    "enum": "enum",
    "examples": "examples",
    "external_docs": "external_docs",
    "format": "format",
    "ge": "minimum",
    "gt": "exclusive_minimum",
    "le": "maximum",
    "lt": "exclusive_maximum",
    "max_items": "max_items",
    "max_length": "max_length",
    "min_items": "min_items",
    "min_length": "min_length",
    "multiple_of": "multiple_of",
    "pattern": "pattern",
    "title": "title",
    "read_only": "read_only",
}

TYPE_MAP: dict[type[Any] | None | Any, Schema] = {
    Decimal: Schema(type=OpenAPIType.STRING),
    defaultdict: Schema(type=OpenAPIType.OBJECT),
    deque: Schema(type=OpenAPIType.ARRAY),
    dict: Schema(type=OpenAPIType.OBJECT),
    frozenset: Schema(type=OpenAPIType.ARRAY),
    IPv4Address: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV4),
    IPv4Interface: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV4_CIDR),
    IPv4Network: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV4_CIDR),
    IPv6Address: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV6),
    IPv6Interface: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV6_CIDR),
    IPv6Network: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.IPV6_CIDR),
    Iterable: Schema(type=OpenAPIType.ARRAY),
    list: Schema(type=OpenAPIType.ARRAY),
    Mapping: Schema(type=OpenAPIType.OBJECT),
    MutableMapping: Schema(type=OpenAPIType.OBJECT),
    MutableSequence: Schema(type=OpenAPIType.ARRAY),
    None: Schema(type=OpenAPIType.NULL),
    NoneType: Schema(type=OpenAPIType.NULL),
    OrderedDict: Schema(type=OpenAPIType.OBJECT),
    Path: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.URI),
    Pattern: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.REGEX),
    SecretBytes: Schema(type=OpenAPIType.STRING),
    SecretString: Schema(type=OpenAPIType.STRING),
    Sequence: Schema(type=OpenAPIType.ARRAY),
    set: Schema(type=OpenAPIType.ARRAY),
    tuple: Schema(type=OpenAPIType.ARRAY),
    UUID: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.UUID),
    bool: Schema(type=OpenAPIType.BOOLEAN),
    bytearray: Schema(type=OpenAPIType.STRING),
    bytes: Schema(type=OpenAPIType.STRING),
    date: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.DATE),
    datetime: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.DATE_TIME),
    float: Schema(type=OpenAPIType.NUMBER),
    int: Schema(type=OpenAPIType.INTEGER),
    str: Schema(type=OpenAPIType.STRING),
    time: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.DURATION),
    timedelta: Schema(type=OpenAPIType.STRING, format=OpenAPIFormat.DURATION),
}


def _types_in_list(lst: list[Any]) -> list[OpenAPIType] | OpenAPIType:
    """Extract unique OpenAPITypes present in the values of a list.

    Args:
        lst: A list of values

    Returns:
        OpenAPIType in the given list. If more then one exists, return
        a list of OpenAPITypes.
    """
    schema_types: list[OpenAPIType] = []
    for item in lst:
        schema_type = TYPE_MAP[type(item)].type
        if isinstance(schema_type, OpenAPIType):
            schema_types.append(schema_type)
        else:
            raise RuntimeError("Unexpected type for schema item")  # pragma: no cover

    # Ensure our schema types are sorted alphabetically for any downstream usage sensitive to order changes.
    schema_types = sorted(set(schema_types))
    return schema_types[0] if len(schema_types) == 1 else schema_types


def _get_type_schema_name(field_definition: FieldDefinition) -> str:
    """Extract the schema name from a data container.

    Args:
        field_definition: A field definition instance.

    Returns:
        A string
    """

    if name := getattr(field_definition.annotation, "__schema_name__", None):
        return cast("str", name)

    name = get_name(field_definition.annotation)
    if field_definition.inner_types:
        inner_parts = ", ".join(_get_type_schema_name(t) for t in field_definition.inner_types)
        return f"{name}[{inner_parts}]"

    return name


def _iter_flat_literal_args(annotation: Any) -> Iterable[Any]:
    """Iterate over the flattened arguments of a Literal.

    Args:
        annotation: An Literal annotation.

    Yields:
        The flattened arguments of the Literal.
    """
    # Strip ``Annotated[...]`` (and similar wrappers) so we never iterate over
    # PEP 593 metadata as if it were a literal value. Reachable e.g. via
    # ``Optional[Annotated[Literal[...], Meta(...)]]`` because
    # ``make_non_optional_union`` preserves the ``Annotated`` wrapper.
    annotation, _, _ = unwrap_annotation(annotation)
    for arg in get_args(annotation):
        if get_origin_or_inner_type(arg) is Literal:
            yield from _iter_flat_literal_args(arg)
        else:
            yield arg.value if isinstance(arg, Enum) else arg


def create_literal_schema(annotation: Any, include_null: bool = False) -> Schema:
    """Create a schema instance for a Literal.

    Args:
        annotation: An Literal annotation.
        include_null: Whether to include null as a possible value.

    Returns:
        A schema instance.
    """
    args = list(_iter_flat_literal_args(annotation))
    if include_null and None not in args:
        args.append(None)
    schema = Schema(type=_types_in_list(args))
    if len(args) > 1:
        schema.enum = args
    else:
        schema.const = args[0]
    return schema


def create_schema_for_annotation(annotation: Any) -> Schema:
    """Get a schema from the type mapping - if possible.

    Args:
        annotation: A type annotation.

    Returns:
        A schema instance or None.
    """

    return copy(TYPE_MAP[annotation]) if annotation in TYPE_MAP else Schema()


class SchemaCreator:
    __slots__ = (
        "generate_examples",
        "handler_type_decoders",
        "handler_type_encoders",
        "plugin_configs_number",
        "plugins",
        "schema_mode",
        "schema_registry",
        "signature_namespace",
        "type_encoders",
        "type_plugins",
    )

    def __init__(
        self,
        generate_examples: bool = False,
        plugins: Iterable[OpenAPISchemaPlugin] | None = None,
        schema_registry: SchemaRegistry | None = None,
        signature_namespace: dict[str, Any] | None = None,
        schema_mode: SerializationMode = "decode",
        type_encoders: TypeEncodersMap | None = None,
        type_plugins: Sequence[TypePlugin[Any]] = (),
        plugin_configs_number: int = 0,
        handler_type_encoders: TypeEncodersMap | None = None,
        handler_type_decoders: TypeDecodersSequence | None = None,
    ) -> None:
        """Instantiate a SchemaCreator.

        Args:
            generate_examples: Whether to generate examples if none are given.
            plugins: A list of plugins.
            schema_registry: A SchemaRegistry instance.
            signature_namespace: Additional names for forward reference resolution.
            schema_mode: Whether schemas describe values the server decodes or values it encodes.
            type_encoders: The application's type encoders, which encode the OpenAPI document.
            type_plugins: The application's type plugins.
            plugin_configs_number: The number that ``schema_registry`` has for the plugin configurations of the route
                handler.
            handler_type_encoders: The type encoders of the route handler, used to encode generated examples.
            handler_type_decoders: The type decoders of the route handler. A generated request example that they do
                not decode is left out.
        """
        self.generate_examples = generate_examples
        self.plugins = plugins if plugins is not None else []
        self.schema_registry = schema_registry or SchemaRegistry()
        self.signature_namespace = signature_namespace or {}
        self.schema_mode: SerializationMode = schema_mode
        self.type_encoders = type_encoders
        self.type_plugins = type_plugins
        self.plugin_configs_number = plugin_configs_number
        self.handler_type_encoders = handler_type_encoders
        self.handler_type_decoders = handler_type_decoders

    @classmethod
    def from_openapi_context(
        cls,
        context: OpenAPIContext,
        plugin_configs: Sequence[PluginConfig] = (),
        **kwargs: Any,
    ) -> Self:
        kwargs.setdefault("generate_examples", context.openapi_config.create_examples)
        kwargs.setdefault("plugins", context.plugins)
        schema_registry = kwargs.setdefault("schema_registry", context.schema_registry)
        kwargs.setdefault("type_encoders", context.type_encoders)
        kwargs.setdefault("type_plugins", context.type_plugins)
        mode = kwargs.setdefault("schema_mode", "decode")
        kwargs["plugin_configs_number"] = schema_registry.get_plugin_configs_number(
            {
                plugin: config
                for config in plugin_configs
                for plugin in context.type_plugins
                if isinstance(plugin, config.plugin_class) and config.alters_schema(mode)
            }
        )
        return cls(**kwargs)

    @property
    def not_generating_examples(self) -> SchemaCreator:
        """Return a SchemaCreator with generate_examples set to False."""
        if not self.generate_examples:
            return self
        return self.replace(generate_examples=False)

    def replace(self, **changes: Any) -> Self:
        """Return a SchemaCreator sharing this one's registry, with ``changes`` applied."""
        return type(self)(**{**{slot: getattr(self, slot) for slot in SchemaCreator.__slots__}, **changes})

    def for_msgspec_class(self, field_definition: FieldDefinition, fallback: Callable[[], Schema]) -> Reference:
        """Return a reference to the schema that msgspec generates for ``field_definition``.

        Args:
            field_definition: The field definition of a class that msgspec validates.
            fallback: Returns the schema of the class, if msgspec cannot document it.
        """
        return self.schema_registry.get_msgspec_reference(field_definition, self, fallback=fallback)

    @staticmethod
    def plugin_supports_field(plugin: OpenAPISchemaPlugin, field: FieldDefinition) -> bool:
        if predicate := getattr(plugin, "is_plugin_supported_field", None):
            return predicate(field)  # type: ignore[no-any-return]
        return plugin.is_plugin_supported_type(field.annotation)

    def get_plugin_for(self, field_definition: FieldDefinition) -> OpenAPISchemaPlugin | None:
        return next(
            (plugin for plugin in self.plugins if self.plugin_supports_field(plugin, field_definition)),
            None,
        )

    def get_type_plugin_for(self, field_definition: FieldDefinition) -> TypePlugin[Any] | None:
        return next(
            (plugin for plugin in self.type_plugins if plugin.is_supported_type(field_definition.annotation)), None
        )

    def is_constrained_field(self, field_definition: FieldDefinition) -> bool:
        """Return if the field is constrained, taking into account constraints defined by plugins"""
        return (
            isinstance(field_definition.kwarg_definition, KwargDefinition)
            and field_definition.kwarg_definition.is_constrained
        ) or any(
            p.is_constrained_field(field_definition)
            for p in self.plugins
            if isinstance(p, OpenAPISchemaPlugin) and p.is_plugin_supported_field(field_definition)
        )

    def is_undefined(self, value: Any) -> bool:
        """Return if the field is undefined, taking into account undefined types defined by plugins"""
        return is_undefined_sentinel(value) or any(
            p.is_undefined_sentinel(value) for p in self.plugins if isinstance(p, OpenAPISchemaPlugin)
        )

    def for_field_definition(self, field_definition: FieldDefinition) -> Schema | Reference:
        """Create a Schema for a given FieldDefinition.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema instance.
        """

        result: Schema | Reference

        if field_definition.is_new_type:
            result = self.for_new_type(field_definition)
        elif field_definition.is_type_alias_type:
            result = self.for_type_alias_type(field_definition)
        elif plugin_for_annotation := self.get_plugin_for(field_definition):
            result = self.for_plugin(field_definition, plugin_for_annotation)
        elif (type_plugin := self.get_type_plugin_for(field_definition)) and (
            type_plugin_schema := self.schema_registry.get_type_plugin_schema(
                field_definition, type_plugin, self.schema_mode, self.plugin_configs_number
            )
        ):
            result = type_plugin_schema
        elif _should_create_literal_schema(field_definition):
            annotation = (
                make_non_optional_union(field_definition.annotation)
                if field_definition.is_optional
                else field_definition.annotation
            )
            result = create_literal_schema(
                annotation,
                include_null=field_definition.is_optional,
            )
        elif field_definition.is_subclass_of(UploadFile) or (
            # optional handler-level upload bodies keep their multipart schema; optionality
            # is expressed through `requestBody.required` instead of a `oneOf` with `null`
            field_definition.is_optional
            and isinstance(field_definition.kwarg_definition, BodyKwarg)
            and all(
                t.is_none_type or t.is_subclass_of(UploadFile) or t.has_inner_subclass_of(UploadFile)
                for t in field_definition.inner_types
            )
        ):
            result = self.for_upload_file(
                FieldDefinition.from_kwarg(
                    annotation=make_non_optional_union(field_definition.annotation),
                    name=field_definition.name,
                    default=field_definition.default,
                    kwarg_definition=field_definition.kwarg_definition,
                )
                if field_definition.is_optional
                else field_definition
            )
        elif field_definition.is_optional:
            result = self.for_optional_field(field_definition)
        elif field_definition.is_enum and not field_definition.is_union:
            result = self.for_enum_field(field_definition)
        elif field_definition.is_union:
            result = self.for_union_field(field_definition)
        elif field_definition.is_type_var:
            result = self.for_typevar()
        elif self.is_constrained_field(field_definition):
            result = self.for_constrained_field(field_definition)
        elif field_definition.inner_types and not field_definition.is_generic:
            # this case does not recurse for all base cases, so it needs to happen
            # after all non-concrete cases
            result = self.for_object_type(field_definition)
        else:
            result = create_schema_for_annotation(field_definition.annotation)

        # all uses of a component share it, so what a use declares is next to the reference
        schema = Schema() if isinstance(result, Reference) else result
        self._apply_use_site_metadata(field_definition, schema)
        self._apply_generated_examples(field_definition, schema)
        if isinstance(result, Reference) and schema != Schema():
            schema.all_of = [result]
            return schema
        return result

    def for_new_type(self, field_definition: FieldDefinition) -> Schema | Reference:
        return self.for_field_definition(
            FieldDefinition.from_kwarg(
                annotation=unwrap_new_type(field_definition.annotation),
                name=field_definition.name,
                default=field_definition.default,
                kwarg_definition=field_definition.kwarg_definition,
            )
        )

    def for_type_alias_type(self, field_definition: FieldDefinition) -> Schema | Reference:
        return self.for_field_definition(
            FieldDefinition.from_kwarg(
                annotation=field_definition.annotation.__value__,
                name=field_definition.name,
                default=field_definition.default,
                kwarg_definition=field_definition.kwarg_definition,
            )
        )

    @staticmethod
    def for_upload_file(field_definition: FieldDefinition) -> Schema:
        """Create schema for UploadFile.

        Args:
            field_definition: A field definition instance.

        Returns:
            A Schema instance.
        """

        property_key = "file"
        schema = Schema(
            type=OpenAPIType.STRING,
            content_media_type="application/octet-stream",
            format=OpenAPIFormat.BINARY,
        )

        # If the type is `dict[str, UploadFile]`, then it's the same as a `list[UploadFile]`
        # but we will internally convert that into a `dict[str, UploadFile]`.
        if field_definition.is_non_string_sequence or field_definition.is_mapping:
            property_key = "files"
            schema = Schema(type=OpenAPIType.ARRAY, items=schema)

        # If the uploadfile is annotated directly on the handler, then the
        # 'properties' needs to be created. Else, the 'properties' will be
        # created by the corresponding plugin.
        is_defined_on_handler = isinstance(field_definition.kwarg_definition, BodyKwarg)
        if is_defined_on_handler:
            return Schema(type=OpenAPIType.OBJECT, properties={property_key: schema})

        return schema

    @staticmethod
    def for_typevar() -> Schema:
        """Create a schema for a TypeVar.

        Returns:
            A schema instance.
        """

        return Schema(type=OpenAPIType.OBJECT)

    def for_optional_field(self, field_definition: FieldDefinition) -> Schema:
        """Create a Schema for an optional FieldDefinition.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema instance.
        """
        non_optional = FieldDefinition.from_kwarg(
            annotation=make_non_optional_union(field_definition.annotation),
            name=field_definition.name,
            default=field_definition.default,
        )
        schema_or_reference = self.for_field_definition(non_optional)
        if (
            # without metadata of its own, a component only has the default and the generated examples of the
            # optional, which gets them as well
            non_optional.kwarg_definition is None
            and isinstance(schema_or_reference, Schema)
            and schema_or_reference.all_of
            and len(schema_or_reference.all_of) == 1
            and isinstance(inner := schema_or_reference.all_of[0], Reference)
        ):
            schema_or_reference = inner
        if schema_or_reference == Schema():
            return Schema()
        # nullable scalars are expressed as 'type: [X, null]' rather than 'oneOf: [X, null]',
        # which tooling handles better (e.g. Swagger UI file inputs). refs, unions, enums and
        # const cannot preserve their semantics in a type array; structured types could, but
        # downstream tooling support is weak, so both keep the oneOf encoding.
        if (nullable := nullable_scalar(schema_or_reference)) is not None:
            return nullable

        if isinstance(schema_or_reference, Schema) and isinstance(schema_or_reference.one_of, list):
            result = schema_or_reference.one_of
        else:
            result = [schema_or_reference]

        return Schema(one_of=[*result, Schema(type=OpenAPIType.NULL)])

    def for_union_field(self, field_definition: FieldDefinition) -> Schema:
        """Create a Schema for a union FieldDefinition.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema instance.
        """
        inner_types = (f for f in (field_definition.inner_types or []) if not self.is_undefined(f.annotation))
        values = list(map(self.for_field_definition, inner_types))
        return Schema(one_of=values)

    def for_object_type(self, field_definition: FieldDefinition) -> Schema:
        """Create schema for object types (dict, Mapping, list, Sequence etc.) types.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema instance.
        """
        if field_definition.has_inner_subclass_of(UploadFile):
            return self.for_upload_file(field_definition)

        if field_definition.is_mapping:
            return Schema(
                type=OpenAPIType.OBJECT,
                additional_properties=(
                    self.for_field_definition(field_definition.inner_types[1])
                    if field_definition.inner_types and len(field_definition.inner_types) == 2
                    else None
                ),
            )

        if field_definition.is_non_string_sequence or field_definition.is_non_string_iterable:
            # filters out ellipsis from tuple[int, ...] type annotations
            inner_types = tuple(f for f in field_definition.inner_types if f.annotation is not Ellipsis)

            # Handle tuple elements using prefixItems
            if (field_definition.origin is tuple) and inner_types == field_definition.inner_types:
                return Schema(
                    type=OpenAPIType.ARRAY,
                    prefix_items=[self.for_field_definition(f) for f in inner_types],
                )

            # Handle other sequence types normally
            items = list(map(self.for_field_definition, inner_types))

            return Schema(
                type=OpenAPIType.ARRAY,
                items=Schema(one_of=items) if len(items) > 1 else items[0],
            )

        raise ImproperlyConfiguredException(  # pragma: no cover
            f"Parameter '{field_definition.name}' with type '{field_definition.annotation}' could not be mapped to an Open API type. "
            f"This can occur if a user-defined generic type is resolved as a parameter. If '{field_definition.name}' should "
            "not be documented as a parameter, annotate it using the `Dependency` function, e.g., "
            f"`{field_definition.name}: ... = Dependency(...)`."
        )

    def for_plugin(self, field_definition: FieldDefinition, plugin: OpenAPISchemaPlugin) -> Schema | Reference:
        """Create a schema using a plugin.

        Args:
            field_definition: A signature field instance.
            plugin: A plugin for the field type.

        Returns:
            A schema instance.
        """
        if (
            ref := self.schema_registry.get_reference_for_field_definition(
                field_definition, self.schema_mode, self.plugin_configs_number
            )
        ) is not None:
            return ref

        schema = plugin.to_openapi_schema(field_definition=field_definition, schema_creator=self)
        if isinstance(schema, SchemaDataContainer):  # pragma: no cover
            return self.for_field_definition(
                FieldDefinition.from_kwarg(
                    annotation=schema.data_container,
                    name=field_definition.name,
                    default=field_definition.default,
                    extra=field_definition.extra,
                    kwarg_definition=field_definition.kwarg_definition,
                )
            )
        if isinstance(schema, Schema):
            return (
                self.schema_registry.get_reference_for_schema(
                    field_definition, schema, self.schema_mode, self.plugin_configs_number
                )
                or schema
            )
        return schema

    def for_constrained_field(self, field: FieldDefinition) -> Schema:
        """Create Schema for Pydantic Constrained fields (created using constr(), conint() and so forth, or by subclassing
        Constrained*)

        Args:
            field: A signature field instance.

        Returns:
            A schema instance.
        """
        kwarg_definition = cast("KwargDefinition", field.kwarg_definition)
        if any(is_class_and_subclass(field.annotation, t) for t in (int, float, Decimal)):
            return create_numerical_constrained_field_schema(field.annotation, kwarg_definition)
        if any(is_class_and_subclass(field.annotation, t) for t in (str, bytes)):
            return create_string_constrained_field_schema(field.annotation, kwarg_definition)
        if any(is_class_and_subclass(field.annotation, t) for t in (date, datetime)):
            return create_date_constrained_field_schema(field.annotation, kwarg_definition)
        if field.is_non_string_iterable and not field.is_mapping:
            return self.for_collection_constrained_field(field)
        # any other type gets the schema it has without constraints
        if field.inner_types and not field.is_generic:
            return self.for_object_type(field)
        return create_schema_for_annotation(field.annotation)

    def for_collection_constrained_field(self, field_definition: FieldDefinition) -> Schema:
        """Create Schema from Constrained List/Set field.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema instance.
        """
        schema = Schema(type=OpenAPIType.ARRAY)
        kwarg_definition = cast("KwargDefinition", field_definition.kwarg_definition)
        if kwarg_definition.min_items:
            schema.min_items = kwarg_definition.min_items
        if kwarg_definition.max_items:
            schema.max_items = kwarg_definition.max_items
        if any(is_class_and_subclass(field_definition.annotation, t) for t in (set, frozenset)):
            schema.unique_items = True

        item_creator = self.not_generating_examples
        if field_definition.inner_types:
            items = list(map(item_creator.for_field_definition, field_definition.inner_types))
            schema.items = Schema(one_of=items) if len(items) > 1 else items[0]
        # INFO: Removed because it was only for pydantic constrained collections
        return schema

    def for_enum_field(
        self,
        field_definition: FieldDefinition,
    ) -> Schema | Reference:
        """Create a schema instance for an enum.

        Args:
            field_definition: A signature field instance.

        Returns:
            A schema or reference instance.
        """
        enum_type: None | OpenAPIType | list[OpenAPIType] = None
        if issubclass(field_definition.annotation, Enum):  # pragma: no branch
            # This method is only called for enums, so this branch is always executed
            if issubclass(field_definition.annotation, str):  # StrEnum
                enum_type = OpenAPIType.STRING
            elif issubclass(field_definition.annotation, int):  # IntEnum
                enum_type = OpenAPIType.INTEGER

        enum_values: list[Any] = [v.value for v in field_definition.annotation]
        if enum_type is None:
            enum_type = _types_in_list(enum_values)

        schema = self.schema_registry.get_schema_for_field_definition(
            field_definition, self.schema_mode, self.plugin_configs_number
        )
        schema.type = enum_type
        schema.enum = enum_values
        schema.title = get_name(field_definition.annotation)
        schema.description = field_definition.annotation.__doc__

        return (
            self.schema_registry.get_reference_for_field_definition(
                field_definition, self.schema_mode, self.plugin_configs_number
            )
            or schema
        )

    def _apply_kwarg_definition_metadata(self, field: FieldDefinition, schema: Schema) -> None:
        if field.kwarg_definition:
            for kwarg_definition_key, schema_key in KWARG_DEFINITION_ATTRIBUTE_TO_OPENAPI_PROPERTY_MAP.items():
                if (value := getattr(field.kwarg_definition, kwarg_definition_key, Empty)) and (
                    not isinstance(value, Hashable) or not self.is_undefined(value)
                ):
                    if schema_key == "examples":
                        value = get_json_schema_formatted_examples(cast("list[Example]", value))

                    # we only want to transfer values from the `KwargDefinition` to `Schema` if the schema object
                    # doesn't already have a value for that property. For example, if a field is a constrained date,
                    # by this point, we have already set the `exclusive_minimum` and/or `exclusive_maximum` fields
                    # to floating point timestamp values on the schema object. However, the original `date` objects
                    # that define those constraints on `KwargDefinition` are still `date` objects. We don't want to
                    # overwrite them here.
                    if getattr(schema, schema_key, None) is None:
                        setattr(schema, schema_key, value)

    def _apply_use_site_metadata(self, field: FieldDefinition, schema: Schema) -> None:
        if field.kwarg_definition and field.is_const and field.has_default and schema.const is None:
            schema.const = field.default

        self._apply_kwarg_definition_metadata(field, schema)

        if isinstance(field.kwarg_definition, KwargDefinition) and (extra := field.kwarg_definition.schema_extra):
            field_aliases = schema.field_aliases()
            for schema_key, value in extra.items():
                schema_key = field_aliases.get(schema_key, schema_key)
                if not hasattr(schema, schema_key):
                    raise ValueError(
                        f"`schema_extra` declares key `{schema_key}` which does not exist in `Schema` object"
                    )
                setattr(schema, schema_key, value)

        if schema.default is None and field.default is not Empty and self._is_encodable(field.default):
            schema.default = field.default

    def _is_encodable(self, value: Any) -> bool:
        """Return whether the application can encode ``value``, a default, in its OpenAPI document"""
        if value is None or type(value) in (str, int, bool):
            return True
        if type(value) is float:
            return math.isfinite(value)
        try:
            msgspec.json.encode(value, enc_hook=get_serializer(self.type_encoders))
        except (TypeError, ValueError, msgspec.MsgspecError):
            return False
        return True

    def _apply_generated_examples(self, field: FieldDefinition, schema: Schema) -> None:
        if not schema.examples and self.generate_examples:
            from litestar._openapi.schema_generation.examples import create_examples_for_field, encode_examples

            examples = encode_examples(
                create_examples_for_field(field),
                field,
                self.schema_mode,
                self.type_plugins,
                self.handler_type_encoders,
                self.handler_type_decoders,
            )
            schema.examples = get_json_schema_formatted_examples(examples) or None

    def create_component_schema(
        self,
        type_: FieldDefinition,
        /,
        required: list[str],
        property_fields: Mapping[str, FieldDefinition],
        openapi_type: OpenAPIType = OpenAPIType.OBJECT,
        title: str | None = None,
        examples: list[Any] | None = None,
    ) -> Schema:
        """Create a schema for the components/schemas section of the OpenAPI spec.

        These are schemas that can be referenced by other schemas in the document, including self references.

        To support self referencing schemas, the schema is added to the registry before schemas for its properties
        are created. This allows the schema to be referenced by its properties.

        Args:
            type_: ``FieldDefinition`` instance of the type to create a schema for.
            required: A list of required fields.
            property_fields: Mapping of name to ``FieldDefinition`` instances for the properties of the schema.
            openapi_type: The OpenAPI type, defaults to ``OpenAPIType.OBJECT``.
            title: The schema title, generated if not provided.
            examples: A mapping of example names to ``Example`` instances, not required.

        Returns:
            A schema instance.
        """
        schema = self.schema_registry.get_schema_for_field_definition(
            type_, self.schema_mode, self.plugin_configs_number
        )
        schema.title = title or _get_type_schema_name(type_)
        if qualifier := self.schema_registry.get_qualifier(type_):
            schema.title = f"{qualifier.rpartition('.')[2]}_{schema.title}"
        schema.required = required
        schema.type = openapi_type
        # generated examples would differ between the schema for requests and the one for responses. A use of the
        # component has an example of the whole value
        creator = self.replace(generate_examples=False)
        schema.properties = {k: creator.for_field_definition(v) for k, v in property_fields.items()}
        schema.examples = examples
        return schema
