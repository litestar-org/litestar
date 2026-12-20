from collections.abc import Mapping, Sequence
from enum import Enum
from typing import TYPE_CHECKING, Any

import msgspec

from litestar._openapi.schema_generation.library import TYPE_KEY, Definition, Library
from litestar.exceptions import ImproperlyConfiguredException
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from litestar._openapi.schema_generation.schema import SchemaCreator

__all__ = ("MSGSPEC",)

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
        and (field.is_non_string_sequence or field.is_mapping or creator.get_plugin_for(field) is not None)
        and isinstance(msgspec.inspect.type_info(field.annotation), msgspec.inspect.CustomType)
    )


class _Msgspec(Library):
    name = "msgspec"

    def generate(self, types: Sequence[Any], creator: "SchemaCreator") -> Mapping[Any, Definition]:
        try:
            classes = _inspect(types)
            # nested classes are requested as well, as that returns the reference to their schema
            refs, schemas = msgspec.json.schema_components(
                classes, schema_hook=lambda cls: {TYPE_KEY: cls}, ref_template="{name}"
            )
        except (TypeError, NameError, KeyError, RecursionError) as exc:
            # msgspec cannot document one of the classes, or two of them have the same module and name
            if len(types) > 1:
                return {
                    cls: definition for type_ in types for cls, definition in self.generate([type_], creator).items()
                }
            if isinstance(exc, RecursionError):
                raise ImproperlyConfiguredException(f"Cannot document {types[0]!r}: {exc}") from exc
            return {}

        definitions: dict[str, Definition] = {}
        generated: dict[Any, Definition] = {}
        for (cls, has_custom_type), ref in zip(classes.items(), refs, strict=True):
            name = ref["$ref"]
            is_documented_alone = (isinstance(cls, type) and issubclass(cls, Enum)) or (
                creator.get_plugin_for(FieldDefinition.from_annotation(cls)) is not None
            )
            definitions[name] = Definition(cls, schemas[name], definitions, None if is_documented_alone else name)
            if not (has_custom_type and _has_custom_type_with_arguments(cls, creator)):
                generated[cls] = definitions[name]
        return generated


MSGSPEC = _Msgspec()
