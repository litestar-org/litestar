from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import msgspec

from litestar._openapi.schema_generation.json_schema import TYPE_KEY
from litestar.exceptions import ImproperlyConfiguredException
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from litestar._openapi.schema_generation.schema import SchemaCreator

__all__ = ("generate_schemas",)

_COMPONENT_TYPES = (
    msgspec.inspect.StructType,
    msgspec.inspect.DataclassType,
    msgspec.inspect.TypedDictType,
    msgspec.inspect.NamedTupleType,
    msgspec.inspect.EnumType,
)


def _inspect(types: Sequence[Any]) -> dict[Any, bool]:
    """Return the classes that msgspec makes a component of, which are ``types`` and the classes in their fields, and
    for each whether it has a custom type.
    """
    found: dict[Any, bool] = {}
    # a class with the nodes to search, without those of the classes in it
    stack: list[tuple[Any, Any]] = [(None, msgspec.inspect.multi_type_info(types))]
    while stack:
        cls, node = stack.pop()
        if isinstance(node, tuple):
            stack.extend((cls, item) for item in node)
        elif isinstance(node, _COMPONENT_TYPES):
            if node.cls not in found:
                found[node.cls] = False
                stack.extend((node.cls, field.type) for field in getattr(node, "fields", ()))
        elif isinstance(node, msgspec.inspect.CustomType):
            found[cls] = True
        elif isinstance(node, msgspec.Struct):
            stack.extend((cls, getattr(node, name)) for name in node.__struct_fields__)
    found.pop(None, None)
    return found


def _has_custom_type_with_arguments(cls: Any, creator: "SchemaCreator") -> bool:
    """Return whether ``cls`` has a custom type with type arguments that Litestar documents, such as ``deque[int]`` or
    a generic class with a schema plugin. msgspec passes the class to its schema hook, without them.
    """
    hints = FieldDefinition.from_annotation(cls).get_type_hints(include_extras=True, resolve_generics=True)
    return any(
        _is_custom_type_with_arguments(FieldDefinition.from_annotation(hint), creator) for hint in hints.values()
    )


def _is_custom_type_with_arguments(field: FieldDefinition, creator: "SchemaCreator") -> bool:
    if any(_is_custom_type_with_arguments(inner, creator) for inner in field.inner_types):
        return True
    return bool(
        field.inner_types
        and (
            field.is_non_string_sequence
            or field.is_mapping
            or creator.get_plugin_for(field) is not None
            or creator.get_type_plugin_for(field) is not None
        )
        and isinstance(msgspec.inspect.type_info(field.annotation), msgspec.inspect.CustomType)
    )


def generate_schemas(
    types: Sequence[Any], creator: "SchemaCreator"
) -> dict[Any, tuple[dict[str, Any], Mapping[str, Any]]]:
    """Generate the JSON schemas of ``types`` and of the classes in them.

    Returns:
        For each class that msgspec documents: its schema, and the classes of the same call of msgspec by the value of
        a ``$ref`` to their schema.
    """
    try:
        classes = _inspect(types)
        # nested classes are requested as well, as that returns the reference to their schema
        refs, schemas = msgspec.json.schema_components(
            classes, schema_hook=lambda cls: {TYPE_KEY: cls}, ref_template="{name}"
        )
    except (TypeError, NameError, KeyError, RecursionError) as exc:
        # msgspec cannot document one of the classes, or two of them have the same module and name
        if len(types) > 1:
            return {cls: schema for type_ in types for cls, schema in generate_schemas([type_], creator).items()}
        if isinstance(exc, RecursionError):
            raise ImproperlyConfiguredException(f"Cannot document {types[0]!r}: {exc}") from exc
        return {}

    classes_by_ref = {ref["$ref"]: cls for cls, ref in zip(classes, refs, strict=True)}
    return {
        cls: (schemas[ref], classes_by_ref)
        for ref, cls in classes_by_ref.items()
        if not (classes[cls] and _has_custom_type_with_arguments(cls, creator))
    }
