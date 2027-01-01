# pyright: reportUnnecessaryTypeIgnoreComment=false

import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum, StrEnum, auto
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, IPv6Address, IPv6Interface, IPv6Network
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Generic,
    Literal,
    NewType,
    Optional,
    TypeAlias,
    TypedDict,
    TypeVar,
    Union,
)
from uuid import UUID

import annotated_types
import msgspec
import pytest
from msgspec import Struct
from typing_extensions import TypeAliasType

from litestar import Controller, MediaType, get, post
from litestar._openapi.schema_generation.plugins import openapi_schema_plugins
from litestar._openapi.schema_generation.schema import (
    KWARG_DEFINITION_ATTRIBUTE_TO_OPENAPI_PROPERTY_MAP,
    SchemaCreator,
)
from litestar.app import DEFAULT_OPENAPI_CONFIG, Litestar
from litestar.di import NamedDependency, Provide
from litestar.dto import DataclassDTO, DTOConfig
from litestar.enums import ParamType
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.spec import ExternalDocumentation, Info, OpenAPI, OpenAPIType, Operation, Reference, Server
from litestar.openapi.spec.enums import OpenAPIFormat
from litestar.openapi.spec.example import Example
from litestar.openapi.spec.parameter import Parameter as OpenAPIParameter
from litestar.openapi.spec.schema import Schema
from litestar.params import (
    Body,
    FromPath,
    FromQuery,
    HeaderParameter,
    JSONBody,
    KwargDefinition,
    ParameterKwarg,
    PathParameter,
    QueryParameter,
)
from litestar.plugins import OpenAPISchemaPlugin
from litestar.testing import create_test_client
from litestar.typing import FieldDefinition
from litestar.utils.helpers import get_name
from tests.helpers import get_components_for_field_definition, get_schema_for_field_definition
from tests.models import DataclassPerson, DataclassPet

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

T = TypeVar("T")


def test_process_schema_result() -> None:
    test_str = "abc"
    kwarg_definition = ParameterKwarg(
        examples=[Example(value=1)],
        external_docs=ExternalDocumentation(url="https://example.com/docs"),
        content_encoding="utf-8",
        title=test_str,
        description=test_str,
        const=True,
        gt=1,
        ge=1,
        lt=1,
        le=1,
        multiple_of=1,
        min_items=1,
        max_items=1,
        min_length=1,
        max_length=1,
        pattern="^[a-z]$",
    )
    schema = get_schema_for_field_definition(
        FieldDefinition.from_annotation(annotation=str, kwarg_definition=kwarg_definition, default=test_str)
    )

    assert schema.title
    assert schema.const == test_str
    assert kwarg_definition.examples
    for signature_key, schema_key in KWARG_DEFINITION_ATTRIBUTE_TO_OPENAPI_PROPERTY_MAP.items():
        if schema_key == "examples":
            assert schema.examples == [kwarg_definition.examples[0].value]
        elif hasattr(kwarg_definition, signature_key):
            assert getattr(schema, schema_key) == getattr(kwarg_definition, signature_key)


def test_override_schema_component_key() -> None:
    @dataclass
    class Data:
        pass

    @post("/")
    def handler(
        data: JSONBody[Data],
    ) -> Annotated[Data, Body(schema_component_key="not_data")]:
        return Data()

    @get("/")
    def handler_2() -> Annotated[Data, Body(schema_component_key="not_data")]:
        return Data()

    app = Litestar([handler, handler_2])
    schema = app.openapi_schema.to_schema()
    # we expect the annotated / non-annotated to generate independent components
    assert schema["paths"]["/"]["post"]["requestBody"]["content"]["application/json"] == {
        "schema": {"$ref": "#/components/schemas/test_override_schema_component_key.Data"}
    }
    assert schema["paths"]["/"]["post"]["responses"]["201"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/not_data"}}
    }
    # a response with the same type and the same name should reference the same component
    assert schema["paths"]["/"]["get"]["responses"]["200"]["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/not_data"}}
    }
    assert app.openapi_schema.to_schema()["components"] == {
        "schemas": {
            "not_data": {"properties": {}, "type": "object", "required": [], "title": "Data"},
            "test_override_schema_component_key.Data": {
                "properties": {},
                "type": "object",
                "required": [],
                "title": "Data",
            },
        }
    }


def test_override_schema_component_key_raise_if_keys_are_not_unique() -> None:
    @dataclass
    class Data:
        pass

    @dataclass
    class Data2:
        pass

    @post("/")
    def handler(
        data: JSONBody[Data],
    ) -> Annotated[Data, Body(schema_component_key="not_data")]:
        return Data()

    @get("/")
    def handler_2() -> Annotated[Data2, Body(schema_component_key="not_data")]:
        return Data2()

    with pytest.raises(ImproperlyConfiguredException, match="Schema component keys must be unique"):
        Litestar([handler, handler_2]).openapi_schema.to_schema()


def test_dependency_schema_generation() -> None:
    async def top_dependency(query_param: FromQuery[int]) -> int:
        return query_param

    async def mid_level_dependency(
        header_param: Annotated[str, HeaderParameter(name="header_param", required=False)] = "",
    ) -> int:
        return 5

    async def local_dependency(
        path_param: FromPath[int], mid_level: NamedDependency[int], top_level: NamedDependency[int]
    ) -> int:
        return path_param + mid_level + top_level

    class MyController(Controller):
        path = "/test"
        dependencies = {"mid_level": Provide(mid_level_dependency)}

        @get(
            path="/{path_param:int}",
            dependencies={
                "summed": Provide(local_dependency),
            },
            media_type=MediaType.TEXT,
        )
        def test_function(self, summed: NamedDependency[int], handler_param: FromQuery[int]) -> str:
            return str(summed)

    with create_test_client(
        MyController,
        dependencies={"top_level": Provide(top_dependency)},
        openapi_config=DEFAULT_OPENAPI_CONFIG,
    ) as client:
        handler = client.app.openapi_schema.paths["/test/{path_param}"]  # type: ignore[index]
        assert handler.get is not None
        data = {
            param.name: {"in": param.param_in, "required": param.required}  # type: ignore[union-attr]
            for param in handler.get.parameters or []
        }
        assert data == {
            "path_param": {"in": ParamType.PATH, "required": True},
            "header_param": {"in": ParamType.HEADER, "required": False},
            "query_param": {"in": ParamType.QUERY, "required": True},
            "handler_param": {"in": ParamType.QUERY, "required": True},
        }


