# pyright: reportUnnecessaryTypeIgnoreComment=false

import dataclasses
import datetime
import decimal
import enum
import json
import pathlib
import runpy
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Generic, Literal, Optional, TypeVar, Union, cast

import attrs
import msgspec
import pydantic
import pytest
from pydantic import (
    ConfigDict,
    Field,
    Json,
    RootModel,
    TypeAdapter,
    WithJsonSchema,
    computed_field,
    model_validator,
)
from pydantic.json_schema import (
    PydanticJsonSchemaWarning,
    SkipJsonSchema,
    models_json_schema,
)
from pydantic_core import core_schema
from typing_extensions import TypeAliasType, TypedDict

from litestar import Litestar, get, post
from litestar._openapi.schema_generation.library.converter import json_schema_to_spec
from litestar._openapi.schema_generation.schema import SchemaCreator
from litestar.datastructures import UploadFile
from litestar.dto import DataclassDTO, dto_field
from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.spec import Discriminator, Example, OpenAPIFormat, OpenAPIType, Reference, Schema
from litestar.params import Body, FromQuery, JSONBody, KwargDefinition, MultipartBody
from litestar.plugins import OpenAPISchemaPlugin
from litestar.plugins.pydantic import PydanticDTO, PydanticInitPlugin, PydanticPlugin, PydanticSchemaPlugin
from litestar.plugins.pydantic.plugins import schema as schema_module
from litestar.testing import TestClient
from litestar.typing import FieldDefinition
from litestar.utils.version import parse_version
from tests.helpers import (
    PREFIX,
    Wrapping,
    body_schema,
    components,
    normalise_json_schema,
    recursion_limit,
    response_schema,
    route,
)
from tests.unit.test_plugins.test_pydantic import pydantic_app, pydantic_document

T = TypeVar("T")


class Plain(pydantic.BaseModel):
    x: int


class Other(pydantic.BaseModel):
    y: str


class U(pydantic.BaseModel):
    user_name: str = Field(alias="userName")


class Outer(pydantic.BaseModel):
    u: U


class Page(pydantic.BaseModel, Generic[T]):
    items: list[T]


class Pets(RootModel[list[int]]):
    pass


class Aliased(pydantic.BaseModel):
    both: int = Field(alias="bothAlias")
    validation_only: int = Field(validation_alias="validationOnly")
    serialization_only: int = Field(serialization_alias="serializationOnly")


class NameOnly(pydantic.BaseModel):
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=False)

    user_name: str = Field(alias="userName")


class Blob(pydantic.BaseModel):
    data: bytes


class Scalars(pydantic.BaseModel):
    amount: decimal.Decimal
    at: datetime.datetime
    day: datetime.date
    clock: datetime.time
    span: datetime.timedelta
    ident: uuid.UUID


class S(msgspec.Struct):
    s: int


@attrs.define
class A:
    a: int


class Unknown:
    pass


class Hosts(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    struct: S
    attrs_class: A
    maybe: Optional[S] = None
    unknown: Unknown
    callback: Callable[[], int]


class Special(pydantic.BaseModel):
    x: int


class Opaque:
    pass


@dataclasses.dataclass
class SpecialDc:
    x: int


class SpecialTd(TypedDict):
    x: int


class HoldsSpecial(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: Special
    dc: SpecialDc
    td: SpecialTd
    many: list[SpecialDc]
    by_key: dict[str, SpecialTd]
    opaque: Opaque
    maybe: Optional[SpecialDc] = None


class CustomPlugin(OpenAPISchemaPlugin):
    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return field_definition.annotation in (Special, Opaque, SpecialDc, SpecialTd, Cat)

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        return Schema(type=OpenAPIType.STRING, description=field_definition.annotation.__name__)


class Named(pydantic.BaseModel):
    __schema_name__ = "IdContainer"

    id: int


class Holder(pydantic.BaseModel):
    named: Named


class NamedAliased(pydantic.BaseModel):
    __schema_name__ = "IdContainer"

    user_name: str = Field(alias="userName")


class NamedTitled(pydantic.BaseModel):
    __schema_name__ = "IdContainer"
    model_config = ConfigDict(title="T")

    id: int


class Color(enum.Enum):
    RED = "red"
    GREEN = "green"


class Paint(pydantic.BaseModel):
    color: Color = Color.RED


@dataclasses.dataclass
class DcPaint:
    color: Color


def model_extra(schema: dict[str, Any], cls: type[Any]) -> None:
    schema["description"] = f"{cls.__name__} described"


def field_extra(schema: dict[str, Any]) -> None:
    schema["examples"] = [42]


class ExtraDict(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"a": 1}]})

    a: int = Field(json_schema_extra=field_extra)


class ExtraCallable(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_extra=model_extra)

    a: int


class Computed(pydantic.BaseModel):
    a: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def double(self) -> int:
        return self.a * 2


class Cat(pydantic.BaseModel):
    kind: Literal["cat"]


class Dog(pydantic.BaseModel):
    kind: Literal["dog"]


class PicksPet(pydantic.BaseModel):
    pet: Annotated[Union[Cat, Dog], Field(discriminator="kind")]


class Node(pydantic.BaseModel):
    children: list["Node"] = []


class Lizard(pydantic.BaseModel):
    kind: Literal["reptile"]
    sub: Literal["lizard"]


class Snake(pydantic.BaseModel):
    kind: Literal["reptile"]
    sub: Literal["snake"]


class NestedPets(pydantic.BaseModel):
    pet: Annotated[Union[Cat, Annotated[Union[Lizard, Snake], Field(discriminator="sub")]], Field(discriminator="kind")]


class Product(pydantic.BaseModel):
    sku: str


class Line(pydantic.BaseModel):
    product: Product


class Order(pydantic.BaseModel):
    lines: list[Line]


ItemA = pydantic.create_model("Item", __module__="app.a", a=(int, ...))
ItemB = pydantic.create_model("Item", __module__="app.b", b=(str, ...))
Incomplete = pydantic.create_model("Incomplete", other=(cast("Any", "Later"), ...))


class SerializationOverride(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_mode_override="serialization")

    child: U


class ValidationOverride(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_mode_override="validation")

    child: U


@pydantic.dataclasses.dataclass
class Measure:
    value: int = Field(ge=0)


class StructRoot(RootModel[Any]):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    root: S


class HoldsStructRoot(pydantic.BaseModel):
    held: StructRoot


class NamedPerson(pydantic.BaseModel):
    __schema_name__ = "Person"

    user_name: str = Field(alias="userName")


class UCarrier(msgspec.Struct):
    u: U


class PersonCarrier(msgspec.Struct):
    person: NamedPerson


