from __future__ import annotations

from typing import Generic, TypeVar

import msgspec
import pytest

from litestar._openapi.datastructures import OpenAPIContext, SchemaRegistry, _get_normalized_schema_key
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.spec import Reference, Schema
from litestar.params import KwargDefinition
from litestar.plugins import OpenAPIDocumentPlugin
from litestar.typing import FieldDefinition
from tests.models import DataclassPerson


@pytest.fixture()
def schema_registry() -> SchemaRegistry:
    return SchemaRegistry()


def test_get_schema_for_field_definition(schema_registry: SchemaRegistry) -> None:
    assert not schema_registry._schema_key_map
    assert not schema_registry._schema_reference_map
    field = FieldDefinition.from_annotation(str)
    schema = schema_registry.get_schema_for_field_definition(field)
    key = _get_normalized_schema_key(field)
    assert isinstance(schema, Schema)
    assert schema_registry._schema_key_map[key, "decode", 0].schema is schema
    assert not schema_registry._schema_reference_map
    assert schema_registry.get_schema_for_field_definition(field) is schema


def test_get_reference_for_field_definition(schema_registry: SchemaRegistry) -> None:
    assert not schema_registry._schema_key_map
    assert not schema_registry._schema_reference_map
    field = FieldDefinition.from_annotation(str)
    key = _get_normalized_schema_key(field)

    assert schema_registry.get_reference_for_field_definition(field) is None
    schema_registry.get_schema_for_field_definition(field)
    reference = schema_registry.get_reference_for_field_definition(field)
    assert isinstance(reference, Reference)
    assert id(reference) in schema_registry._schema_reference_map
    assert reference in schema_registry._schema_key_map[key, "decode", 0].references


def test_get_normalized_schema_key() -> None:
    class LocalClass(msgspec.Struct):
        id: str

    T = TypeVar("T")

    # replace each of the long strings with underscores with a tuple of strings split at each underscore
    assert _get_normalized_schema_key(FieldDefinition.from_annotation(LocalClass)) == (
        "tests",
        "unit",
        "test_openapi",
        "test_datastructures",
        "test_get_normalized_schema_key.LocalClass",
    )

    assert _get_normalized_schema_key(FieldDefinition.from_annotation(DataclassPerson)) == (
        "tests",
        "models",
        "DataclassPerson",
    )

    builtin_dict = dict[str, list[int]]
    assert _get_normalized_schema_key(FieldDefinition.from_annotation(builtin_dict)) == (
        "builtins",
        "dict",
    )

    builtin_with_custom = dict[str, DataclassPerson]
    assert _get_normalized_schema_key(FieldDefinition.from_annotation(builtin_with_custom)) == (
        "builtins",
        "dict",
    )

    class LocalGeneric(Generic[T]):
        pass

    assert _get_normalized_schema_key(FieldDefinition.from_annotation(LocalGeneric)) == (
        "tests",
        "unit",
        "test_openapi",
        "test_datastructures",
        "test_get_normalized_schema_key.LocalGeneric",
    )

    generic_int = LocalGeneric[int]
    generic_str = LocalGeneric[str]

    assert _get_normalized_schema_key(FieldDefinition.from_annotation(generic_int)) == (
        "tests",
        "unit",
        "test_openapi",
        "test_datastructures",
        "test_get_normalized_schema_key.LocalGeneric_int_",
    )

    assert _get_normalized_schema_key(FieldDefinition.from_annotation(generic_str)) == (
        "tests",
        "unit",
        "test_openapi",
        "test_datastructures",
        "test_get_normalized_schema_key.LocalGeneric_str_",
    )

    assert _get_normalized_schema_key(FieldDefinition.from_annotation(generic_int)) != _get_normalized_schema_key(
        FieldDefinition.from_annotation(generic_str)
    )


@pytest.fixture()
def openapi_config() -> OpenAPIConfig:
    return OpenAPIConfig(title="Test", version="1.0.0")


def test_openapi_context_openapi_document_defaults_to_empty(openapi_config: OpenAPIConfig) -> None:
    """``openapi_document`` defaults to an empty tuple when omitted, preserving the existing call signature."""
    context = OpenAPIContext(openapi_config=openapi_config, plugins=[])
    assert context.openapi_document == ()


def test_openapi_context_openapi_document_round_trip(openapi_config: OpenAPIConfig) -> None:
    """Plugins passed at construction are surfaced verbatim on the context attribute."""

    class A(OpenAPIDocumentPlugin):
        pass

    class B(OpenAPIDocumentPlugin):
        pass

    a, b = A(), B()
    context = OpenAPIContext(openapi_config=openapi_config, plugins=[], openapi_document=(a, b))
    assert context.openapi_document == (a, b)