def test_get_schema_for_annotation_enum() -> None:
    class Opts(StrEnum):
        opt1 = "opt1"
        opt2 = "opt2"

    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(Opts))
    assert schema.enum == ["opt1", "opt2"]


ValueType: TypeAlias = Literal["a", "b", "c"]
ConstType: TypeAlias = Literal[1]


def test_handling_of_literals() -> None:
    @dataclass
    class DataclassWithLiteral:
        value: ValueType
        const: ConstType
        composite: Literal[ValueType, ConstType]

    schema = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name="", annotation=DataclassWithLiteral), by_msgspec=False
    )

    assert isinstance(schema, Schema)
    assert schema.properties

    value = schema.properties["value"]
    assert isinstance(value, Schema)
    assert value.enum == ["a", "b", "c"]

    const = schema.properties["const"]
    assert isinstance(const, Schema)
    assert const.const == 1

    composite = schema.properties["composite"]
    assert isinstance(composite, Schema)
    assert composite.enum == ["a", "b", "c", 1]


def test_schema_hashing() -> None:
    schema = Schema(
        one_of=[
            Schema(type=OpenAPIType.STRING),
            Schema(type=OpenAPIType.NUMBER),
            Schema(type=OpenAPIType.OBJECT, properties={"key": Schema(type=OpenAPIType.STRING)}),
        ],
        examples=[None, [1, 2, 3]],
    )
    assert hash(schema)


def test_title_validation() -> None:
    # TODO: what is this actually testing?
    creator = SchemaCreator(plugins=openapi_schema_plugins)
    person_ref = creator.for_field_definition(FieldDefinition.from_kwarg(name="Person", annotation=DataclassPerson))
    pet_ref = creator.for_field_definition(FieldDefinition.from_kwarg(name="Pet", annotation=DataclassPet))
    assert isinstance(person_ref, Reference)
    assert isinstance(pet_ref, Reference)
    assert isinstance(creator.schema_registry.from_reference(person_ref).schema, Schema)
    assert isinstance(creator.schema_registry.from_reference(pet_ref).schema, Schema)


@pytest.mark.parametrize("with_future_annotations", [True, False])
def test_create_schema_for_dataclass_with_annotated_model_attribute(
    with_future_annotations: bool, create_module: "Callable[[str], ModuleType]"
) -> None:
    """Test that a model with an annotated attribute is correctly handled."""
    module = create_module(
        f"""
{"from __future__ import annotations" if with_future_annotations else ""}
from typing_extensions import Annotated
from dataclasses import dataclass

@dataclass
class Foo:
    foo: Annotated[int, "Foo description"]
"""
    )
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(module.Foo))
    assert schema.properties and "foo" in schema.properties


@pytest.mark.parametrize("with_future_annotations", [True, False])
def test_create_schema_for_typedict_with_annotated_required_and_not_required_model_attributes(
    with_future_annotations: bool, create_module: "Callable[[str], ModuleType]"
) -> None:
    """Test that a model with an annotated attribute is correctly handled."""
    module = create_module(
        f"""
{"from __future__ import annotations" if with_future_annotations else ""}
from typing_extensions import Annotated, Required, NotRequired
from typing import TypedDict

class Foo(TypedDict):
    foo: Annotated[int, "Foo description"]
    bar: Annotated[Required[int], "Bar description"]
    baz: Annotated[NotRequired[int], "Baz description"]
"""
    )
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(module.Foo))
    assert schema.properties and all(key in schema.properties for key in ("foo", "bar", "baz"))


def test_create_schema_from_msgspec_annotated_type() -> None:
    from uuid import UUID

    class Lookup(msgspec.Struct):
        int_field: Annotated[int, msgspec.Meta(gt=0)]
        str_field: Annotated[
            str,
            msgspec.Meta(max_length=16, examples=["example"], description="description", title="title", pattern=r"\w+"),
        ]
        bytes_field: Annotated[bytes, msgspec.Meta(max_length=2, min_length=1)]
        list_field: Annotated[list[UUID], msgspec.Meta(min_length=1, max_length=10)]
        set_field: Annotated[set[int], msgspec.Meta(min_length=2)]
        default_field: Annotated[str, msgspec.Meta(min_length=1)] = "a"

    schema = get_schema_for_field_definition(FieldDefinition.from_kwarg(name="Lookup", annotation=Lookup))

    assert schema.properties["int_field"].type == OpenAPIType.INTEGER  # type: ignore[index, union-attr]
    assert schema.properties["int_field"].exclusive_minimum == 0  # type: ignore[index, union-attr]
    assert schema.properties["str_field"].type == OpenAPIType.STRING  # type: ignore[index, union-attr]
    assert schema.properties["str_field"].examples == ["example"]  # type: ignore[index, union-attr]
    assert schema.properties["str_field"].description == "description"  # type: ignore[index]
    assert schema.properties["str_field"].title == "title"  # type: ignore[index, union-attr]
    assert schema.properties["str_field"].max_length == 16  # type: ignore[index, union-attr]
    assert sorted(schema.required) == sorted(["int_field", "str_field", "bytes_field", "list_field", "set_field"])  # type: ignore[arg-type]
    assert schema.properties["bytes_field"].to_schema() == {  # type: ignore[index]
        "contentEncoding": "base64",
        "maxLength": 4,
        "minLength": 4,
        "type": "string",
    }
    assert schema.properties["list_field"].min_items == 1  # type: ignore[index, union-attr]
    assert schema.properties["list_field"].max_items == 10  # type: ignore[index, union-attr]
    assert schema.properties["set_field"].min_items == 2  # type: ignore[index, union-attr]