class UVia(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    carrier: UCarrier


class PersonVia(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    carrier: PersonCarrier


class NamedComputed(pydantic.BaseModel):
    __schema_name__ = "Person"

    a: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def double(self) -> int:
        return self.a * 2


@dataclasses.dataclass
class DcHolder:
    person: NamedComputed


class NamedExtraTitle(pydantic.BaseModel):
    __schema_name__ = "IdContainer"
    model_config = ConfigDict(json_schema_extra={"title": "From extra"})

    id: int


class InheritingPydanticPlugin(PydanticSchemaPlugin):
    pass


class PatchingPydanticPlugin(PydanticSchemaPlugin):
    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        schema = super().to_openapi_schema(field_definition, schema_creator)
        schema.description = "patched"
        return schema


class ReplacingPydanticPlugin(PydanticSchemaPlugin):
    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        if field_definition.annotation is Plain:
            return Schema(type=OpenAPIType.STRING, description="replaced")
        return super().to_openapi_schema(field_definition, schema_creator)


class HoldsPlain(pydantic.BaseModel):
    plain: Plain


@dataclasses.dataclass
class DcHoldsPlain:
    plain: Plain


@pydantic.dataclasses.dataclass
class PydanticFieldDefaults:
    undefined: int = Field(description="no default")
    described: int = Field(default=1, description="hi")
    factory: list[int] = Field(default_factory=list)


class Features(pydantic.BaseModel):
    extra_dict: ExtraDict
    extra_callable: ExtraCallable
    pet: Annotated[Union[Cat, Dog], Field(discriminator="kind")]
    node: Node
    page: Page[int]
    pets: Pets
    measure: Measure


@pytest.fixture()
def generator_inputs(monkeypatch: pytest.MonkeyPatch) -> list[list[tuple[Any, str]]]:
    calls: list[list[tuple[Any, str]]] = []
    original = pydantic.TypeAdapter.json_schemas

    def spy(inputs: Any, **kwargs: Any) -> Any:
        inputs = list(inputs)
        calls.append([(key, mode) for key, mode, _ in inputs])
        return original(inputs, **kwargs)

    monkeypatch.setattr(pydantic.TypeAdapter, "json_schemas", staticmethod(spy))
    return calls


@pytest.mark.parametrize("plugin", [PydanticSchemaPlugin(), InheritingPydanticPlugin(), PatchingPydanticPlugin()])
def test_models_are_always_deferred_to_pydantic_scalars_are_not(plugin: PydanticSchemaPlugin) -> None:
    creator = SchemaCreator(plugins=[plugin])

    for model in (Plain, Pets, Page[int]):
        result = plugin.to_openapi_schema(FieldDefinition.from_annotation(model), creator)
        assert isinstance(result, Reference)
        assert creator.schema_registry.is_library_reference(result)
    email = plugin.to_openapi_schema(FieldDefinition.from_annotation(pydantic.EmailStr), creator)
    assert isinstance(email, Schema)
    assert (email.type, email.format) == (OpenAPIType.STRING, OpenAPIFormat.EMAIL)


def test_subclass_overriding_to_openapi_schema_keeps_its_change() -> None:
    patched = pydantic_document(Plain, request=False, plugins=[PatchingPydanticPlugin()])
    assert components(patched) == components(pydantic_document(Plain, request=False))
    assert response_schema(patched) == {"$ref": f"{PREFIX}Plain", "description": "patched"}

    replaced = components(pydantic_document(HoldsPlain, request=False, plugins=[ReplacingPydanticPlugin()]))
    assert set(replaced) == {"HoldsPlain"}
    assert replaced["HoldsPlain"]["properties"] == {"plain": {"type": "string", "description": "replaced"}}


def test_pydantic_models_inside_dto_transfer_models_are_deferred() -> None:
    @get("/", return_dto=PydanticDTO[Plain], sync_to_thread=False)
    def handler() -> Plain:
        return Plain(x=1)

    @get("/holder", return_dto=DataclassDTO[DcHoldsPlain], sync_to_thread=False)
    def holder() -> DcHoldsPlain:
        return DcHoldsPlain(plain=Plain(x=1))

    schemas = components(Litestar([handler, holder]).openapi_schema.to_schema())

    assert set(schemas) == {"PlainResponseBody", "DcHoldsPlainResponseBody", "Plain"}
    assert schemas["PlainResponseBody"]["properties"] == {"x": {"type": "integer"}}
    assert schemas["DcHoldsPlainResponseBody"]["properties"] == {"plain": {"$ref": f"{PREFIX}Plain"}}
    assert schemas["Plain"] == components(pydantic_document(Plain, request=False))["Plain"]


class FieldExample(pydantic.BaseModel):
    x: int = Field(json_schema_extra={"example": 1})


def test_dto_route_keeps_the_model_json_schema_extra() -> None:
    @get("/dto", return_dto=PydanticDTO[FieldExample], sync_to_thread=False)
    def with_dto() -> FieldExample:
        return FieldExample(x=1)

    @get("/plain", sync_to_thread=False)
    def plain() -> FieldExample:
        return FieldExample(x=1)

    schemas = components(Litestar([with_dto, plain]).openapi_schema.to_schema())

    assert FieldExample.model_fields["x"].json_schema_extra == {"example": 1}
    assert schemas["FieldExampleResponseBody"]["properties"]["x"]["examples"] == [1]
    assert schemas["FieldExample"]["properties"]["x"] == {"example": 1, "title": "X", "type": "integer"}


def test_pydantic_dataclass_field_defaults_are_not_documented() -> None:
    schemas = components(pydantic_document(PydanticFieldDefaults, response=False))

    assert schemas["PydanticFieldDefaults"]["properties"] == {
        "undefined": {"type": "integer"},
        "described": {"type": "integer"},
        "factory": {"type": "array", "items": {"type": "integer"}},
    }


@pydantic.dataclasses.dataclass
class PydanticDataclass:
    a: Annotated[int, Field(ge=1)]
    b: Annotated[int, Field(alias="bee")] = 0


def test_pydantic_dataclass_constraint_and_alias_are_not_documented() -> None:
    schemas = components(pydantic_document(PydanticDataclass, response=False))

    assert schemas["PydanticDataclass"]["properties"] == {
        "a": {"type": "integer"},
        "b": {"type": "integer", "default": 0},
    }


def test_one_pydantic_call_per_mode(generator_inputs: list[list[tuple[Any, str]]]) -> None:
    # tests an optimisation: Pydantic generates the schemas of all models of a mode in one call
    assert Litestar([route(JSONBody[Plain], Plain, "/plain"), route(JSONBody[Other], Other, "/other")]).openapi_schema

    assert len(generator_inputs) == 2
    assert {frozenset(call) for call in generator_inputs} == {
        frozenset({(Plain, mode), (Other, mode)}) for mode in ("validation", "serialization")
    }


def test_mode_split_only_when_schemas_differ() -> None:
    plain = pydantic_document(Plain)
    assert components(plain) == {
        "Plain": {
            "properties": {"x": {"title": "X", "type": "integer"}},
            "required": ["x"],
            "title": "Plain",
            "type": "object",
        }
    }
    assert body_schema(plain) == response_schema(plain) == {"$ref": f"{PREFIX}Plain"}

    aliased = components(pydantic_document(U))
    assert aliased == {
        "U-Input": {
            "properties": {"userName": {"title": "Username", "type": "string"}},
            "required": ["userName"],
            "title": "U",
            "type": "object",
        },
        "U-Output": {
            "properties": {"user_name": {"title": "User Name", "type": "string"}},
            "required": ["user_name"],
            "title": "U",
            "type": "object",
        },
    }

    outer = pydantic_document(Outer)
    assert set(components(outer)) == {"Outer-Input", "Outer-Output", "U-Input", "U-Output"}
    assert components(outer)["Outer-Input"]["properties"] == {"u": {"$ref": f"{PREFIX}U-Input"}}
    assert components(outer)["Outer-Output"]["properties"] == {"u": {"$ref": f"{PREFIX}U-Output"}}
    assert body_schema(outer) == {"$ref": f"{PREFIX}Outer-Input"}
    assert response_schema(outer) == {"$ref": f"{PREFIX}Outer-Output"}


@pytest.mark.parametrize(
    "prefer_alias, response_keys",
    [
        (False, ["both", "validation_only", "serialization_only"]),
        (True, ["bothAlias", "validation_only", "serializationOnly"]),
    ],
)
def test_aliases_follow_runtime_per_mode(prefer_alias: bool, response_keys: list[str]) -> None:
    app = pydantic_app(Aliased, plugins=[PydanticPlugin(prefer_alias=prefer_alias)])
    schemas = components(app.openapi_schema.to_schema())

    assert list(schemas["Aliased-Input"]["properties"]) == ["bothAlias", "validationOnly", "serialization_only"]
    assert list(schemas["Aliased-Output"]["properties"]) == response_keys
    with TestClient(app) as client:
        response = client.post("/", json={"bothAlias": 1, "validationOnly": 2, "serialization_only": 3})
        assert response.status_code == 201
        assert list(response.json()) == response_keys


class AliasedComputed(pydantic.BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(alias="firstName")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def upper(self) -> str:
        return self.first_name.upper()


class SerializedAs(pydantic.BaseModel):
    value: int = Field(alias="a", serialization_alias="b")


@dataclasses.dataclass
class HoldsAliased:
    inner: AliasedComputed


class StructHoldsAliased(msgspec.Struct, rename="camel"):
    inner_value: AliasedComputed


class StrictTimestamp(pydantic.BaseModel):
    model_config = ConfigDict(strict=True)

    at: datetime.datetime


class ValidationAliasOnly(pydantic.BaseModel):
    value: int = Field(validation_alias="v")


@pydantic.dataclasses.dataclass
class AliasedPydanticDataclass:
    value: int = Field(alias="v")


def example_app(model: Any, response: bool = False) -> Litestar:
    def handler(data: Any) -> Any:
        return data if response else None

    handler.__annotations__ = {"data": JSONBody[model], "return": model if response else None}  # type: ignore[misc]
    return Litestar(
        [post("/", sync_to_thread=False)(handler)],
        openapi_config=OpenAPIConfig(title="t", version="1", create_examples=True),
    )


def keys_of(value: Any) -> set[str]:
    if isinstance(value, list):
        return {key for item in value for key in keys_of(item)}
    if isinstance(value, dict):
        return {key for name, item in value.items() for key in (name, *keys_of(item))}
    return set()


@pytest.mark.parametrize(
    ("model", "keys"),
    [
        (AliasedComputed, {"firstName"}),
        (list[AliasedComputed], {"firstName"}),
        (tuple[AliasedComputed, ...], {"firstName"}),
        (HoldsAliased, {"inner", "firstName"}),
        (StructHoldsAliased, {"innerValue", "firstName"}),
        (NameOnly, {"user_name"}),
        (StrictTimestamp, {"at"}),
    ],
)
def test_generated_input_examples_are_accepted_by_the_server(model: Any, keys: set[str]) -> None:
    with TestClient(example_app(model)) as client:
        examples = body_schema(client.get("/schema/openapi.json").json())["examples"]
        assert examples
        for example in examples:
            assert keys_of(example) == keys
            assert client.post("/", json=example).status_code == 201


@pytest.mark.parametrize("model", [ValidationAliasOnly, AliasedPydanticDataclass, list[ValidationAliasOnly]])
def test_no_example_where_polyfactory_cannot_build_the_model(model: Any) -> None:
    document = example_app(model, response=True).openapi_schema.to_schema()

    assert "examples" not in body_schema(document)
    assert "examples" not in response_schema(document)


@pytest.mark.parametrize(
    ("model", "input_examples", "response_keys"),
    [(AliasedComputed, True, {"first_name", "upper"}), (SerializedAs, False, {"value"})],
)
def test_generated_examples_keep_the_response_shape(model: Any, input_examples: bool, response_keys: set[str]) -> None:
    with TestClient(example_app(model, response=True)) as client:
        document = client.get("/schema/openapi.json").json()

    assert ("examples" in body_schema(document)) is input_examples
    assert [set(example) for example in response_schema(document)["examples"]] == [response_keys]


def test_scalar_fields_match_pydantic_per_mode() -> None:
    schemas = components(pydantic_document(Scalars))
    adapter = TypeAdapter(Scalars)

    assert schemas["Scalars-Input"] == adapter.json_schema(mode="validation")
    assert schemas["Scalars-Output"] == adapter.json_schema(mode="serialization")


def test_non_pydantic_fields_are_handed_back() -> None:
    with pytest.warns(LitestarWarning, match="core_schema.CallableSchema, so it is documented as any value"):
        document = pydantic_document(Hosts, response=False)

    assert components(document)["Hosts"]["properties"] == {
        "struct": {"$ref": f"{PREFIX}S"},
        "attrs_class": {"$ref": f"{PREFIX}A"},
        "maybe": {"anyOf": [{"$ref": f"{PREFIX}S"}, {"type": "null"}]},
        "unknown": {},
        "callback": {"title": "Callback"},
    }
    assert {"S", "A"} <= set(components(document))


class UploadForm(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    file: UploadFile
    opt: Optional[UploadFile] = None


def test_optional_upload_file_in_multipart_form_is_a_type_array() -> None:
    @post("/")
    async def handler(data: MultipartBody[UploadForm]) -> None:
        return None

    properties = components(Litestar([handler]).openapi_schema.to_schema())["UploadForm"]["properties"]

    assert properties["file"] == {"type": "string", "format": "binary", "contentMediaType": "application/octet-stream"}
    assert properties["opt"] == {**properties["file"], "type": ["string", "null"]}


def test_mixed_nesting_round_trip() -> None:
    schemas = components(pydantic_document(UVia, response=False))

    assert set(schemas) == {"UVia", "UCarrier", "U"}
    assert schemas["UVia"]["properties"] == {"carrier": {"$ref": f"{PREFIX}UCarrier"}}
    assert schemas["UCarrier"]["properties"] == {"u": {"$ref": f"{PREFIX}U"}}


def test_custom_plugin_keeps_precedence() -> None:
    special = pydantic_document(Special, response=False, plugins=[CustomPlugin()])

    assert body_schema(special) == {"type": "string", "description": "Special"}
    assert components(special) == {}


def test_model_and_class_claimed_by_a_custom_plugin_are_handed_back() -> None:
    document = pydantic_document(HoldsSpecial, plugins=[CustomPlugin()])

    properties = components(document)["HoldsSpecial"]["properties"]
    assert properties["model"] == {"type": "string", "description": "Special"}
    assert properties["opaque"] == {"type": "string", "description": "Opaque"}


def test_dataclass_and_typed_dict_claimed_by_a_custom_plugin_are_documented_by_pydantic() -> None:
    document = pydantic_document(HoldsSpecial, plugins=[CustomPlugin()])

    schemas = components(document)
    assert schemas["HoldsSpecial"]["properties"]["dc"] == {"$ref": f"{PREFIX}SpecialDc"}
    assert schemas["HoldsSpecial"]["properties"]["td"] == {"$ref": f"{PREFIX}SpecialTd"}
    assert schemas["SpecialDc"]["properties"] == {"x": {"type": "integer", "title": "X"}}
    assert schemas["SpecialTd"]["properties"] == {"x": {"type": "integer", "title": "X"}}


def test_discriminated_union_member_claimed_by_a_custom_plugin() -> None:
    schemas = components(pydantic_document(PicksPet, plugins=[CustomPlugin()]))

    assert set(schemas) == {"PicksPet", "Dog"}
    assert schemas["PicksPet"]["properties"]["pet"] == {
        "oneOf": [{"type": "string", "description": "Cat"}, {"$ref": f"{PREFIX}Dog"}],
        "discriminator": {"propertyName": "kind", "mapping": {"dog": f"{PREFIX}Dog"}},
        "title": "Pet",
    }


def test_plugin_wrapping_the_pydantic_plugin_keeps_the_root() -> None:
    wrapped = pydantic_document(Plain, plugins=[Wrapping(PydanticSchemaPlugin(), Plain)])

    assert wrapped == pydantic_document(Plain)


def test_component_names_and_titles() -> None:
    named = pydantic_document(Named, request=False)
    assert components(named) == {
        "IdContainer": {
            "properties": {"id": {"title": "Id", "type": "integer"}},
            "required": ["id"],
            "title": "IdContainer",
            "type": "object",
        }
    }
    assert response_schema(named) == {"$ref": f"{PREFIX}IdContainer"}

    holder = components(pydantic_document(Holder, request=False))
    assert set(holder) == {"Holder", "IdContainer"}
    assert holder["Holder"]["properties"] == {"named": {"$ref": f"{PREFIX}IdContainer"}}

    assert set(components(pydantic_document(NamedAliased))) == {"IdContainer-Input", "IdContainer-Output"}
    assert components(pydantic_document(NamedTitled, request=False))["IdContainer"]["title"] == "T"
    assert components(pydantic_document(NamedExtraTitle, request=False))["IdContainer"]["title"] == "From extra"

    keyed = Litestar(
        [route(JSONBody[Annotated[Plain, Body(schema_component_key="Account")]], Plain)]
    ).openapi_schema.to_schema()
    assert set(components(keyed)) == {"Account", "Plain"}
    assert components(keyed)["Account"] == components(keyed)["Plain"]
    assert body_schema(keyed) == {"$ref": f"{PREFIX}Account"}
    assert response_schema(keyed) == {"$ref": f"{PREFIX}Plain"}

    acc = Annotated[U, Body(schema_component_key="Acc")]
    keyed_aliased = Litestar([route(JSONBody[acc], U)]).openapi_schema.to_schema()
    assert set(components(keyed_aliased)) == {"Acc", "U"}
    assert body_schema(keyed_aliased) == {"$ref": f"{PREFIX}Acc"}
    assert list(components(keyed_aliased)["Acc"]["properties"]) == ["userName"]

    keyed_both = Litestar([route(JSONBody[acc], acc)]).openapi_schema.to_schema()
    assert set(components(keyed_both)) == {"Acc-Input", "Acc-Output"}
    assert body_schema(keyed_both) == {"$ref": f"{PREFIX}Acc-Input"}
    assert response_schema(keyed_both) == {"$ref": f"{PREFIX}Acc-Output"}


def test_same_named_classes_are_module_qualified() -> None:
    split = Litestar([route(JSONBody[ItemA], ItemB)]).openapi_schema.to_schema()
    assert components(split) == {
        "a_Item": {
            "properties": {"a": {"title": "A", "type": "integer"}},
            "required": ["a"],
            "title": "Item",
            "type": "object",
        },
        "b_Item": {
            "properties": {"b": {"title": "B", "type": "string"}},
            "required": ["b"],
            "title": "Item",
            "type": "object",
        },
    }
    assert body_schema(split) == {"$ref": f"{PREFIX}a_Item"}
    assert response_schema(split) == {"$ref": f"{PREFIX}b_Item"}

    shared = Litestar([route(JSONBody[ItemA], ItemB), route(JSONBody[ItemA], ItemA, "/a")]).openapi_schema.to_schema()
    assert set(components(shared)) == {"a_Item", "b_Item"}
    assert body_schema(shared, "/a") == response_schema(shared, "/a") == {"$ref": f"{PREFIX}a_Item"}


@pytest.mark.parametrize("model, expected", [(Order, {"Order", "Line", "Product"}), (Node, {"Node"})])
def test_identical_modes_share_one_component(model: Any, expected: set[str]) -> None:
    document = pydantic_document(model)

    assert set(components(document)) == expected
    assert body_schema(document) == response_schema(document) == {"$ref": f"{PREFIX}{model.__name__}"}


def test_nested_discriminated_union_keeps_its_one_of() -> None:
    app = pydantic_app(NestedPets, response=False)
    pet = components(app.openapi_schema.to_schema())["NestedPets"]["properties"]["pet"]

    assert "discriminator" not in pet
    assert pet["oneOf"] == [
        {"$ref": f"{PREFIX}Cat"},
        {
            "discriminator": {
                "mapping": {"lizard": f"{PREFIX}Lizard", "snake": f"{PREFIX}Snake"},
                "propertyName": "sub",
            },
            "oneOf": [{"$ref": f"{PREFIX}Lizard"}, {"$ref": f"{PREFIX}Snake"}],
        },
    ]
    with TestClient(app) as client:
        assert client.post("/", json={"pet": {"kind": "reptile", "sub": "snake"}}).status_code == 201


def child_keys(document: dict[str, Any], root: Any) -> list[str]:
    schemas = components(document)
    child = schemas[root["$ref"][len(PREFIX) :]]["properties"]["child"]
    return list(schemas[child["$ref"][len(PREFIX) :]]["properties"])


@pytest.mark.parametrize("model", [SerializationOverride, ValidationOverride])
def test_json_schema_mode_override_with_nested_models(model: Any) -> None:
    request_only = pydantic_document(model, response=False)
    assert child_keys(request_only, body_schema(request_only)) == ["userName"]

    response_only = pydantic_document(model, request=False)
    assert child_keys(response_only, response_schema(response_only)) == ["user_name"]

    app = pydantic_app(model)
    both = app.openapi_schema.to_schema()
    assert child_keys(both, body_schema(both)) == ["userName"]
    assert child_keys(both, response_schema(both)) == ["user_name"]
    with TestClient(app) as client:
        assert client.post("/", json={"child": {"userName": "a"}}).json() == {"child": {"user_name": "a"}}


def test_json_schema_mode_override_applies_to_its_model() -> None:
    class Override(Computed):
        model_config = ConfigDict(json_schema_mode_override="serialization")

    document = pydantic_document(Override)
    schemas = components(document)

    assert body_schema(document) == response_schema(document)
    assert [name for name in schemas if "Override" in name] == [
        "test_json_schema_mode_override_applies_to_its_model.Override"
    ]
    assert list(schemas["test_json_schema_mode_override_applies_to_its_model.Override"]["properties"]) == [
        "a",
        "double",
    ]


def test_incomplete_model_names_the_model() -> None:
    with pytest.raises(ImproperlyConfiguredException, match="Incomplete"):
        pydantic_document(Incomplete, response=False)


def test_incomplete_model_among_others_names_the_model() -> None:
    app = Litestar([route(JSONBody[Plain], None, "/plain"), route(JSONBody[Incomplete], None, "/incomplete")])

    with pytest.raises(ImproperlyConfiguredException, match="Cannot document .*Incomplete'>: "):
        app.openapi_schema.to_schema()


def test_model_with_wrap_validator_is_documented_as_a_model() -> None:
    class Checked(pydantic.BaseModel):
        x: int

        @model_validator(mode="wrap")
        @classmethod
        def check(cls, value: Any, handler: Any) -> Any:
            return handler(value)

    class Outer(pydantic.BaseModel):
        checked: Checked

    schemas = components(pydantic_document(Outer, response=False))

    # the name that Litestar gives the class
    prefix = "test_model_with_wrap_validator_is_documented_as_a_model"
    assert sorted(schemas) == [f"{prefix}.Checked", f"{prefix}.Outer"]
    assert schemas[f"{prefix}.Outer"]["properties"] == {"checked": {"$ref": f"{PREFIX}{prefix}.Checked"}}


PlainAlias = TypeAliasType("PlainAlias", Plain)


class WithAlias(pydantic.BaseModel):
    aliased: PlainAlias
    plain: Plain


@pytest.mark.skipif(
    parse_version(pydantic.VERSION) < (2, 14), reason="pydantic before 2.14 has no definition for an alias of a model"
)
def test_alias_of_model_is_a_component() -> None:
    schemas = components(pydantic_document(WithAlias, response=False))

    assert schemas["PlainAlias"] == {"allOf": [{"$ref": f"{PREFIX}Plain"}]}
    assert schemas["WithAlias"]["properties"] == {
        "aliased": {"$ref": f"{PREFIX}PlainAlias"},
        "plain": {"$ref": f"{PREFIX}Plain"},
    }


def test_example_of_pydantic_type_without_input_value_is_left_out() -> None:
    @get("/", sync_to_thread=False)
    def handler(email: FromQuery[pydantic.EmailStr], number: FromQuery[int]) -> None:
        return None

    app = Litestar([handler], openapi_config=OpenAPIConfig(title="t", version="1", create_examples=True))
    email, number = app.openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]

    assert email["schema"] == {"type": "string", "format": "email"}
    assert "examples" in number["schema"]


def test_enums_stay_litestar_components() -> None:
    @post("/", sync_to_thread=False)
    def paint(data: JSONBody[Paint], color: FromQuery[Color]) -> None:
        return None

    @post("/dc", sync_to_thread=False)
    def dc_paint(data: JSONBody[DcPaint]) -> None:
        return None

    app = Litestar([paint, dc_paint])
    document = app.openapi_schema.to_schema()
    schemas = components(document)

    assert set(schemas) == {"Color", "Paint", "DcPaint"}
    assert schemas["Color"] == {"type": "string", "enum": ["red", "green"], "title": "Color"}
    assert schemas["Paint"]["properties"] == {"color": {"allOf": [{"$ref": f"{PREFIX}Color"}], "default": "red"}}
    assert schemas["DcPaint"]["properties"] == {"color": {"$ref": f"{PREFIX}Color"}}
    with TestClient(app) as client:
        assert client.post("/?color=red", json={"color": "red"}).status_code == 201
        assert client.post("/?color=red", json={"color": "blue"}).status_code == 400


def test_model_level_features_pass_through() -> None:
    computed = components(pydantic_document(Computed))
    assert "double" not in computed["Computed-Input"]["properties"]
    assert computed["Computed-Output"]["properties"]["double"] == {
        "readOnly": True,
        "title": "Double",
        "type": "integer",
    }
    assert computed["Computed-Output"]["required"] == ["a", "double"]

    schemas = components(pydantic_document(Features, response=False))
    assert schemas["ExtraDict"]["examples"] == [{"a": 1}]
    assert schemas["ExtraDict"]["properties"]["a"] == {"examples": [42], "title": "A", "type": "integer"}
    assert schemas["ExtraCallable"]["description"] == "ExtraCallable described"
    assert schemas["Features"]["properties"]["pet"] == {
        "discriminator": {"mapping": {"cat": f"{PREFIX}Cat", "dog": f"{PREFIX}Dog"}, "propertyName": "kind"},
        "oneOf": [{"$ref": f"{PREFIX}Cat"}, {"$ref": f"{PREFIX}Dog"}],
        "title": "Pet",
    }
    assert schemas["Node"]["properties"]["children"]["items"] == {"$ref": f"{PREFIX}Node"}
    assert schemas["Features"]["properties"]["page"] == {"$ref": f"{PREFIX}Page_int_"}
    assert schemas["Pets"] == {"items": {"type": "integer"}, "title": "Pets", "type": "array"}
    assert schemas["Measure"]["properties"]["value"] == {"minimum": 0, "title": "Value", "type": "integer"}


def test_root_model_of_a_handed_back_type_keeps_its_component() -> None:
    top = pydantic_document(StructRoot, request=False)
    assert response_schema(top) == {"$ref": f"{PREFIX}StructRoot"}
    assert components(top)["StructRoot"] == {"allOf": [{"$ref": f"{PREFIX}S"}], "title": "StructRoot"}

    nested = components(pydantic_document(HoldsStructRoot, request=False))
    assert nested["HoldsStructRoot"]["properties"] == {"held": {"$ref": f"{PREFIX}StructRoot"}}
    assert nested["StructRoot"] == {"allOf": [{"$ref": f"{PREFIX}S"}], "title": "StructRoot"}


@pytest.mark.parametrize(
    "body, response, expected",
    [
        (UCarrier, U, {"UCarrier", "U-Input", "U-Output"}),
        (UVia, U, {"UVia", "UCarrier", "U-Input", "U-Output"}),
        (PersonCarrier, NamedPerson, {"PersonCarrier", "Person-Input", "Person-Output"}),
        (PersonVia, NamedPerson, {"PersonVia", "PersonCarrier", "Person-Input", "Person-Output"}),
        (DcHolder, NamedComputed, {"DcHolder", "Person-Input", "Person-Output"}),
    ],
)
def test_models_reached_in_later_rounds_share_one_pass(body: Any, response: Any, expected: set[str]) -> None:
    document = Litestar([route(JSONBody[body], response)]).openapi_schema.to_schema()  # type: ignore[misc]

    assert set(components(document)) == expected
    output = next(name for name in expected if name.endswith("-Output"))
    assert response_schema(document) == {"$ref": f"{PREFIX}{output}"}


class Money:
    def __init__(self, value: Any) -> None:
        self.value = value

    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
        return core_schema.no_info_plain_validator_function(
            lambda value: value if isinstance(value, Money) else Money(value),
            serialization=core_schema.plain_serializer_function_ser_schema(lambda money: str(money.value)),
        )


class MoneyPlugin(OpenAPISchemaPlugin):
    @staticmethod
    def is_plugin_supported_type(value: Any) -> bool:
        return value is Money

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        return Schema(type=OpenAPIType.STRING, description="money")


class Wallet(pydantic.BaseModel):
    amount: Money
    maybe: Optional[Money] = None


class AliasOnlySchemaPlugin(PydanticSchemaPlugin):
    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        return super().to_openapi_schema(field_definition, schema_creator)


class RefToComponent(pydantic.BaseModel):
    foo: Annotated[dict, WithJsonSchema({"$ref": "#/components/schemas/Foo"})]


class RefToLocalDefinition(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_extra={"$defs": {"X": {"type": "integer"}}})

    x: Annotated[int, WithJsonSchema({"$ref": "#/$defs/X"})]


class DtoFieldOnPlainRoute(pydantic.BaseModel):
    id: int = Field(default=0, json_schema_extra=dto_field("read-only"))  # type: ignore[arg-type]
    e: int = Field(default=1, json_schema_extra={**dto_field("read-only"), "examples": [1]})  # type: ignore[dict-item]


@pytest.mark.parametrize(
    "plugins, response_keys",
    [
        ([PydanticPlugin(prefer_alias=True), AliasOnlySchemaPlugin()], ["userName"]),
        ([AliasOnlySchemaPlugin(), PydanticPlugin(prefer_alias=True)], ["userName"]),
        ([PydanticInitPlugin(prefer_alias=True), AliasOnlySchemaPlugin()], ["userName"]),
    ],
)
def test_serialization_aliases_follow_the_serializing_plugin(plugins: list[Any], response_keys: list[str]) -> None:
    app = pydantic_app(U, plugins=plugins)
    document = app.openapi_schema.to_schema()

    output = components(document)[response_schema(document)["$ref"][len(PREFIX) :]]
    assert list(output["properties"]) == response_keys
    with TestClient(app) as client:
        assert list(client.post("/", json={"userName": "a"}).json()) == response_keys


def test_type_pydantic_cannot_describe_is_any_value() -> None:
    with pytest.warns(LitestarWarning, match="core_schema.PlainValidatorFunctionSchema .*documented as any value"):
        document = pydantic_document(Wallet, plugins=[MoneyPlugin()])

    assert components(document)["Wallet"]["properties"] == {
        "amount": {"title": "Amount"},
        "maybe": {"anyOf": [{}, {"type": "null"}], "title": "Maybe"},
    }


@pytest.mark.parametrize("model", [RefToComponent, RefToLocalDefinition])
def test_unresolvable_json_schema_reference_names_the_model(model: type[pydantic.BaseModel]) -> None:
    with pytest.raises(ImproperlyConfiguredException, match=model.__name__):
        pydantic_document(model, response=False)


def test_dto_field_metadata_is_left_out_silently(recwarn: pytest.WarningsRecorder) -> None:
    schema = components(pydantic_document(DtoFieldOnPlainRoute, response=False))["DtoFieldOnPlainRoute"]

    assert schema["properties"] == {
        "id": {"type": "integer", "title": "Id", "default": 0},
        "e": {"type": "integer", "title": "E", "default": 1, "examples": [1]},
    }
    assert not [warning for warning in recwarn if issubclass(warning.category, LitestarWarning)]


def test_subclass_defining_the_removed_for_pydantic_model_hook_warns() -> None:
    with pytest.warns(LitestarWarning, match="for_pydantic_model") as recorded:

        class Legacy(PydanticSchemaPlugin):
            def for_pydantic_model(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
                return Schema()

    assert [warning.filename for warning in recorded] == [__file__]


class NoJsonSchema:
    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
        return core_schema.any_schema()

    @classmethod
    def __get_pydantic_json_schema__(cls, schema: Any, handler: Any) -> Any:
        raise pydantic.PydanticInvalidForJsonSchema("no JSON schema")


class HoldsNoJsonSchema(pydantic.BaseModel):
    value: NoJsonSchema


class SkipsInvalid(pydantic.BaseModel):
    a: SkipJsonSchema[Optional[HoldsNoJsonSchema]] = None
    b: SkipJsonSchema[Optional[HoldsNoJsonSchema]] = None
    c: int = 0


def test_invalid_definition_nothing_references_is_left_out() -> None:
    schemas = components(pydantic_document(SkipsInvalid, response=False))

    assert schemas == {
        "SkipsInvalid": {
            "type": "object",
            "properties": {"c": {"type": "integer", "default": 0, "title": "C"}},
            "title": "SkipsInvalid",
        }
    }


def test_url_types_that_are_not_classes_are_left_out_of_the_supported_types(monkeypatch: pytest.MonkeyPatch) -> None:
    url_alias = Annotated[pydantic.AnyUrl, pydantic.UrlConstraints(allowed_schemes=["http", "https"])]
    monkeypatch.setattr(pydantic.networks, "HttpUrl", url_alias)
    monkeypatch.setattr(pydantic.networks, "AnyHttpUrl", url_alias)

    plugin = runpy.run_path(str(schema_module.__file__))["PydanticSchemaPlugin"]

    assert not plugin.is_plugin_supported_type(dict)
    assert plugin.is_plugin_supported_type(pydantic.AnyUrl)


class StructItem(msgspec.Struct):
    a: int


class StructPage(msgspec.Struct, Generic[T]):
    items: list[T]


PagesOf = TypeAliasType("PagesOf", list[StructPage[T]], type_params=(T,))
ItemAlias = TypeAliasType("ItemAlias", StructItem)
STRUCTS = ConfigDict(arbitrary_types_allowed=True)


def test_generic_class_in_model_has_no_type_arguments() -> None:
    model = pydantic.create_model("HoldsPage", __config__=STRUCTS, value=(StructPage[int], ...))

    schemas = components(pydantic_document(model, request=False))

    assert set(schemas) == {"HoldsPage", "StructPage"}
    assert schemas["HoldsPage"]["properties"]["value"] == {"$ref": f"{PREFIX}StructPage"}
    assert schemas["StructPage"]["properties"] == {"items": {"type": "array"}}


def test_different_parametrisations_in_one_field_fall_back_to_the_class() -> None:
    model = pydantic.create_model(
        "HoldsMixedPages", __config__=STRUCTS, value=(tuple[PagesOf[StructItem], StructPage[int]], ...)
    )

    schemas = components(pydantic_document(model, response=False))

    assert set(schemas) == {"HoldsMixedPages", "PagesOf_StructItem_", "StructPage"}
    assert schemas["HoldsMixedPages"]["properties"]["value"]["prefixItems"] == [
        {"$ref": f"{PREFIX}PagesOf_StructItem_"},
        {"$ref": f"{PREFIX}StructPage"},
    ]


@pytest.mark.parametrize(
    "annotation, reference",
    [
        (ItemAlias, "StructItem"),
    ],
)
def test_aliases_of_handed_back_classes_reference_their_component(annotation: Any, reference: str) -> None:
    model = pydantic.create_model("HoldsClassAlias", __config__=STRUCTS, value=(annotation, ...))

    schemas = components(pydantic_document(model, response=False))

    assert schemas["HoldsClassAlias"]["properties"] == {"value": {"$ref": f"{PREFIX}{reference}"}}
    assert schemas["StructItem"] == {
        "type": "object",
        "properties": {"a": {"type": "integer"}},
        "required": ["a"],
        "title": "StructItem",
    }


def test_schema_plugin_prefer_alias_warns_and_is_ignored() -> None:
    with pytest.warns(LitestarWarning, match="PydanticPlugin or PydanticInitPlugin"):
        plugin = PydanticSchemaPlugin(prefer_alias=True)
    app = pydantic_app(U, plugins=[plugin])
    document = app.openapi_schema.to_schema()

    assert list(components(document)["U-Output"]["properties"]) == ["user_name"]
    with TestClient(app) as client:
        assert list(client.post("/", json={"userName": "a"}).json()) == ["user_name"]


class DecStruct(msgspec.Struct):
    d: decimal.Decimal


class HoldsDecStruct(pydantic.BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    s: DecStruct


@dataclasses.dataclass
class DecStructDTOModel:
    name: str
    s: DecStruct


@pytest.mark.parametrize("order", [pytest.param(1, id="dto-first"), pytest.param(-1, id="dto-last")])
def test_dto_routes_leave_structs_nested_in_pydantic_models_unchanged(order: int) -> None:
    @post("/dto", dto=DataclassDTO[DecStructDTOModel], sync_to_thread=False)
    def dto(data: JSONBody[DecStructDTOModel]) -> DecStructDTOModel:
        return data

    plain = Litestar([route(JSONBody[HoldsDecStruct], HoldsDecStruct, "/plain")]).openapi_schema.to_schema()
    routes = [dto, route(JSONBody[HoldsDecStruct], HoldsDecStruct, "/plain")]

    document = Litestar(routes[::order]).openapi_schema.to_schema()

    assert document["paths"]["/plain"] == plain["paths"]["/plain"]
    assert {name: components(document)[name] for name in components(plain)} == components(plain)


def link_chain(length: int) -> Any:
    model: Any = int
    for index in reversed(range(length)):
        model = pydantic.create_model(f"Link{index}", next=(cast("Any", Optional[model]), None))
    return model


def test_deeply_nested_models_need_a_higher_recursion_limit() -> None:
    model = link_chain(100)

    with pytest.raises(ImproperlyConfiguredException, match="pydantic exceeded the maximum recursion depth"):
        pydantic_document(model, response=False)
    with recursion_limit(5000):
        assert len(components(pydantic_document(model, response=False))) == 100


class ConverterCat(pydantic.BaseModel):
    kind: Literal["cat"]
    lives: int = 9


class ConverterDog(pydantic.BaseModel):
    kind: Literal["dog"]


class PydanticModel(pydantic.BaseModel):
    """doc"""

    model_config = pydantic.ConfigDict(title="PT", json_schema_extra={"examples": [{}]})
    a: Annotated[int, Field(gt=0, le=10, multiple_of=2, description="d", title="T", deprecated=True)] = 1
    s: Annotated[str, Field(min_length=1, max_length=3, pattern="^a")]
    items_: Annotated[list[int], Field(min_length=1, max_length=4)]
    st: set[int]
    fs: frozenset[str]
    tup: tuple[int, str]
    var: tuple[int, ...]
    d: dict[str, int]
    pd: dict[Annotated[str, Field(pattern="^x")], int]
    o: Optional["PydanticModel"] = None
    u: Union[int, str]
    lit: Literal["a", 1]
    colour: Color
    pet: Annotated[Union[ConverterCat, ConverterDog], Field(discriminator="kind")]
    j: Json[list[int]]
    b: bytes
    dec: decimal.Decimal
    dt: datetime.datetime
    tm: datetime.time
    td: datetime.timedelta
    uid: uuid.UUID
    date: datetime.date
    any_: Any
    none: None
    f: float = Field(ge=0.0, lt=1.0)
    ro: int = Field(default=1, json_schema_extra={"readOnly": True})
    al: int = Field(alias="AL", default=0)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def c(self) -> int:
        return 1


CONVERTER_DEFS = models_json_schema(
    [(PydanticModel, "validation"), (PydanticModel, "serialization")], ref_template="#/$defs/{model}"
)[1]["$defs"]


@pytest.mark.parametrize("name", sorted(CONVERTER_DEFS))
def test_converter_round_trips_pydantic_output(name: str) -> None:
    definition = CONVERTER_DEFS[name]
    dropped: set[str] = set()
    discriminators: list[Discriminator] = []

    schema = json_schema_to_spec(definition, lookup_ref=Reference, dropped=dropped, discriminators=discriminators)
    for discriminator in discriminators:
        discriminator.mapping = {
            value: reference.ref for value, reference in cast("Any", discriminator.mapping).items()
        }

    assert schema.to_schema() == normalise_json_schema(definition)
    assert not dropped


class ExtraKeysModel(pydantic.BaseModel):
    model_config = ConfigDict(json_schema_extra={"externalDocs": {"url": "https://example.org"}, "$comment": "m"})
    a: int = Field(alias="A", json_schema_extra={"$comment": "f", "x-order": 1})


def test_unsupported_keys_are_dropped_with_one_warning_per_model_and_key() -> None:
    with pytest.warns(LitestarWarning) as record:
        document = pydantic_document(ExtraKeysModel)

    keys = ["$comment", "externalDocs", "x-order"]
    assert sorted(str(warning.message) for warning in record) == [
        f"The JSON schema key {key!r} of 'ExtraKeysModel' cannot be represented in the OpenAPI document and is dropped"
        for key in keys
    ]
    assert not [key for key in keys if key in json.dumps(document)]


class PLeaf(pydantic.BaseModel):
    a: int


class SLeaf(msgspec.Struct):
    a: int


class SOuter(msgspec.Struct):
    p: PLeaf


@dataclasses.dataclass
class DOuter:
    p: PLeaf


class POuter(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(arbitrary_types_allowed=True)
    s: SLeaf


class PComputed(pydantic.BaseModel):
    a: int

    @computed_field  # type: ignore[prop-decorator]
    @property
    def double(self) -> int:
        return 2 * self.a


class SHoldsComputed(msgspec.Struct):
    p: PComputed


@pytest.mark.parametrize(("outer", "inner"), [(SOuter, PLeaf), (DOuter, PLeaf), (POuter, SLeaf)])
def test_cross_library_nesting_without_a_mode_difference_is_not_split(outer: Any, inner: Any) -> None:
    doc = Litestar([route(JSONBody[outer], outer)]).openapi_schema.to_schema()  # type: ignore[misc]
    schemas = components(doc)
    ref = {"$ref": f"{PREFIX}{outer.__name__}"}

    assert set(schemas) == {outer.__name__, inner.__name__}
    assert body_schema(doc) == response_schema(doc) == ref
    assert list(schemas[outer.__name__]["properties"].values()) == [{"$ref": f"{PREFIX}{inner.__name__}"}]


def test_cross_library_mode_difference_splits_the_referrer() -> None:
    doc = Litestar([route(JSONBody[SHoldsComputed], SHoldsComputed)]).openapi_schema.to_schema()
    schemas = components(doc)

    assert set(schemas) == {"SHoldsComputed-Input", "SHoldsComputed-Output", "PComputed-Input", "PComputed-Output"}
    assert body_schema(doc) == {"$ref": f"{PREFIX}SHoldsComputed-Input"}
    assert response_schema(doc) == {"$ref": f"{PREFIX}SHoldsComputed-Output"}
    for suffix in ("-Input", "-Output"):
        assert schemas[f"SHoldsComputed{suffix}"]["properties"]["p"] == {"$ref": f"{PREFIX}PComputed{suffix}"}


class Item(msgspec.Struct):
    a: int


def returning(annotation: Any, path: str) -> Any:
    def handler() -> Any:
        return None

    handler.__annotations__ = {"return": annotation}
    return get(path, sync_to_thread=False)(handler)


ChainItemA = dataclasses.make_dataclass("Item", [("a", int)])
ChainItemA.__module__ = "pkg.a"
ChainItemB = dataclasses.make_dataclass("Item", [("b", int)])
ChainItemB.__module__ = "pkg.b"
ChainTail = msgspec.defstruct("ChainTail", [("item", ChainItemB)])
ChainMiddle = pydantic.create_model(
    "ChainMiddle", __config__=pydantic.ConfigDict(arbitrary_types_allowed=True), tail=(ChainTail, ...)
)
ChainHead = msgspec.defstruct("ChainHead", [("item", ChainItemA), ("middle", ChainMiddle)])


@dataclasses.dataclass
class SharedDataclass:
    x: int


class HoldsSharedDataclass(pydantic.BaseModel):
    shared: SharedDataclass


def test_dataclass_in_model_and_on_its_own_has_two_components() -> None:
    doc = Litestar(
        [returning(HoldsSharedDataclass, "/model"), returning(SharedDataclass, "/dataclass")]
    ).openapi_schema.to_schema()
    schemas = components(doc)

    assert set(schemas) == {"HoldsSharedDataclass", "SharedDataclass", "SharedDataclass_2"}
    assert response_schema(doc, "/dataclass", method="get") == {"$ref": f"{PREFIX}SharedDataclass"}
    assert schemas["SharedDataclass"]["properties"] == {"x": {"type": "integer"}}
    assert schemas["HoldsSharedDataclass"]["properties"] == {"shared": {"$ref": f"{PREFIX}SharedDataclass_2"}}
    assert schemas["SharedDataclass_2"]["properties"] == {"x": {"type": "integer", "title": "X"}}


@dataclasses.dataclass
class Upload:
    size: pydantic.ByteSize
    # msgspec cannot encode the default to JSON, so Litestar documents the class
    path: pathlib.Path = pathlib.Path("/srv")


def test_class_litestar_documents_with_two_schemas_is_split() -> None:
    schemas = components(pydantic_document(Upload))

    assert schemas["Upload-Output"]["properties"]["size"] == {"type": "integer", "minimum": 0}


@dataclasses.dataclass
class Box(Generic[T]):
    value: T


class HoldsBoxes(pydantic.BaseModel):
    ints: Box[int]
    strs: Box[str]


def test_generic_dataclass_in_model_has_a_component_per_type_arguments() -> None:
    schemas = components(pydantic_document(HoldsBoxes, request=False))

    assert schemas["HoldsBoxes"]["properties"] == {
        "ints": {"$ref": f"{PREFIX}Box_int_"},
        "strs": {"$ref": f"{PREFIX}Box_str_"},
    }
    assert schemas["Box_int_"]["properties"] == {"value": {"type": "integer", "title": "Value"}}
    assert schemas["Box_str_"]["properties"] == {"value": {"type": "string", "title": "Value"}}


def ids_alias(item: Any) -> Any:
    return cast("Any", TypeAliasType)("Ids", list[item])


HoldsIntIds = pydantic.create_model("HoldsIntIds", ids=(ids_alias(int), ...))
HoldsStrIds = pydantic.create_model("HoldsStrIds", ids=(ids_alias(str), ...))


def test_type_aliases_with_one_name_are_two_components() -> None:
    # pydantic is called for the parameter when that is created, and later for the body. it names both aliases 'Ids'
    @post("/", sync_to_thread=False)
    def handler(first: FromQuery[HoldsIntIds], data: JSONBody[HoldsStrIds]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    schemas = components(Litestar([handler]).openapi_schema.to_schema())

    int_ids = schemas["HoldsIntIds"]["properties"]["ids"]["$ref"].removeprefix(PREFIX)
    str_ids = schemas["HoldsStrIds"]["properties"]["ids"]["$ref"].removeprefix(PREFIX)
    assert schemas[int_ids] == {"type": "array", "items": {"type": "integer"}}
    assert schemas[str_ids] == {"type": "array", "items": {"type": "string"}}


def test_cross_library_chain_documents_every_model() -> None:
    document = Litestar([returning(ChainHead, "/")]).openapi_schema.to_schema()

    assert set(components(document)) == {"ChainHead", "ChainMiddle", "ChainTail", "a_Item", "b_Item"}


class KwargModel(pydantic.BaseModel):
    a: Annotated[int, KwargDefinition(title="A", description="a", examples=[Example(value=1)], ge=1)]
    when: Annotated[datetime.date, KwargDefinition(examples=[Example(value=datetime.date(2024, 1, 2))])]
    native: Annotated[int, KwargDefinition(description="kwarg"), pydantic.Field(description="pydantic")]


@pytest.mark.parametrize("version", ["2.10.6", "2.9.0"])
def test_documenting_a_model_requires_pydantic_2_11(version: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pydantic, "VERSION", version)

    with pytest.raises(
        ImproperlyConfiguredException, match=rf"requires pydantic 2\.11 or later, but pydantic {version}"
    ):
        pydantic_document(KwargModel)


def test_old_pydantic_documents_apps_without_pydantic_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pydantic, "VERSION", "2.10.6")

    assert components(pydantic_document(SpecialDc))["SpecialDc"]["properties"] == {"x": {"type": "integer"}}


def test_bytes_default_that_is_not_text_is_left_out() -> None:
    class Blob(pydantic.BaseModel):
        raw: bytes = b"\xff\x00"
        text: bytes = b"ok"

    with pytest.warns(PydanticJsonSchemaWarning, match="not JSON serializable"):
        schema = components(pydantic_app(Blob, request=False).openapi_schema.to_schema())[
            "test_bytes_default_that_is_not_text_is_left_out.Blob"
        ]

    assert "default" not in schema["properties"]["raw"]
    assert schema["properties"]["text"]["default"] == "ok"