def test_raise_on_override_for_same_field_definition() -> None:
    registry = SchemaRegistry()
    schema = registry.get_schema_for_field_definition(
        FieldDefinition.from_annotation(str, kwarg_definition=KwargDefinition(schema_component_key="foo"))
    )
    # registering the same thing again with the same name should work
    assert (
        registry.get_schema_for_field_definition(
            FieldDefinition.from_annotation(str, kwarg_definition=KwargDefinition(schema_component_key="foo"))
        )
        is schema
    )
    # registering the same *type* with a different name should result in a different schema
    assert (
        registry.get_schema_for_field_definition(
            FieldDefinition.from_annotation(str, kwarg_definition=KwargDefinition(schema_component_key="bar"))
        )
        is not schema
    )
    # registering a different type with a previously used name should raise an exception
    with pytest.raises(ImproperlyConfiguredException):
        registry.get_schema_for_field_definition(
            FieldDefinition.from_annotation(int, kwarg_definition=KwargDefinition(schema_component_key="foo"))
        )


def test_same_named_types_are_numbered(schema_registry: SchemaRegistry) -> None:
    def make_type() -> type:
        class Model(msgspec.Struct):
            id: str

        return Model

    first, second = (FieldDefinition.from_annotation(make_type()) for _ in range(2))
    schemas = [schema_registry.get_schema_for_field_definition(field) for field in (first, second, first, second)]
    name = "test_same_named_types_are_numbered.make_type.Model"

    assert schemas[0] is schemas[2] is not schemas[1]
    assert schemas[1] is schemas[3]
    assert list(schema_registry.generate_components_schemas()) == [name, f"{name}_2"]


def test_different_schemas_of_one_mode_are_numbered(schema_registry: SchemaRegistry) -> None:
    field = FieldDefinition.from_annotation(DataclassPerson)
    schema_registry.get_schema_for_field_definition(field, "encode").title = "first"
    schema_registry.get_schema_for_field_definition(field, "encode", 1).title = "second"
    references = [schema_registry.get_reference_for_field_definition(field, "encode", i) for i in range(2)]

    components = schema_registry.generate_components_schemas()

    assert components == {"DataclassPerson": Schema(title="first"), "DataclassPerson_2": Schema(title="second")}
    assert references == [Reference(f"#/components/schemas/{name}") for name in components]


def test_mode_suffix_only_for_schema_of_one_mode(schema_registry: SchemaRegistry) -> None:
    field = FieldDefinition.from_annotation(DataclassPerson)
    schema_registry.get_schema_for_field_definition(field, "decode").title = "first"
    schema_registry.get_schema_for_field_definition(field, "encode").title = "first"
    schema_registry.get_schema_for_field_definition(field, "encode", 1).title = "second"

    assert schema_registry.generate_components_schemas() == {
        "DataclassPerson": Schema(title="first"),
        "DataclassPerson-Output": Schema(title="second"),
    }


def test_schemas_that_refer_to_different_schemas_are_different(schema_registry: SchemaRegistry) -> None:
    class Inner: ...

    class Middle: ...

    class Outer: ...

    inner, middle, outer = (FieldDefinition.from_annotation(cls) for cls in (Inner, Middle, Outer))
    for number, title in enumerate(("first", "second")):
        schema_registry.get_schema_for_field_definition(inner, "encode", number).title = title
        schema_registry.get_schema_for_field_definition(
            middle, "encode", number
        ).items = schema_registry.get_reference_for_field_definition(inner, "encode", number)
        schema_registry.get_schema_for_field_definition(
            outer, "encode", number
        ).items = schema_registry.get_reference_for_field_definition(middle, "encode", number)

    components = schema_registry.generate_components_schemas()

    prefix = "#/components/schemas/test_schemas_that_refer_to_different_schemas_are_different"
    assert [name.rpartition(".")[2] for name in components] == [
        "Inner",
        "Inner_2",
        "Middle",
        "Middle_2",
        "Outer",
        "Outer_2",
    ]
    assert [schema.items for schema in components.values()][2:] == [
        Reference(f"{prefix}.Inner"),
        Reference(f"{prefix}.Inner_2"),
        Reference(f"{prefix}.Middle"),
        Reference(f"{prefix}.Middle_2"),
    ]