def test_msgspec_optional_annotated_meta_propagates() -> None:
    """Regression: ``Optional[Annotated[T, msgspec.Meta(...)]]`` must propagate description, examples, and constraints."""

    class Body(msgspec.Struct):
        required_field: Annotated[str, msgspec.Meta(description="d", examples=["ex"])]
        optional_field: Optional[Annotated[str, msgspec.Meta(description="d2", examples=["ex2"])]] = None
        optional_int: Optional[Annotated[int, msgspec.Meta(gt=1, le=100)]] = None
        optional_str: Optional[Annotated[str, msgspec.Meta(min_length=2, max_length=8, pattern="^[a-z]+$")]] = None

    schema = get_schema_for_field_definition(FieldDefinition.from_kwarg(name="Body", annotation=Body))

    assert schema.properties["required_field"].description == "d"  # type: ignore[index]
    assert schema.properties["required_field"].examples == ["ex"]  # type: ignore[index, union-attr]
    assert schema.properties["optional_field"].any_of[0].description == "d2"  # type: ignore[index, union-attr]
    assert schema.properties["optional_field"].any_of[0].examples == ["ex2"]  # type: ignore[index, union-attr]
    assert schema.properties["optional_int"].any_of[0].exclusive_minimum == 1  # type: ignore[index, union-attr]
    assert schema.properties["optional_int"].any_of[0].maximum == 100  # type: ignore[index, union-attr]
    assert schema.properties["optional_str"].any_of[0].min_length == 2  # type: ignore[index, union-attr]
    assert schema.properties["optional_str"].any_of[0].max_length == 8  # type: ignore[index, union-attr]
    assert schema.properties["optional_str"].any_of[0].pattern == "^[a-z]+$"  # type: ignore[index, union-attr]


def test_msgspec_union_with_metadata_arm_is_not_unwrapped() -> None:
    """Heterogeneous unions must not have a single arm's ``Meta`` lifted onto the whole field."""

    class Body(msgspec.Struct):
        mixed: Union[Annotated[str, msgspec.Meta(description="only-str", min_length=5)], int] = ""

    schema = get_schema_for_field_definition(FieldDefinition.from_kwarg(name="Body", annotation=Body))

    assert schema.properties["mixed"].description is None  # type: ignore[index]
    assert schema.properties["mixed"].min_length is None  # type: ignore[index, union-attr]


def test_unwrap_optional_branches() -> None:
    """Direct branch coverage for the ``_unwrap_optional`` helper."""
    from litestar.plugins.core._msgspec import _unwrap_optional

    # Not a UnionType: returned as-is.
    int_type = msgspec.inspect.IntType(gt=None, ge=None, lt=None, le=None, multiple_of=None)
    assert _unwrap_optional(int_type) is int_type

    # Optional[X]: single non-None arm is returned.
    optional_int = msgspec.inspect.UnionType(types=(int_type, msgspec.inspect.NoneType()))
    assert _unwrap_optional(optional_int) is int_type

    # Heterogeneous union: returned as-is.
    str_type = msgspec.inspect.StrType(min_length=None, max_length=None, pattern=None)
    hetero = msgspec.inspect.UnionType(types=(int_type, str_type))
    assert _unwrap_optional(hetero) is hetero


def test_annotated_types() -> None:
    historical_date = date(year=1980, day=1, month=1)
    today = date.today()

    @dataclass
    class MyDataclass:
        constrained_int: Annotated[int, annotated_types.Gt(1), annotated_types.Lt(10)]
        constrained_float: Annotated[float, annotated_types.Ge(1), annotated_types.Le(10)]
        constrained_date: Annotated[date, annotated_types.Interval(gt=historical_date, lt=today)]
        constrained_lower_case: annotated_types.LowerCase[str]
        constrained_upper_case: annotated_types.UpperCase[str]
        constrained_is_ascii: annotated_types.IsAscii[str]
        constrained_is_digit: annotated_types.IsDigit[str]

    schema = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name="MyDataclass", annotation=MyDataclass), by_msgspec=False
    )

    assert schema.properties["constrained_int"].exclusive_minimum == 1  # type: ignore[index, union-attr]
    assert schema.properties["constrained_int"].exclusive_maximum == 10  # type: ignore[index, union-attr]
    assert schema.properties["constrained_float"].minimum == 1  # type: ignore[index, union-attr]
    assert schema.properties["constrained_float"].maximum == 10  # type: ignore[index, union-attr]
    assert datetime.fromtimestamp(
        schema.properties["constrained_date"].exclusive_minimum,  # type: ignore[arg-type, index, union-attr]
        tz=UTC,
    ) == datetime.fromordinal(historical_date.toordinal()).replace(tzinfo=UTC)
    assert datetime.fromtimestamp(
        schema.properties["constrained_date"].exclusive_maximum,  # type: ignore[arg-type, index, union-attr]
        tz=UTC,
    ) == datetime.fromordinal(today.toordinal()).replace(tzinfo=UTC)
    assert schema.properties["constrained_lower_case"].description == "must be in lower case"  # type: ignore[index]
    assert schema.properties["constrained_upper_case"].description == "must be in upper case"  # type: ignore[index]
    assert schema.properties["constrained_is_ascii"].pattern == "[[:ascii:]]"  # type: ignore[index, union-attr]
    assert schema.properties["constrained_is_digit"].pattern == "[[:digit:]]"  # type: ignore[index, union-attr]


def test_literal_enums() -> None:
    class Foo(Enum):
        A = auto()
        B = auto()

    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(list[Literal[Foo.A]]))
    assert isinstance(schema.items, Schema)
    assert schema.items.const == 1


