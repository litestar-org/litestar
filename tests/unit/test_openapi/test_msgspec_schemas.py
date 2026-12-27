# pyright: reportUnnecessaryTypeIgnoreComment=false

import dataclasses
import decimal
import enum
import sys
from collections import deque
from collections.abc import Iterable
from ipaddress import IPv4Address
from pathlib import Path
from re import Pattern
from typing import Annotated, Any, Generic, NamedTuple, NotRequired, Optional, TypedDict, TypeVar, Union, cast

import attrs
import msgspec
import pydantic
import pytest
from msgspec import Meta

from litestar import Litestar, get, post
from litestar._openapi.schema_generation.plugins import openapi_schema_plugins
from litestar._openapi.schema_generation.plugins.dataclass import DataclassSchemaPlugin
from litestar._openapi.schema_generation.plugins.struct import StructSchemaPlugin
from litestar._openapi.schema_generation.plugins.typed_dict import TypedDictSchemaPlugin
from litestar._openapi.schema_generation.schema import SchemaCreator
from litestar.datastructures import UploadFile
from litestar.dto import DataclassDTO, MsgspecDTO
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi.spec import Reference, Schema
from litestar.openapi.spec.enums import OpenAPIFormat, OpenAPIType
from litestar.params import Body, FromQuery, JSONBody
from litestar.plugins import OpenAPISchemaPlugin
from litestar.plugins.attrs import AttrsSchemaPlugin
from litestar.testing import TestClient
from litestar.typing import FieldDefinition
from tests.helpers import (
    PREFIX,
    Wrapping,
    body_schema,
    components,
    document,
    normalise_json_schema,
    response_schema,
)
from tests.models import DataclassPerson

T = TypeVar("T")


@dataclasses.dataclass
class DcChild:
    n: Annotated[int, Meta(ge=0)]


@dataclasses.dataclass
class DcModel:
    name: Annotated[str, Meta(min_length=1, max_length=5, description="name")]
    child: DcChild
    tags: Annotated[list[str], Meta(max_length=3)] = dataclasses.field(default_factory=list)
    note: Optional[str] = None


class StChild(msgspec.Struct):
    n: Annotated[float, Meta(lt=1.5)]


class StModel(msgspec.Struct, rename="camel", forbid_unknown_fields=True):
    user_name: Annotated[str, Meta(pattern="^a")]
    child: StChild
    max_count: Annotated[int, Meta(le=10)] = 3
    maybe_child: Optional[StChild] = None


class TdChild(TypedDict):
    n: Annotated[int, Meta(multiple_of=2)]


class TdModel(TypedDict):
    name: Annotated[str, Meta(max_length=3)]
    child: TdChild
    note: NotRequired[str]


@attrs.define
class AtChild:
    n: Annotated[int, Meta(gt=0)]


@attrs.define
class AtModel:
    name: Annotated[str, Meta(min_length=2)]
    child: AtChild
    count: int = 1


class Computed(pydantic.BaseModel):
    a: int

    @pydantic.computed_field  # type: ignore[prop-decorator]
    @property
    def b(self) -> int:
        return self.a


@dataclasses.dataclass
class SplitInner:
    computed: Computed


@dataclasses.dataclass
class SplitPlain:
    x: int


@dataclasses.dataclass
class SplitOuter:
    inner: SplitInner
    plain: SplitPlain


class Cat(msgspec.Struct, tag=True):
    computed: Computed


class Dog(msgspec.Struct, tag=True):
    name: str


class Owner(msgspec.Struct):
    pet: Union[Cat, Dog]


@dataclasses.dataclass
class Data:
    v: int


@dataclasses.dataclass
class NamedModel:
    __schema_name__ = "Named"
    v: int


@dataclasses.dataclass
class Holder:
    named: NamedModel


@dataclasses.dataclass
class NamedSplit:
    __schema_name__ = "Named"
    computed: Computed


@dataclasses.dataclass
class Files:
    path: Path
    ip: IPv4Address
    pattern: Pattern[str]
    upload: Optional[UploadFile]
    described: Annotated[UploadFile, Meta(description="f")]


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


@dataclasses.dataclass
class Paint:
    color: Color = Color.RED


class Money:
    pass


class MoneyPlugin(OpenAPISchemaPlugin):
    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return field_definition.annotation is Money

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        return Schema(type=OpenAPIType.STRING, format=cast("OpenAPIFormat", "money"))


@dataclasses.dataclass
class SpecialChild:
    x: int


@dataclasses.dataclass
class Special:
    child: SpecialChild


class SpecialPlugin(DataclassSchemaPlugin):
    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return field_definition.annotation is Special

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        return Schema(type=OpenAPIType.STRING)