@dataclass
class DataclassGeneric(Generic[T]):
    foo: T
    optional_foo: Optional[T]
    annotated_foo: Annotated[T, object()]


class MsgspecGeneric(Struct, Generic[T]):
    foo: T
    optional_foo: Optional[T]
    annotated_foo: Annotated[T, object()]


annotations: list[type] = [DataclassGeneric[int], MsgspecGeneric[int]]


# Generic TypedDict was only supported from 3.11 onwards
class TypedDictGeneric(TypedDict, Generic[T]):
    foo: T
    optional_foo: Optional[T]
    annotated_foo: Annotated[T, object()]


annotations.append(TypedDictGeneric[int])


@pytest.mark.parametrize("cls", annotations)
def test_schema_generation_with_generic_classes(cls: Any) -> None:
    expected_foo_schema = Schema(type=OpenAPIType.INTEGER)
    expected_optional_foo_schema = Schema(any_of=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.NULL)])

    properties = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name=get_name(cls), annotation=cls)
    ).properties
    assert properties
    assert properties["foo"] == expected_foo_schema
    assert properties["annotated_foo"] == expected_foo_schema
    assert properties["optional_foo"] == expected_optional_foo_schema


B = TypeVar("B", bound=int)
C = TypeVar("C", int, str)


@dataclass
class ConstrainedGenericDataclass(Generic[T, B, C]):
    bound: B
    constrained: C
    union: Union[T, bool]
    union_constrained: Union[C, bool]
    union_bound: Union[B, bool]


def test_schema_generation_with_generic_classes_constrained() -> None:
    cls = ConstrainedGenericDataclass
    properties = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name=cls.__name__, annotation=cls)
    ).properties

    assert properties
    assert properties["bound"] == Schema(type=OpenAPIType.INTEGER)
    assert properties["constrained"] == Schema(
        one_of=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.STRING)]
    )
    assert properties["union"] == Schema(one_of=[Schema(type=OpenAPIType.OBJECT), Schema(type=OpenAPIType.BOOLEAN)])
    assert properties["union_constrained"] == Schema(
        one_of=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.STRING), Schema(type=OpenAPIType.BOOLEAN)]
    )
    assert properties["union_bound"] == Schema(
        one_of=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.BOOLEAN)]
    )


def test_schema_generation_with_ellipsis() -> None:
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(tuple[int, ...]))
    assert isinstance(schema.items, Schema)
    assert schema.items.type == OpenAPIType.INTEGER


def test_schema_tuple_with_union() -> None:
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(tuple[int, Union[int, str]]))
    assert schema.prefix_items == [
        Schema(type=OpenAPIType.INTEGER),
        Schema(one_of=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.STRING)]),
    ]


def test_schema_tuple() -> None:
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(tuple[int, str]))
    assert schema == Schema(
        prefix_items=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.STRING)],
        type=OpenAPIType.ARRAY,
    )


def test_schema_optional_tuple() -> None:
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(Optional[tuple[int, str]]))
    assert schema == Schema(
        one_of=[
            Schema(
                prefix_items=[Schema(type=OpenAPIType.INTEGER), Schema(type=OpenAPIType.STRING)],
                type=OpenAPIType.ARRAY,
            ),
            Schema(type=OpenAPIType.NULL),
        ],
    )


def test_optional_enum() -> None:
    class Foo(Enum):
        A = 1
        B = "b"

    creator = SchemaCreator(plugins=openapi_schema_plugins)
    schema = creator.for_field_definition(FieldDefinition.from_annotation(Optional[Foo]))
    assert isinstance(schema, Schema)
    assert schema.type is None
    assert schema.one_of is not None
    null_schema = schema.one_of[1]
    assert isinstance(null_schema, Schema)
    assert null_schema.type is not None
    assert null_schema.type is OpenAPIType.NULL
    enum_ref = schema.one_of[0]
    assert isinstance(enum_ref, Reference)
    assert enum_ref.ref == "#/components/schemas/tests_unit_test_openapi_test_schema_test_optional_enum.Foo"
    enum_schema = creator.schema_registry.from_reference(enum_ref).schema
    assert enum_schema.type
    assert set(enum_schema.type) == {OpenAPIType.INTEGER, OpenAPIType.STRING}
    assert enum_schema.enum
    assert enum_schema.enum[0] == 1
    assert enum_schema.enum[1] == "b"


def test_optional_str_specified_enum() -> None:
    class StringEnum(StrEnum):
        A = "a"
        B = "b"

    creator = SchemaCreator(plugins=openapi_schema_plugins)
    schema = creator.for_field_definition(FieldDefinition.from_annotation(Optional[StringEnum]))
    assert isinstance(schema, Schema)
    assert schema.type is None
    assert schema.one_of is not None

    enum_ref = schema.one_of[0]
    assert isinstance(enum_ref, Reference)
    assert (
        enum_ref.ref
        == "#/components/schemas/tests_unit_test_openapi_test_schema_test_optional_str_specified_enum.StringEnum"
    )
    enum_schema = creator.schema_registry.from_reference(enum_ref).schema
    assert enum_schema.type
    assert enum_schema.type == OpenAPIType.STRING
    assert enum_schema.enum
    assert enum_schema.enum[0] == "a"
    assert enum_schema.enum[1] == "b"

    null_schema = schema.one_of[1]
    assert isinstance(null_schema, Schema)
    assert null_schema.type is not None
    assert null_schema.type is OpenAPIType.NULL


def test_optional_int_specified_enum() -> None:
    class IntEnum(int, Enum):
        A = 1
        B = 2

    creator = SchemaCreator(plugins=openapi_schema_plugins)
    schema = creator.for_field_definition(FieldDefinition.from_annotation(Optional[IntEnum]))
    assert isinstance(schema, Schema)
    assert schema.type is None
    assert schema.one_of is not None

    enum_ref = schema.one_of[0]
    assert isinstance(enum_ref, Reference)
    assert (
        enum_ref.ref
        == "#/components/schemas/tests_unit_test_openapi_test_schema_test_optional_int_specified_enum.IntEnum"
    )
    enum_schema = creator.schema_registry.from_reference(enum_ref).schema
    assert enum_schema.type
    assert enum_schema.type == OpenAPIType.INTEGER
    assert enum_schema.enum
    assert enum_schema.enum[0] == 1
    assert enum_schema.enum[1] == 2

    null_schema = schema.one_of[1]
    assert isinstance(null_schema, Schema)
    assert null_schema.type is not None
    assert null_schema.type is OpenAPIType.NULL


def test_optional_literal() -> None:
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(Optional[Literal[1]]))
    assert schema.type is not None
    assert set(schema.type) == {OpenAPIType.INTEGER, OpenAPIType.NULL}
    assert schema.enum == [1, None]


@pytest.mark.parametrize(
    "annotation",
    [
        Optional[Annotated[Literal["a", "b"], msgspec.Meta(description="legacy")]],
        Optional[Annotated[Literal["a", "b"], annotated_types.MaxLen(8)]],
    ],
)
def test_optional_annotated_literal_strips_metadata(annotation: Any) -> None:
    """Regression: ``Annotated`` metadata around a ``Literal`` inside ``Optional`` must not leak into enum values."""
    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(annotation))
    assert schema.type is not None
    assert set(schema.type) == {OpenAPIType.STRING, OpenAPIType.NULL}
    assert schema.enum == ["a", "b", None]


def test_not_generating_examples_property() -> None:
    with_examples = SchemaCreator(generate_examples=True)
    without_examples = with_examples.not_generating_examples
    assert without_examples.generate_examples is False


def test_unregistered_object_schema_is_not_referenced() -> None:
    schema = Schema(title="has title", type=OpenAPIType.OBJECT)

    class Plugin(OpenAPISchemaPlugin):
        @staticmethod
        def is_plugin_supported_type(value: Any) -> bool:
            return value is dict

        def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
            return schema

    assert SchemaCreator(plugins=[Plugin()]).for_field_definition(FieldDefinition.from_annotation(dict)) is schema


@pytest.mark.parametrize("base_type", [msgspec.Struct, TypedDict, dataclass])
def test_type_union(base_type: type) -> None:
    if base_type is dataclass:

        @dataclass
        class ModelA:  # pyright: ignore[reportRedeclaration]
            pass

        @dataclass
        class ModelB:  # pyright: ignore[reportRedeclaration]
            pass

    else:

        class ModelA(base_type):  # type: ignore[no-redef, misc]
            pass

        class ModelB(base_type):  # type: ignore[no-redef, misc]
            pass

    schema, _ = get_components_for_field_definition(
        FieldDefinition.from_kwarg(name="Lookup", annotation=Union[ModelA, ModelB])
    )
    assert isinstance(schema, Schema)
    assert schema.one_of == [
        Reference(ref="#/components/schemas/test_type_union.ModelA"),
        Reference(ref="#/components/schemas/test_type_union.ModelB"),
    ]


@pytest.mark.parametrize("base_type", [msgspec.Struct, TypedDict, dataclass])
def test_type_union_with_none(base_type: type) -> None:
    # https://github.com/litestar-org/litestar/issues/2971
    if base_type is dataclass:

        @dataclass
        class ModelA:  # pyright: ignore[reportRedeclaration]
            pass

        @dataclass
        class ModelB:  # pyright: ignore[reportRedeclaration]
            pass

    else:

        class ModelA(base_type):  # type: ignore[no-redef, misc]
            pass

        class ModelB(base_type):  # type: ignore[no-redef, misc]
            pass

    schema, _ = get_components_for_field_definition(
        FieldDefinition.from_kwarg(name="Lookup", annotation=Union[ModelA, ModelB, None])
    )
    assert isinstance(schema, Schema)
    assert schema.one_of == [
        Reference(ref="#/components/schemas/test_type_union_with_none.ModelA"),
        Reference("#/components/schemas/test_type_union_with_none.ModelB"),
        Schema(type=OpenAPIType.NULL),
    ]


def test_default_only_on_field_definition() -> None:
    field_definition = FieldDefinition.from_annotation(int, default=10)
    assert field_definition.kwarg_definition is None

    schema = get_schema_for_field_definition(field_definition)
    assert schema.default == 10


def test_default_not_provided_for_kwarg_but_for_field() -> None:
    field_definition = FieldDefinition.from_annotation(int, default=10, kwarg_definition=KwargDefinition())
    schema = get_schema_for_field_definition(field_definition)

    assert schema.default == 10


@pytest.mark.parametrize("default", [math.inf, -math.inf, math.nan])
def test_non_finite_float_default_is_left_out(default: float) -> None:
    assert get_schema_for_field_definition(FieldDefinition.from_annotation(float, default=default)).default is None
    assert get_schema_for_field_definition(FieldDefinition.from_annotation(float, default=1.5)).default == 1.5


@pytest.mark.parametrize(
    "annotation, kwarg_definition, attribute",
    [
        (Optional[int], KwargDefinition(ge=0), "minimum"),
        (Optional[int], KwargDefinition(gt=0), "exclusive_minimum"),
        (Optional[int], KwargDefinition(le=0), "maximum"),
        (Optional[int], KwargDefinition(lt=0), "exclusive_maximum"),
        (str, KwargDefinition(min_length=0), "min_length"),
        (str, KwargDefinition(max_length=0), "max_length"),
        (list[str], KwargDefinition(min_items=0), "min_items"),
        (list[str], KwargDefinition(max_items=0), "max_items"),
    ],
)
def test_zero_constraint(annotation: Any, kwarg_definition: KwargDefinition, attribute: str) -> None:
    field_definition = FieldDefinition.from_annotation(annotation, kwarg_definition=kwarg_definition)
    assert getattr(get_schema_for_field_definition(field_definition), attribute) == 0