class PModel(pydantic.BaseModel):
    p: int


@dataclasses.dataclass
class WithPydantic:
    model: PModel


@dataclasses.dataclass
class UnionA:
    a: int


@dataclasses.dataclass
class UnionB:
    b: str


@dataclasses.dataclass
class WithModelUnion:
    ab: Union[UnionA, UnionB]


@dataclasses.dataclass
class Hidden:
    h: int


@dataclasses.dataclass
class WithHidden:
    hidden: "HiddenAlias"  # type: ignore[name-defined]  # noqa: F821


MONEY = Money()


@dataclasses.dataclass
class DcDefaults:
    root: Path = Path("/srv")
    money: Money = MONEY


class StDefaults(msgspec.Struct):
    root: Path = Path("/srv")
    money: Money = MONEY


@dataclasses.dataclass
class G(Generic[T]):
    v: T


class StG(msgspec.Struct, Generic[T]):
    v: T


def item_class(module: str, field: str) -> Any:
    item = dataclasses.make_dataclass("Item", [(field, int)])
    item.__module__ = module
    return item


ItemA = item_class("pkg.a", "a")
ItemB = item_class("pkg.b", "b")
SameA = item_class("pkg.same", "a")
SameB = item_class("pkg.same", "b")


class User(msgspec.Struct):
    id: int


class UserOut(msgspec.Struct):
    __schema_name__ = "User"
    user: User


@dataclasses.dataclass
class UserWrapper:
    __schema_name__ = "User"
    user: User


class KeyInner(msgspec.Struct):
    id: int


class KeyOuter(msgspec.Struct):
    inner: KeyInner


SpecialItem = item_class("pkg.special", "s")
SpecialItem.__schema_name__ = "Special"
HoldsSpecialAndItem = msgspec.defstruct("HoldsSpecialAndItem", [("special", SpecialItem), ("item", ItemB)])
ClaimedHolder = msgspec.defstruct("ClaimedHolder", [("item", ItemB)])
HoldsItemAndClaimed = msgspec.defstruct("HoldsItemAndClaimed", [("item", ItemA), ("claimed", ClaimedHolder)])


class NT(NamedTuple):
    a: int
    b: str


@dataclasses.dataclass
class WithNamedTuple:
    nt: NT


def patching(plugin_type: Any) -> OpenAPISchemaPlugin:
    class Patching(plugin_type):  # type: ignore[misc]
        def to_openapi_schema(
            self, field_definition: FieldDefinition, schema_creator: SchemaCreator
        ) -> Schema | Reference:
            reference = super().to_openapi_schema(field_definition, schema_creator)
            schema_creator.schema_registry.from_reference(reference).schema.description = "patched"
            return reference  # type: ignore[no-any-return]

    return Patching()


class Claiming(OpenAPISchemaPlugin):
    def __init__(self, claimed: Any) -> None:
        self.claimed = claimed

    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return field_definition.annotation is self.claimed

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
        return Schema(type=OpenAPIType.STRING, description=self.claimed.__name__)


class HoldsClaimed(msgspec.Struct):
    special: Special
    money: Money
    by_key: dict[str, Special]
    maybe: Optional[Special] = None


@dataclasses.dataclass
class WithAttrs:
    model: AtModel


class BaseStruct(msgspec.Struct):
    __schema_name__ = "BaseName"
    x: int


class ChildStruct(BaseStruct):
    y: str


def round_trip(model: Any) -> Any:
    @post("/", sync_to_thread=False, signature_namespace={"model": model})
    def handler(data: JSONBody[model]) -> model:  # pyright: ignore[reportInvalidTypeForm]
        return data

    return handler