def test_falsy_metadata_is_left_out() -> None:
    kwarg_definition = KwargDefinition(description="", enum=[], examples=[], read_only=False)
    field_definition = FieldDefinition.from_annotation(int, kwarg_definition=kwarg_definition)
    assert get_schema_for_field_definition(field_definition) == Schema(type=OpenAPIType.INTEGER)


def test_routes_with_different_path_param_types_get_merged() -> None:
    # https://github.com/litestar-org/litestar/issues/2700
    @get("/{param:int}")
    async def get_handler(param: FromPath[int]) -> None:
        pass

    @post("/{param:str}")
    async def post_handler(param: FromPath[str]) -> None:
        pass

    app = Litestar([get_handler, post_handler])
    assert app.openapi_schema.paths
    paths = app.openapi_schema.paths["/{param}"]
    assert paths.get is not None
    assert paths.post is not None


def test_unconsumed_path_parameters_are_documented() -> None:
    # https://github.com/litestar-org/litestar/issues/3290
    # https://github.com/litestar-org/litestar/issues/3369

    async def dd(param3: Annotated[str, PathParameter(description="123")]) -> str:
        return param3

    async def d(dep_dep: NamedDependency[str], param2: Annotated[str, PathParameter(description="abc")]) -> str:
        return f"{dep_dep}_{param2}"

    @get("/{param1:str}/{param2:str}/{param3:str}", dependencies={"dep": d, "dep_dep": dd})
    async def handler(dep: NamedDependency[str]) -> None:
        pass

    app = Litestar([handler])
    params = app.openapi_schema.paths["/{param1}/{param2}/{param3}"].get.parameters  # type: ignore[index, union-attr]
    assert params
    assert len(params) == 3
    for i, param in enumerate(sorted(params, key=lambda p: p.name), 1):  # pyright: ignore[reportAttributeAccessIssue]
        assert isinstance(param, OpenAPIParameter)
        assert param.name == f"param{i}"
        assert param.required is True
        assert param.param_in is ParamType.PATH


def test_type_alias_type() -> None:
    @get("/")
    def handler(query_param: Annotated[TypeAliasType("IntAlias", int), QueryParameter(description="foo")]) -> None:  # type: ignore[valid-type]
        pass

    app = Litestar([handler])
    param = app.openapi_schema.paths["/"].get.parameters[0]  # type: ignore[index, union-attr]
    assert param.schema.type is OpenAPIType.INTEGER  # type: ignore[union-attr]
    # ensure other attributes than the plain type are carried over correctly
    assert param.description == "foo"


@pytest.mark.skipif(sys.version_info < (3, 12), reason="type keyword not available before 3.12")
def test_type_alias_type_keyword() -> None:
    ctx: dict[str, Any] = {}
    exec("type IntAlias = int", ctx, None)
    annotation = ctx["IntAlias"]

    @get("/")
    def handler(query_param: Annotated[annotation, QueryParameter(description="foo")]) -> None:  # type: ignore[valid-type]
        pass

    app = Litestar([handler])
    param = app.openapi_schema.paths["/"].get.parameters[0]  # type: ignore[union-attr, index]
    assert param.schema.type is OpenAPIType.INTEGER  # type: ignore[union-attr]
    # ensure other attributes than the plain type are carried over correctly
    assert param.description == "foo"


def test_decimal_schema_type() -> None:
    from litestar._openapi.schema_generation.schema import create_schema_for_annotation

    schema = create_schema_for_annotation(Decimal)
    assert schema.type == OpenAPIType.STRING


def test_not_generating_examples_preserves_schema_registry() -> None:
    creator = SchemaCreator(generate_examples=True, plugins=openapi_schema_plugins)

    assert creator.not_generating_examples.schema_registry is creator.schema_registry


def test_constrained_collection_with_example_generation_registers_item_component() -> None:
    class Color(Enum):
        RED = "red"

    @post("/items")
    async def handler(data: Annotated[list[Color], Body(min_items=1)]) -> None:
        return None

    app = Litestar([handler], openapi_config=OpenAPIConfig(title="test", version="1.0.0", create_examples=True))
    schema = app.openapi_schema.to_schema()

    referenced = set(re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(schema, default=str)))
    assert referenced <= set(schema["components"]["schemas"])


@pytest.mark.parametrize(
    "annotation, kwarg_definition, expected_type",
    [
        pytest.param(Any, QueryParameter(gt=3), None, id="any"),
        pytest.param(UUID, QueryParameter(min_length=3), OpenAPIType.STRING, id="uuid"),
        pytest.param(dict[str, int], Body(min_items=1), OpenAPIType.OBJECT, id="mapping"),
    ],
)
def test_constrained_field_keeps_type(
    annotation: Any, kwarg_definition: KwargDefinition, expected_type: OpenAPIType | None
) -> None:
    schema = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name="value", annotation=annotation, kwarg_definition=kwarg_definition)
    )

    assert schema.type == expected_type


def test_enum_schema_respects_annotated_title_and_description() -> None:
    class Color(Enum):
        RED = "red"

    schema = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(
            name="color",
            annotation=Color,
            kwarg_definition=QueryParameter(title="Custom Color", description="A custom color"),
        )
    )

    assert schema.title == "Custom Color"
    assert schema.description == "A custom color"


def test_enum_schema_title_defaults_to_class_name() -> None:
    class Flavour(Enum):
        SWEET = "sweet"

    schema = get_schema_for_field_definition(FieldDefinition.from_kwarg(name="flavour", annotation=Flavour))

    assert schema.title == "Flavour"


def test_new_type_preserves_constraints() -> None:
    UserId = NewType("UserId", int)

    schema = get_schema_for_field_definition(
        FieldDefinition.from_kwarg(name="user_id", annotation=UserId, kwarg_definition=QueryParameter(gt=0))
    )

    assert schema.exclusive_minimum == 0


def test_optional_simple_field_uses_type_array() -> None:
    @dataclass
    class Model:
        nickname: str | None

    properties = get_schema_for_field_definition(FieldDefinition.from_annotation(Model), by_msgspec=False).properties
    assert properties is not None
    nickname = properties["nickname"]

    assert isinstance(nickname, Schema)
    assert nickname.type == [OpenAPIType.STRING, OpenAPIType.NULL]
    assert nickname.one_of is None


def test_optional_upload_file_model_field_keeps_binary_format() -> None:
    from litestar.datastructures import UploadFile

    @dataclass
    class Form:
        file: UploadFile | None

    properties = get_schema_for_field_definition(FieldDefinition.from_annotation(Form), by_msgspec=False).properties
    assert properties is not None
    file_schema = properties["file"]

    assert isinstance(file_schema, Schema)
    assert file_schema.type == [OpenAPIType.STRING, OpenAPIType.NULL]
    assert file_schema.format == OpenAPIFormat.BINARY


def test_optional_reference_field_keeps_one_of() -> None:
    @dataclass
    class Model:
        person: DataclassPerson | None

    properties = get_schema_for_field_definition(FieldDefinition.from_annotation(Model), by_msgspec=False).properties
    assert properties is not None
    person = properties["person"]
    assert isinstance(person, Schema)
    one_of = person.one_of

    assert one_of is not None
    assert isinstance(one_of[0], Reference)
    assert Schema(type=OpenAPIType.NULL) in one_of


def test_optional_model_keeps_metadata_of_its_annotation() -> None:
    @get("/")
    async def handler() -> Annotated[DataclassPet, KwargDefinition(title="t", description="d")] | None:
        return None

    document = Litestar([handler]).openapi_schema.to_schema()

    assert document["paths"]["/"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "oneOf": [
            {"allOf": [{"$ref": "#/components/schemas/DataclassPet"}], "title": "t", "description": "d"},
            {"type": "null"},
        ]
    }


def test_optional_union_keeps_one_of() -> None:
    @dataclass
    class Model:
        value: str | int | None

    properties = get_schema_for_field_definition(FieldDefinition.from_annotation(Model), by_msgspec=False).properties
    assert properties is not None
    value = properties["value"]
    assert isinstance(value, Schema)
    one_of = value.one_of

    assert one_of is not None
    assert Schema(type=OpenAPIType.NULL) in one_of


def test_optional_enum_keeps_one_of() -> None:
    class Color(Enum):
        RED = "red"

    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(Optional[Color]))

    assert schema.one_of is not None
    assert Schema(type=OpenAPIType.NULL) in schema.one_of


@pytest.mark.parametrize(
    "module_source",
    [
        pytest.param(
            """
from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.models import DataclassPet

@dataclass
class Owner:
    pet: DataclassPet
""",
            id="dataclass",
        ),
        pytest.param(
            """
from __future__ import annotations
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from tests.models import DataclassPet

class Owner(TypedDict):
    pet: DataclassPet
""",
            id="typed_dict",
        ),
        pytest.param(
            """
from __future__ import annotations
from typing import TYPE_CHECKING
import attrs

if TYPE_CHECKING:
    from tests.models import DataclassPet

@attrs.define
class Owner:
    pet: DataclassPet
""",
            id="attrs",
        ),
        pytest.param(
            """
from __future__ import annotations
from typing import TYPE_CHECKING
import msgspec

if TYPE_CHECKING:
    from tests.models import DataclassPet

class Owner(msgspec.Struct):
    pet: DataclassPet
""",
            id="struct",
            marks=pytest.mark.xfail(
                reason="msgspec.inspect resolves annotations internally without namespace support", strict=True
            ),
        ),
    ],
)
def test_nested_hints_resolved_with_signature_namespace(
    module_source: str, create_module: "Callable[[str], ModuleType]"
) -> None:
    module = create_module(module_source)

    @get("/owner", signature_namespace={"DataclassPet": DataclassPet})
    async def handler() -> module.Owner:  # type: ignore[name-defined]
        return module.Owner(pet=DataclassPet(name="doggo", age=2))

    schema = Litestar([handler]).openapi_schema.to_schema()

    assert "DataclassPet" in schema["components"]["schemas"]


def test_class_body_annotation_resolves_without_namespace(create_module: "Callable[[str], ModuleType]") -> None:
    module = create_module(
        """
from __future__ import annotations
from dataclasses import dataclass

@dataclass
class Foo:
    class Bar:
        pass

    bar: Bar
"""
    )

    schema = get_schema_for_field_definition(FieldDefinition.from_annotation(module.Foo))

    assert schema.properties is not None
    assert "bar" in schema.properties


def test_not_generating_examples_preserves_signature_namespace() -> None:
    creator = SchemaCreator(generate_examples=True, plugins=openapi_schema_plugins, signature_namespace={"Foo": int})

    assert creator.not_generating_examples.signature_namespace == {"Foo": int}


def test_reference_result_keeps_kwarg_metadata() -> None:
    creator = SchemaCreator(plugins=openapi_schema_plugins)
    result = creator.for_field_definition(
        FieldDefinition.from_kwarg(
            name="person",
            annotation=DataclassPerson,
            kwarg_definition=QueryParameter(title="A person", description="The person to greet"),
        )
    )

    assert isinstance(result, Schema)
    assert result.title == "A person"
    assert result.description == "The person to greet"
    assert result.all_of is not None
    assert len(result.all_of) == 1
    assert isinstance(result.all_of[0], Reference)


def test_reference_result_without_kwarg_metadata_stays_reference() -> None:
    creator = SchemaCreator(plugins=openapi_schema_plugins)
    result = creator.for_field_definition(FieldDefinition.from_kwarg(name="person", annotation=DataclassPerson))

    assert isinstance(result, Reference)