def body_only(model: Any, path: str = "/") -> Any:
    @post(path, sync_to_thread=False, signature_namespace={"model": model})
    def handler(data: JSONBody[model]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    return handler


@pytest.mark.parametrize(
    "model",
    [
        StModel,
        DcModel,
        TdModel,
        AtModel,
    ],
)
def test_models_match_msgspec_output(model: Any) -> None:
    doc = document([body_only(model)], plugins=(AttrsSchemaPlugin(),))

    expected = msgspec.json.schema_components([model], ref_template=f"{PREFIX}{{name}}")[1]
    assert components(doc) == normalise_json_schema(expected)
    assert body_schema(doc) == {"$ref": f"{PREFIX}{model.__name__}"}


@pytest.mark.parametrize("create_examples", [False, True])
def test_mode_independent_model_is_shared(create_examples: bool) -> None:
    doc = document([round_trip(DataclassPerson)], create_examples=create_examples)
    ref = {"$ref": f"{PREFIX}DataclassPerson"}

    for schema in (body_schema(doc), response_schema(doc)):
        assert bool(schema.pop("examples", None)) is create_examples
        assert schema == ({"allOf": [ref]} if create_examples else ref)
    assert {"DataclassPerson", "DataclassPet"} <= components(doc).keys()
    assert "examples" not in components(doc)["DataclassPerson"]
    assert not any(name.endswith(("-Input", "-Output")) for name in components(doc))


def test_mode_dependent_def_and_its_referrers_are_split() -> None:
    doc = document([round_trip(SplitOuter)])
    schemas = components(doc)

    assert set(schemas) == {
        "SplitOuter-Input",
        "SplitOuter-Output",
        "SplitInner-Input",
        "SplitInner-Output",
        "SplitPlain",
        "Computed-Input",
        "Computed-Output",
    }
    assert body_schema(doc) == {"$ref": f"{PREFIX}SplitOuter-Input"}
    assert response_schema(doc) == {"$ref": f"{PREFIX}SplitOuter-Output"}
    assert schemas["SplitOuter-Input"]["properties"] == {
        "inner": {"$ref": f"{PREFIX}SplitInner-Input"},
        "plain": {"$ref": f"{PREFIX}SplitPlain"},
    }
    assert schemas["SplitOuter-Output"]["properties"] == {
        "inner": {"$ref": f"{PREFIX}SplitInner-Output"},
        "plain": {"$ref": f"{PREFIX}SplitPlain"},
    }
    assert schemas["SplitInner-Input"]["properties"] == {"computed": {"$ref": f"{PREFIX}Computed-Input"}}
    assert schemas["SplitInner-Output"]["properties"] == {"computed": {"$ref": f"{PREFIX}Computed-Output"}}

    body_doc = document([body_only(SplitOuter)])
    assert set(components(body_doc)) == {"SplitOuter", "SplitInner", "SplitPlain", "Computed"}
    assert body_schema(body_doc) == {"$ref": f"{PREFIX}SplitOuter"}


def test_tagged_union_mapping_follows_split() -> None:
    schemas = components(document([round_trip(Owner)]))

    assert set(schemas) == {
        "Owner-Input",
        "Owner-Output",
        "Cat-Input",
        "Cat-Output",
        "Dog",
        "Computed-Input",
        "Computed-Output",
    }
    for suffix in ("-Input", "-Output"):
        assert schemas[f"Owner{suffix}"]["properties"]["pet"] == {
            "anyOf": [{"$ref": f"{PREFIX}Cat{suffix}"}, {"$ref": f"{PREFIX}Dog"}],
            "discriminator": {
                "propertyName": "type",
                "mapping": {"Cat": f"{PREFIX}Cat{suffix}", "Dog": f"{PREFIX}Dog"},
            },
        }


@pytest.mark.parametrize(
    "model, body_name, response_name, nested, same",
    [
        (Data, "Data", "Custom", set(), True),
        (SplitInner, "SplitInner", "Custom", {"Computed-Input", "Computed-Output"}, False),
    ],
)
def test_request_name_maps_root_def(
    model: Any, body_name: str, response_name: str, nested: set[str], same: bool
) -> None:
    @post("/", sync_to_thread=False, signature_namespace={"model": model})
    def handler(data: JSONBody[model]) -> Annotated[model, Body(schema_component_key="Custom")]:  # pyright: ignore[reportInvalidTypeForm]
        return data

    doc = document([handler])
    schemas = components(doc)

    assert set(schemas) == {body_name, response_name, *nested}
    assert body_schema(doc) == {"$ref": f"{PREFIX}{body_name}"}
    assert response_schema(doc) == {"$ref": f"{PREFIX}{response_name}"}
    assert (schemas[body_name] == schemas[response_name]) is same


def test_schema_name_names_class_everywhere() -> None:
    doc = document(
        [
            body_only(NamedModel, "/a"),
            body_only(Holder, "/b"),
            body_only(BaseStruct, "/base"),
            body_only(ChildStruct, "/child"),
        ]
    )
    schemas = components(doc)

    assert set(schemas) == {"Named", "Holder", "BaseName", "ChildStruct"}
    assert schemas["Named"]["title"] == "Named"
    assert schemas["BaseName"]["title"] == "BaseName"
    assert schemas["ChildStruct"]["title"] == "ChildStruct"
    assert set(schemas["ChildStruct"]["properties"]) == {"x", "y"}
    assert body_schema(doc, "/a") == {"$ref": f"{PREFIX}Named"}
    assert body_schema(doc, "/b") == {"$ref": f"{PREFIX}Holder"}
    assert schemas["Holder"]["properties"]["named"] == {"$ref": f"{PREFIX}Named"}

    split = components(document([round_trip(NamedSplit)]))
    assert set(split) == {"Named-Input", "Named-Output", "Computed-Input", "Computed-Output"}
    assert split["Named-Input"]["title"] == split["Named-Output"]["title"] == "Named"


@dataclasses.dataclass
class DcDeque:
    value: deque[Data]


class StDeque(msgspec.Struct):
    value: deque[Data]


class TdDeque(TypedDict):
    value: deque[Data]


@attrs.define
class AtDeque:
    value: deque[Data]


@dataclasses.dataclass
class DcIterable:
    value: Iterable[Data]


def test_custom_collection_in_a_list_documents_its_items() -> None:
    @dataclasses.dataclass
    class Nested:
        value: list[deque[Data]]

    schemas = components(document([body_only(Nested)]))

    assert schemas["test_custom_collection_in_a_list_documents_its_items.Nested"]["properties"] == {
        "value": {"type": "array", "items": {"type": "array", "items": {"$ref": f"{PREFIX}Data"}}}
    }


@pytest.mark.parametrize("model", [DcDeque, StDeque, TdDeque, AtDeque, DcIterable])
def test_custom_collection_documents_its_items(model: Any) -> None:
    schemas = components(document([body_only(model)], plugins=(AttrsSchemaPlugin(),)))

    assert schemas[model.__name__]["properties"] == {"value": {"type": "array", "items": {"$ref": f"{PREFIX}Data"}}}


def test_schema_plugin_gets_type_arguments_of_generic_class() -> None:
    class Box(Generic[T]):
        pass

    class BoxPlugin(OpenAPISchemaPlugin):
        def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
            return field_definition.origin is Box

        def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
            return Schema(
                type=OpenAPIType.ARRAY, items=schema_creator.for_field_definition(field_definition.inner_types[0])
            )

    @dataclasses.dataclass
    class Holder:
        box: Box[Data]  # pyright: ignore[reportInvalidTypeForm]
        nested: list[Box[int]]  # pyright: ignore[reportInvalidTypeForm]

    @post("/", sync_to_thread=False, signature_namespace={"Holder": Holder, "Box": Box})
    def handler(data: JSONBody[Holder]) -> None:
        return None

    doc = document([handler], plugins=(BoxPlugin(),))

    assert components(doc)[body_schema(doc)["$ref"].removeprefix(PREFIX)]["properties"] == {
        "box": {"type": "array", "items": {"$ref": f"{PREFIX}Data"}},
        "nested": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
    }


def test_custom_types_delegated_to_litestar() -> None:
    def litestar_schema(annotation: Any) -> Any:
        return (
            SchemaCreator(plugins=openapi_schema_plugins)
            .for_field_definition(FieldDefinition.from_annotation(annotation))
            .to_schema()
        )

    properties = components(document([body_only(Files)]))["Files"]["properties"]

    assert properties == {
        "path": litestar_schema(Path),
        "ip": litestar_schema(IPv4Address),
        "pattern": litestar_schema(Pattern),
        "upload": {**litestar_schema(UploadFile), "type": ["string", "null"]},
        "described": {**litestar_schema(UploadFile), "description": "f"},
    }


def test_enum_shared_with_parameter_component() -> None:
    @post("/", sync_to_thread=False)
    def handler(color: FromQuery[Color], data: JSONBody[Paint]) -> None:
        return None

    schemas = components(document([handler]))

    assert [name for name in schemas if "Color" in name] == ["Color"]
    assert schemas["Color"]["enum"] == ["red", "blue"]
    assert schemas["Paint"]["properties"]["color"] == {"allOf": [{"$ref": f"{PREFIX}Color"}], "default": "red"}


@pytest.mark.parametrize(
    "plugin_type, model",
    [
        (StructSchemaPlugin, StChild),
        (DataclassSchemaPlugin, DcChild),
        (TypedDictSchemaPlugin, TdChild),
        (AttrsSchemaPlugin, AtChild),
    ],
)
def test_subclass_calling_super_gets_reference_to_msgspec_schema(
    plugin_type: type[OpenAPISchemaPlugin], model: Any
) -> None:
    msgspec_schema = components(document([body_only(model)]))[model.__name__]

    doc = document([body_only(model)], plugins=(patching(plugin_type),))
    assert components(doc) == {model.__name__: {**msgspec_schema, "description": "patched"}}
    assert body_schema(doc) == {"$ref": f"{PREFIX}{model.__name__}"}


def test_class_of_overriding_subclass_in_other_class() -> None:
    schemas = components(document([body_only(WithAttrs)], plugins=(patching(AttrsSchemaPlugin),)))

    assert set(schemas) == {"WithAttrs", "AtModel", "AtChild"}
    assert schemas["WithAttrs"]["properties"] == {"model": {"$ref": f"{PREFIX}AtModel"}}
    assert schemas["AtModel"]["description"] == "patched"
    assert schemas["AtModel"]["properties"]["child"] == {"$ref": f"{PREFIX}AtChild"}
    assert schemas["AtChild"]["description"] == "patched"


def test_from_reference_of_class_of_later_handler() -> None:
    class Box:
        pass

    @dataclasses.dataclass
    class HasBox:
        box: Box

    class BoxPlugin(OpenAPISchemaPlugin):
        def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
            return field_definition.annotation is Box

        def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
            reference = schema_creator.for_field_definition(FieldDefinition.from_annotation(DcChild))
            child = schema_creator.schema_registry.from_reference(cast("Reference", reference)).schema
            return Schema(description=", ".join(child.properties or ()))

    doc = document([body_only(HasBox), body_only(DcChild, "/child")], plugins=(BoxPlugin(),))
    has_box = components(doc)[body_schema(doc)["$ref"].removeprefix(PREFIX)]

    assert has_box["properties"]["box"] == {"description": "n"}


def test_tagged_union_member_claimed_by_user_plugin() -> None:
    schemas = components(document([body_only(Owner)], plugins=(Claiming(Cat),)))

    assert set(schemas) == {"Owner", "Dog"}
    assert schemas["Owner"]["properties"] == {
        "pet": {
            "anyOf": [{"type": "string", "description": "Cat"}, {"$ref": f"{PREFIX}Dog"}],
            "discriminator": {"propertyName": "type", "mapping": {"Dog": f"{PREFIX}Dog"}},
        }
    }


def test_classes_claimed_by_user_plugins_are_delegated() -> None:
    schemas = components(document([body_only(HoldsClaimed)], plugins=(SpecialPlugin(), MoneyPlugin())))

    properties = schemas["HoldsClaimed"]["properties"]

    assert set(schemas) == {"HoldsClaimed"}
    assert properties["special"] == {"type": "string"}
    assert properties["money"] == {"type": "string", "format": "money"}
    assert properties["by_key"]["additionalProperties"] == {"type": "string"}
    assert properties["maybe"] == {"type": ["string", "null"]}


@pytest.mark.parametrize("model, inner", [(DcChild, DataclassSchemaPlugin()), (StChild, StructSchemaPlugin())])
def test_plugin_calling_built_in_plugin_keeps_msgspec_schema(model: Any, inner: OpenAPISchemaPlugin) -> None:
    wrapped = document([round_trip(model)], plugins=(Wrapping(inner, model),))

    assert wrapped == document([round_trip(model)])


def test_nested_pydantic_model_delegated() -> None:
    schemas = components(document([body_only(WithPydantic)]))

    assert schemas["WithPydantic"]["properties"] == {"model": {"$ref": f"{PREFIX}PModel"}}
    assert list(schemas["PModel"]["properties"]) == ["p"]


def test_one_msgspec_call_for_both_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests an optimisation: msgspec generates the schemas of all classes in one call, for requests and responses
    calls: list[list[Any]] = []
    original = msgspec.json.schema_components

    def spy(types: Any, **kwargs: Any) -> Any:
        calls.append(list(types))
        return original(types, **kwargs)

    monkeypatch.setattr(msgspec.json, "schema_components", spy)

    assert document([round_trip(SplitPlain), body_only(Data, "/data")])
    assert [set(call) for call in calls] == [{SplitPlain, Data}]


def test_one_msgspec_call_for_class_and_nested_class(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests an optimisation: the schema of a class in another class is taken from the call for that class
    calls: list[list[Any]] = []
    original = msgspec.json.schema_components

    def spy(types: Any, **kwargs: Any) -> Any:
        calls.append(list(types))
        return original(types, **kwargs)

    monkeypatch.setattr(msgspec.json, "schema_components", spy)

    assert set(components(document([body_only(DcModel)]))) == {"DcModel", "DcChild"}
    assert calls == [[DcModel, DcChild]]


@pytest.mark.parametrize(
    "model, field, expected",
    [
        pytest.param(
            WithModelUnion,
            "ab",
            {"oneOf": [{"$ref": f"{PREFIX}UnionA"}, {"$ref": f"{PREFIX}UnionB"}]},
            id="type-msgspec-cannot-decode",
        ),
        pytest.param(WithHidden, "hidden", {"$ref": f"{PREFIX}Hidden"}, id="name-of-signature-namespace"),
    ],
)
def test_class_msgspec_cannot_document_is_documented_by_litestar(model: Any, field: str, expected: Any) -> None:
    @post("/", sync_to_thread=False, signature_namespace={"model": model, "HiddenAlias": Hidden})
    def handler(data: JSONBody[model]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    schemas = components(document([handler]))
    outer = next(schema for name, schema in schemas.items() if name.endswith(model.__name__))

    assert outer["properties"][field] == expected
    assert [schema["title"] for schema in schemas.values()] == list(schemas)


def test_generic_dataclass_and_nested_namedtuple() -> None:
    doc = document([body_only(G[int], "/g"), body_only(WithNamedTuple, "/nt")])
    schemas = components(doc)

    assert set(schemas) == {"G_int_", "WithNamedTuple", "NT"}
    assert body_schema(doc, "/g") == {"$ref": f"{PREFIX}G_int_"}
    assert schemas["WithNamedTuple"]["properties"] == {"nt": {"$ref": f"{PREFIX}NT"}}


def test_namedtuple_with_custom_collection_has_no_component() -> None:
    class Queue(NamedTuple):
        items: deque[int]

    @dataclasses.dataclass
    class HasQueue:
        queue: Queue

    (has_queue,) = components(document([body_only(HasQueue)])).values()

    assert has_queue["properties"] == {"queue": {}}


@pytest.mark.parametrize("model", [DcDefaults, StDefaults])
def test_defaults_documented_as_the_server_encodes_them(model: Any) -> None:
    @get("/", sync_to_thread=False, signature_namespace={"model": model})
    def handler() -> model:  # pyright: ignore[reportInvalidTypeForm]
        return model()

    app = Litestar([handler], plugins=[MoneyPlugin()], type_encoders={Money: lambda _: "1.00"})
    with TestClient(app) as client:
        body = client.get("/").json()
        properties = components(client.get("/schema/openapi.json").json())[model.__name__]["properties"]

    assert body == {"root": "/srv", "money": "1.00"}
    assert {name: schema["default"] for name, schema in properties.items()} == body

    with TestClient(Litestar([body_only(model)], plugins=[MoneyPlugin()])) as client:
        unencodable = components(client.get("/schema/openapi.json").json())[model.__name__]["properties"]
    assert unencodable["root"]["default"] == "/srv"
    assert unencodable["money"] == {"type": "string", "format": "money"}


@pytest.mark.parametrize(
    ("first", "second", "name"),
    [(SameA, SameB, "Item"), (G[SameA], G[SameB], "G_pkg.same.Item_")],  # type: ignore[valid-type]
    ids=["class", "generic"],
)
def test_classes_sharing_module_and_qualname_get_distinct_names(first: Any, second: Any, name: str) -> None:
    @post("/", sync_to_thread=False, signature_namespace={"first": first, "second": second})
    def handler(data: JSONBody[first]) -> second:  # pyright: ignore[reportInvalidTypeForm]
        return None

    doc = document([handler])
    schemas = components(doc)

    assert body_schema(doc) == {"$ref": f"{PREFIX}{name}"}
    assert response_schema(doc) == {"$ref": f"{PREFIX}{name}_2"}
    assert {schemas["Item"]["title"], schemas["Item_2"]["title"]} == {"Item"}
    assert sorted(list(schemas[f"Item{suffix}"]["properties"]) for suffix in ("", "_2")) == [["a"], ["b"]]


@pytest.mark.parametrize("generic", [G, StG])
def test_generic_parametrised_with_same_named_classes(generic: Any) -> None:
    doc = document([body_only(generic[ItemA], "/a"), body_only(generic[ItemB], "/b")])
    page_a, page_b = (f"{generic.__name__}_pkg.{module}.Item_" for module in "ab")
    schemas = components(doc)

    assert body_schema(doc, "/a") == {"$ref": f"{PREFIX}{page_a}"}
    assert body_schema(doc, "/b") == {"$ref": f"{PREFIX}{page_b}"}
    assert schemas[page_a]["properties"] == {"v": {"$ref": f"{PREFIX}a_Item"}}
    assert schemas[page_b]["properties"] == {"v": {"$ref": f"{PREFIX}b_Item"}}
    assert list(schemas["a_Item"]["properties"]) == ["a"]
    assert list(schemas["b_Item"]["properties"]) == ["b"]


@pytest.mark.parametrize("wrapper", [UserOut, UserWrapper])
def test_explicit_schema_name_of_a_nested_class_name_keeps_both_components(wrapper: Any) -> None:
    doc = document([body_only(wrapper)])
    schemas = components(doc)

    nested = f"{__name__.replace('.', '_')}_User"
    assert set(schemas) == {"User", nested}
    assert body_schema(doc) == {"$ref": f"{PREFIX}User"}
    assert schemas["User"]["properties"] == {"user": {"$ref": f"{PREFIX}{nested}"}}
    assert list(schemas[nested]["properties"]) == ["id"]


def test_component_key_of_a_nested_class_name_keeps_both_components() -> None:
    @post("/keyed", sync_to_thread=False)
    def keyed(data: Annotated[KeyOuter, Body(schema_component_key="KeyInner")]) -> None:
        return None

    doc = document([keyed, body_only(KeyInner, "/inner")])
    schemas = components(doc)

    nested = f"{__name__.replace('.', '_')}_KeyInner"
    assert set(schemas) == {"KeyInner", nested}
    assert body_schema(doc, "/keyed") == {"$ref": f"{PREFIX}KeyInner"}
    assert body_schema(doc, "/inner") == {"$ref": f"{PREFIX}{nested}"}
    assert schemas["KeyInner"]["properties"] == {"inner": {"$ref": f"{PREFIX}{nested}"}}
    assert list(schemas[nested]["properties"]) == ["id"]


def test_explicitly_named_class_does_not_force_qualification() -> None:
    doc = document([body_only(HoldsSpecialAndItem)])
    schemas = components(doc)

    assert set(schemas) == {"HoldsSpecialAndItem", "Special", "Item"}
    assert schemas["HoldsSpecialAndItem"]["properties"] == {
        "special": {"$ref": f"{PREFIX}Special"},
        "item": {"$ref": f"{PREFIX}Item"},
    }


def test_classes_reachable_only_through_delegated_classes_do_not_force_qualification() -> None:
    doc = document([body_only(HoldsItemAndClaimed)], plugins=(Claiming(ClaimedHolder),))
    schemas = components(doc)

    assert set(schemas) == {"HoldsItemAndClaimed", "Item"}
    assert schemas["HoldsItemAndClaimed"]["properties"]["item"] == {"$ref": f"{PREFIX}Item"}
    assert list(schemas["Item"]["properties"]) == ["a"]


def pair_named_tuple(module: str, annotation: Any) -> Any:
    pair = cast("Any", NamedTuple)("Pair", [("left", annotation), ("right", annotation)])
    pair.__module__ = module
    return pair


HoldsPairA = dataclasses.make_dataclass("HoldsPairA", [("pair", pair_named_tuple("pkg.a", int))])
HoldsPairB = dataclasses.make_dataclass("HoldsPairB", [("pair", pair_named_tuple("pkg.b", str))])


def test_named_tuple_with_another_name_in_each_call_is_one_component() -> None:
    # msgspec has both classes in the call for the responses, where it names them after their modules, and only the
    # first one in the call for the requests, where it names it 'Pair'
    @get("/b", sync_to_thread=False, signature_namespace={"HoldsPairB": HoldsPairB})
    def returns_b() -> HoldsPairB:  # type: ignore[valid-type]
        raise NotImplementedError

    doc = document([round_trip(HoldsPairA), returns_b])

    assert body_schema(doc) == response_schema(doc) == {"$ref": f"{PREFIX}HoldsPairA"}


class DecLeaf(msgspec.Struct):
    d: decimal.Decimal


class DecOuter(msgspec.Struct):
    leaf: DecLeaf


@dataclasses.dataclass
class DecLeafHolder:
    name: str
    leaf: DecLeaf


class IntLeaf(msgspec.Struct):
    n: int


class IntOuter(msgspec.Struct):
    leaf: IntLeaf


@dataclasses.dataclass
class IntLeafHolder:
    name: str
    leaf: IntLeaf


@dataclasses.dataclass
class DcLeaf:
    n: int


class DcOuter(msgspec.Struct):
    leaf: DcLeaf


class DcLeafHolder(msgspec.Struct):
    name: str
    leaf: DcLeaf


@attrs.define
class AtLeaf:
    n: int


class AtOuter(msgspec.Struct):
    leaf: AtLeaf


class AtLeafHolder(msgspec.Struct):
    name: str
    leaf: AtLeaf


def leaf_routes(leaf: Any, outer: Any) -> list[Any]:
    @post("/outer", sync_to_thread=False, signature_namespace={"outer": outer})
    def outer_route(data: JSONBody[outer]) -> outer:  # pyright: ignore[reportInvalidTypeForm]
        return data

    @post("/leaf", sync_to_thread=False, signature_namespace={"leaf": leaf})
    def leaf_route(data: JSONBody[leaf]) -> leaf:  # pyright: ignore[reportInvalidTypeForm]
        return data

    return [outer_route, leaf_route]


def dto_route(dto: Any, model: Any) -> Any:
    @post("/dto", dto=dto, sync_to_thread=False, signature_namespace={"model": model})
    def handler(data: JSONBody[model]) -> model:  # pyright: ignore[reportInvalidTypeForm]
        return data

    return handler


@pytest.mark.parametrize("order", [pytest.param(1, id="dto-first"), pytest.param(-1, id="dto-last")])
def test_dto_routes_leave_plain_routes_unchanged(order: int) -> None:
    plain = document(leaf_routes(DecLeaf, DecOuter))
    routes = [dto_route(DataclassDTO[DecLeafHolder], DecLeafHolder), *leaf_routes(DecLeaf, DecOuter)]

    doc = document(routes[::order])

    dto_body = components(doc)[body_schema(doc, "/dto")["$ref"].removeprefix(PREFIX)]
    assert {path: doc["paths"][path] for path in plain["paths"]} == plain["paths"]
    assert {name: components(doc)[name] for name in components(plain)} == components(plain)
    assert dto_body["properties"]["leaf"] == {"$ref": f"{PREFIX}DecLeaf"}


@pytest.mark.parametrize(
    ("dto", "model", "leaf", "outer"),
    [
        (DataclassDTO[IntLeafHolder], IntLeafHolder, IntLeaf, IntOuter),
        (MsgspecDTO[DcLeafHolder], DcLeafHolder, DcLeaf, DcOuter),
        (MsgspecDTO[AtLeafHolder], AtLeafHolder, AtLeaf, AtOuter),
    ],
)
def test_plain_routes_document_a_class_with_one_component_whatever_the_route_order(
    dto: Any, model: Any, leaf: Any, outer: Any
) -> None:
    plain = document(leaf_routes(leaf, outer))
    docs = [
        document([dto_route(dto, model), *leaf_routes(leaf, outer)]),
        document([*leaf_routes(leaf, outer), dto_route(dto, model)]),
    ]

    for doc in docs:
        assert {path: doc["paths"][path] for path in plain["paths"]} == plain["paths"]
        assert {name: components(doc)[name] for name in components(plain)} == components(plain)
        assert not [name for name in components(doc) if name.startswith(f"{leaf.__name__}_")]


def test_generated_request_example_of_a_type_that_the_handler_decodes() -> None:
    @get(
        "/",
        sync_to_thread=False,
        type_decoders=[(lambda type_: type_ is IPv4Address, lambda type_, value: type_(value))],
    )
    def handler(ip: FromQuery[IPv4Address]) -> None:
        return None

    doc = document([handler], create_examples=True)
    (example,) = doc["paths"]["/"]["get"]["parameters"][0]["schema"]["examples"]

    assert str(IPv4Address(example)) == example


def test_generated_request_example_of_a_type_that_the_handler_does_not_decode() -> None:
    @get("/", sync_to_thread=False)
    def handler(ip: FromQuery[IPv4Address]) -> None:
        return None

    doc = document([handler], create_examples=True)

    assert "examples" not in doc["paths"]["/"]["get"]["parameters"][0]["schema"]


def test_a_class_named_like_a_mode_suffixed_component_keeps_its_own_schema() -> None:
    split = msgspec.defstruct("Amount", [("price", Computed)])
    suffixed = msgspec.defstruct("Amount-Input", [("label", str)])

    @post("/split")
    async def split_handler(data: JSONBody[split]) -> split:  # type: ignore[valid-type]
        return data

    @post("/suffixed")
    async def suffixed_handler(data: JSONBody[suffixed]) -> None:  # type: ignore[valid-type]
        return None

    doc = Litestar([split_handler, suffixed_handler]).openapi_schema.to_schema()

    def body(path: str) -> dict[str, Any]:
        ref = doc["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        return cast("dict[str, Any]", components(doc)[ref.rsplit("/", 1)[-1]])

    assert list(body("/split")["properties"]) == ["price"]
    assert list(body("/suffixed")["properties"]) == ["label"]
    assert sorted(components(doc)) == [
        "Amount-Input",
        "Amount-Input_2",
        "Amount-Output",
        "Computed-Input",
        "Computed-Output",
    ]


@pytest.mark.skipif(sys.version_info < (3, 12), reason="needs the type statement")
def test_recursive_alias_msgspec_cannot_decode_is_an_error() -> None:
    namespace: dict[str, Any] = {}
    exec("type Tree = dict[str, Tree] | int", namespace)
    holder = msgspec.defstruct("Holder", [("tree", namespace["Tree"])])

    with pytest.raises(ImproperlyConfiguredException, match="Cannot document .*Holder'>: .* while analyzing a type"):
        document([body_only(holder)])