def test_reference_result_keeps_kwarg_metadata_on_subsequent_use() -> None:
    creator = SchemaCreator(plugins=openapi_schema_plugins)
    first = creator.for_field_definition(FieldDefinition.from_kwarg(name="a", annotation=DataclassPerson))
    second = creator.for_field_definition(
        FieldDefinition.from_kwarg(
            name="b", annotation=DataclassPerson, kwarg_definition=QueryParameter(description="second use")
        )
    )

    assert isinstance(first, Reference)
    assert isinstance(second, Schema)
    assert second.description == "second use"
    assert second.all_of is not None
    assert isinstance(second.all_of[0], Reference)


def test_union_of_enums() -> None:
    class Color(Enum):
        RED = "red"

    class Size(Enum):
        SMALL = "small"

    creator = SchemaCreator(plugins=openapi_schema_plugins)
    schema = creator.for_field_definition(FieldDefinition.from_annotation(Union[Color, Size]))

    assert isinstance(schema, Schema)
    assert schema.one_of is not None
    assert len(schema.one_of) == 2
    components = creator.schema_registry.generate_components_schemas()
    assert {tuple(v.enum or ()) for v in components.values()} == {("red",), ("small",)}


def test_dto_forbid_unknown_fields_documents_additional_properties() -> None:
    @dataclass
    class Inner:
        value: int

    @dataclass
    class Outer:
        inner: Inner

    @post("/forbid", dto=DataclassDTO[Annotated[Outer, DTOConfig(forbid_unknown_fields=True)]], return_dto=None)
    async def forbid(data: JSONBody[Outer]) -> None:
        return None

    @post("/allow", dto=DataclassDTO[Outer], return_dto=None)
    async def allow(data: JSONBody[Outer]) -> None:
        return None

    with create_test_client([forbid, allow]) as client:
        document = client.app.openapi_schema.to_schema()
        schemas = document["components"]["schemas"]

        def body_component(path: str) -> dict[str, Any]:
            ref = document["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"]
            return schemas[ref.rsplit("/", 1)[-1]]  # type: ignore[no-any-return]

        outer = body_component("/forbid")
        inner = schemas[outer["properties"]["inner"]["$ref"].rsplit("/", 1)[-1]]
        assert outer["additionalProperties"] is False
        assert inner["additionalProperties"] is False
        assert client.post("/forbid", json={"inner": {"value": 1, "unknown": 1}}).status_code == 400
        assert "additionalProperties" not in body_component("/allow")
        assert client.post("/allow", json={"inner": {"value": 1}, "unknown": 1}).status_code == 201


def test_ipaddress_formats_match_served_values() -> None:
    @dataclass
    class Addresses:
        address_v4: IPv4Address
        interface_v4: IPv4Interface
        network_v4: IPv4Network
        address_v6: IPv6Address
        interface_v6: IPv6Interface
        network_v6: IPv6Network

    @get("/")
    async def handler() -> Addresses:
        return Addresses(
            address_v4=IPv4Address("192.168.0.1"),
            interface_v4=IPv4Interface("192.168.0.1/24"),
            network_v4=IPv4Network("192.168.0.0/24"),
            address_v6=IPv6Address("2001:db8::1"),
            interface_v6=IPv6Interface("2001:db8::1/64"),
            network_v6=IPv6Network("2001:db8::/64"),
        )

    @get("/param")
    async def param_handler(network: FromQuery[IPv4Network]) -> None:
        return None

    with create_test_client([handler, param_handler]) as client:
        document = client.app.openapi_schema.to_schema()
        served = client.get("/").json()

    assert served == {
        "address_v4": "192.168.0.1",
        "interface_v4": "192.168.0.1/24",
        "network_v4": "192.168.0.0/24",
        "address_v6": "2001:db8::1",
        "interface_v6": "2001:db8::1/64",
        "network_v6": "2001:db8::/64",
    }
    assert document["components"]["schemas"]["test_ipaddress_formats_match_served_values.Addresses"]["properties"] == {
        "address_v4": {"type": "string", "format": "ipv4"},
        "interface_v4": {"type": "string", "format": "ipv4-cidr"},
        "network_v4": {"type": "string", "format": "ipv4-cidr"},
        "address_v6": {"type": "string", "format": "ipv6"},
        "interface_v6": {"type": "string", "format": "ipv6-cidr"},
        "network_v6": {"type": "string", "format": "ipv6-cidr"},
    }
    assert document["paths"]["/param"]["get"]["parameters"][0]["schema"] == {"type": "string", "format": "ipv4-cidr"}


def test_schema_dynamic_ref_and_anchor() -> None:
    schema = Schema(dynamic_anchor="node", properties={"child": Schema(dynamic_ref="#node")})

    assert schema.to_schema() == {"$dynamicAnchor": "node", "properties": {"child": {"$dynamicRef": "#node"}}}


def test_openapi_spec_repr_omits_defaults() -> None:
    assert repr(Operation()) == "Operation()"
    assert repr(Schema(title="foo", items=Schema(max_length=3))) == "Schema(items=Schema(max_length=3), title='foo')"
    assert repr(Schema(deprecated=False)) == "Schema(deprecated=False)"
    assert repr(OpenAPI(info=Info(title="foo", version="1"))) == (
        "OpenAPI(info=Info(title='foo', version='1'), servers=[Server(url='/')], components=Components(schemas={}))"
    )
    assert OpenAPI(info=Info(title="foo", version="1")).servers == [Server(url="/")]


def test_openapi_spec_repr_of_recursive_schema() -> None:
    schema = Schema(title="foo")
    schema.items = schema

    assert repr(schema) == "Schema(items=..., title='foo')"


def test_openapi_spec_repr_keeps_inherited_custom_repr() -> None:
    class Custom(Schema):
        def __repr__(self) -> str:
            return "custom"

    class Child(Custom):
        pass

    assert repr(Child()) == "custom"
