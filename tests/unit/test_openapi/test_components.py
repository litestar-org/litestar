# pyright: reportUnnecessaryTypeIgnoreComment=false

import dataclasses
import datetime
import decimal
import enum
import json
import os
import pathlib
import subprocess
import sys
import uuid
from typing import Annotated, Any, Literal, NotRequired, Optional, TypedDict, Union, cast

import msgspec
import pydantic
import pytest

import litestar
from litestar import Litestar, get, post
from litestar._openapi.schema_generation.json_schema import json_schema_to_spec
from litestar._openapi.schema_generation.schema import SchemaCreator
from litestar.datastructures import ResponseHeader, UploadFile
from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.datastructures import ResponseSpec
from litestar.openapi.spec import Discriminator, Example, Reference, Schema
from litestar.openapi.spec.enums import OpenAPIFormat, OpenAPIType
from litestar.params import Body, FromQuery, JSONBody, MultipartBody, QueryParameter
from litestar.plugins import OpenAPISchemaPlugin
from litestar.typing import FieldDefinition
from tests.helpers import PREFIX, body_schema, components, document, normalise_json_schema, response_schema


@dataclasses.dataclass
class Marker:
    value: int = 0


@dataclasses.dataclass
class Other:
    name: str = ""


class CapturingPlugin(OpenAPISchemaPlugin):
    def __init__(self, *types: Any) -> None:
        self.types = types
        self.records: dict[Any, tuple[str, bool]] = {}

    def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
        return field_definition.annotation in self.types

    def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema | Reference:
        self.records[field_definition.annotation] = (schema_creator.schema_mode, schema_creator.generate_examples)
        return Schema(type=OpenAPIType.STRING)


MARKER_DEF: dict[str, Any] = {
    "type": "object",
    "properties": {"value": {"type": "integer", "default": 0}},
    "required": [],
    "title": "Marker",
}


class Colour(enum.Enum):
    RED = "red"
    BLUE = "blue"


class MsgspecModel(msgspec.Struct, tag=True):
    """doc"""

    a: Annotated[int, msgspec.Meta(gt=0, le=10, multiple_of=2, description="d", title="T", examples=[2])] = 1
    s: Annotated[str, msgspec.Meta(min_length=1, max_length=3, pattern="^a")] = "a"
    items_: Annotated[list[int], msgspec.Meta(min_length=1, max_length=4)] = []
    st: set[int] = set()
    tup: tuple[int, str] = (1, "a")
    var: tuple[int, ...] = ()
    d: Annotated[dict[str, int], msgspec.Meta(min_length=1)] = {}
    o: Optional["MsgspecModel"] = None
    u: Union[int, str] = 1
    lit: Literal["a", "b"] = "a"
    colour: Colour = Colour.RED
    b: bytes = b""
    dec: decimal.Decimal = decimal.Decimal(0)
    dt: Optional[datetime.datetime] = None
    tm: Optional[datetime.time] = None
    td: Optional[datetime.timedelta] = None
    uid: Optional[uuid.UUID] = None
    any_: Any = None
    f: Annotated[float, msgspec.Meta(ge=0.0, lt=1.0)] = 0.0
    ex: Annotated[int, msgspec.Meta(extra_json_schema={"deprecated": True, "readOnly": True})] = 0


class TaggedA(msgspec.Struct, tag="a"):
    x: int


class TaggedB(msgspec.Struct, tag="b"):
    y: str


class Mapping_(TypedDict):
    q: int
    r: NotRequired[str]


@dataclasses.dataclass
class Holder:
    u: Union[TaggedA, TaggedB]
    td: Optional[Mapping_] = None


MSGSPEC_DEFS = msgspec.json.schema_components([MsgspecModel, Holder], ref_template="#/$defs/{name}")[1]


@pytest.mark.parametrize("name", sorted(MSGSPEC_DEFS))
def test_converter_round_trips_msgspec_output(name: str) -> None:
    definition = MSGSPEC_DEFS[name]
    dropped: set[str] = set()
    discriminators: list[Discriminator] = []

    schema = json_schema_to_spec(definition, lookup_ref=Reference, dropped=dropped, discriminators=discriminators)
    for discriminator in discriminators:
        discriminator.mapping = {
            value: reference.ref for value, reference in cast("Any", discriminator.mapping).items()
        }

    assert schema.to_schema() == normalise_json_schema(definition)
    assert not dropped


def test_converter_maps_refs_boolean_schemas_formats_and_discriminators() -> None:
    target = Reference("#/components/schemas/X")
    assert json_schema_to_spec({"$ref": "#/$defs/X"}, lookup_ref=lambda ref: target) is target

    assert json_schema_to_spec({"$ref": "#/$defs/X", "description": "d"}, lookup_ref=Reference).to_schema() == {
        "allOf": [{"$ref": "#/$defs/X"}],
        "description": "d",
    }
    with_all_of = json_schema_to_spec({"$ref": "#/$defs/X", "allOf": [{"type": "object"}]}, lookup_ref=Reference)
    assert with_all_of.to_schema() == {"allOf": [{"$ref": "#/$defs/X"}, {"type": "object"}]}

    inline = Schema(type=OpenAPIType.STRING, description="inline")

    def resolve_inline(ref: str) -> Schema | Reference:
        return inline

    merged = json_schema_to_spec({"$ref": "litestar-embed:0", "title": "T", "default": "a"}, resolve_inline)
    assert merged.to_schema() == {"type": "string", "description": "inline", "title": "T", "default": "a"}
    assert inline.title is None
    for siblings in ({"description": "d"}, {"maxLength": 1}):
        kept = json_schema_to_spec({"$ref": "litestar-embed:0", **siblings}, resolve_inline)
        assert kept.to_schema() == {"allOf": [inline.to_schema()], **siblings}

    closed = json_schema_to_spec({"type": "object", "additionalProperties": False}, lookup_ref=Reference)
    assert isinstance(closed, Schema)
    assert closed.additional_properties is False

    assert json_schema_to_spec({"type": "array", "items": False}, lookup_ref=Reference).to_schema() == {
        "type": "array",
        "items": {"not": {}},
    }
    loose_tuple = {"type": "array", "prefixItems": [{"type": "integer"}], "items": False}
    assert json_schema_to_spec(loose_tuple, lookup_ref=Reference).to_schema() == {
        "type": "array",
        "prefixItems": [{"type": "integer"}],
        "items": {"not": {}},
    }
    assert json_schema_to_spec(True, lookup_ref=Reference).to_schema() == {}
    assert json_schema_to_spec(False, lookup_ref=Reference).to_schema() == {"not": {}}

    nullable = json_schema_to_spec({"type": ["string", "null"]}, lookup_ref=Reference)
    assert isinstance(nullable, Schema)
    assert nullable.type == [OpenAPIType.STRING, OpenAPIType.NULL]

    decimal_schema = json_schema_to_spec({"type": "string", "format": "decimal"}, lookup_ref=Reference)
    uuid_schema = json_schema_to_spec({"type": "string", "format": "uuid"}, lookup_ref=Reference)
    assert isinstance(decimal_schema, Schema)
    assert isinstance(uuid_schema, Schema)
    decimal_format: object = decimal_schema.format
    assert decimal_format == "decimal"
    assert not isinstance(decimal_format, OpenAPIFormat)
    assert uuid_schema.format is OpenAPIFormat.UUID

    discriminated = json_schema_to_spec(
        {"oneOf": [{"$ref": "#/$defs/A"}], "discriminator": {"propertyName": "kind", "mapping": {"a": "#/$defs/A"}}},
        lookup_ref=lambda ref: Reference(ref.replace("#/$defs/", PREFIX)),
    )
    assert isinstance(discriminated, Schema)
    # the mapping has the references, as only the registry knows their final paths
    assert discriminated.one_of == [Reference(f"{PREFIX}A")]
    assert discriminated.discriminator == Discriminator(
        property_name="kind", mapping=cast("Any", {"a": Reference(f"{PREFIX}A")})
    )

    def inline_a(ref: str) -> Schema | Reference:
        return Schema() if ref == "#/$defs/A" else Reference(ref.replace("#/$defs/", PREFIX))

    partly_inline = {"propertyName": "kind", "mapping": {"a": "#/$defs/A", "b": "#/$defs/B"}}
    assert json_schema_to_spec({"discriminator": partly_inline}, lookup_ref=inline_a) == Schema(
        discriminator=Discriminator(property_name="kind", mapping=cast("Any", {"b": Reference(f"{PREFIX}B")}))
    )
    only_inline = {"propertyName": "kind", "mapping": {"a": "#/$defs/A"}}
    assert json_schema_to_spec({"discriminator": only_inline}, lookup_ref=inline_a).to_schema() == {
        "discriminator": {"propertyName": "kind"}
    }


@pytest.mark.parametrize(
    ("value", "key", "expected"),
    [
        ({"$defs": {}}, "$defs", {}),
        ({"$schema": "https://json-schema.org/draft/2020-12/schema"}, "$schema", {}),
        ({"x-internal": True, "type": "integer"}, "x-internal", {"type": "integer"}),
        ({"externalDocs": {"url": "https://example.org"}}, "externalDocs", {}),
        ({"unknownKeyword": 1}, "unknownKeyword", {}),
        (
            {"type": "object", "properties": {"a": {"unknownKeyword": 1}}},
            "unknownKeyword",
            {"type": "object", "properties": {"a": {}}},
        ),
    ],
)
def test_converter_drops_unknown_keys(value: dict[str, Any], key: str, expected: dict[str, Any]) -> None:
    dropped: set[str] = set()
    assert json_schema_to_spec(value, lookup_ref=Reference, dropped=dropped).to_schema() == expected
    assert dropped == {key}


class ExtraKeysStruct(msgspec.Struct):
    a: Annotated[int, msgspec.Meta(extra_json_schema={"x-order": 1})]
    b: Annotated[int, msgspec.Meta(extra_json_schema={"x-order": 2, "$comment": "c"})]


@dataclasses.dataclass
class ExtraKeysDataclass:
    a: Annotated[int, msgspec.Meta(extra_json_schema={"nullable": True})]


@pytest.mark.parametrize(
    ("model", "keys"),
    [
        (ExtraKeysStruct, ["$comment", "x-order"]),
        (ExtraKeysDataclass, ["nullable"]),
    ],
)
def test_unsupported_keys_are_dropped_with_one_warning_per_model_and_key(model: Any, keys: list[str]) -> None:
    def handler(data: Any) -> Any:
        return data

    handler.__annotations__ = {"data": JSONBody[model], "return": model}  # type: ignore[misc]
    app = Litestar([post("/", sync_to_thread=False)(handler)])

    with pytest.warns(LitestarWarning) as record:
        doc = app.openapi_schema.to_schema()

    assert sorted(str(warning.message) for warning in record) == [
        f"The JSON schema key {key!r} of {model.__name__!r} cannot be represented in the OpenAPI document "
        "and is dropped"
        for key in keys
    ]
    assert not [key for key in keys if key in json.dumps(doc)]


@pytest.mark.parametrize(
    ("generate_examples", "examples", "generated"),
    [(True, None, True), (False, None, False), (True, [Example(value={"value": 1})], False)],
)
def test_response_spec_generates_examples_unless_disabled_or_given(
    generate_examples: bool, examples: Optional[list[Example]], generated: bool
) -> None:
    @get(
        "/",
        responses={
            404: ResponseSpec(
                data_container=Marker, description="d", generate_examples=generate_examples, examples=examples
            )
        },
    )
    def handler() -> None:
        return None

    schema = response_schema(document([handler]), method="get", status="404")

    assert ("examples" in schema) is generated


BLOCKED_PYDANTIC_APP = """
import dataclasses
import sys
from importlib.abc import MetaPathFinder

import msgspec


class BlockPydantic(MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in {"pydantic", "pydantic_core"}:
            raise ImportError(name)


sys.meta_path.insert(0, BlockPydantic())

from litestar import Litestar, post
from litestar.openapi.config import OpenAPIConfig
from litestar.params import JSONBody


@dataclasses.dataclass
class Item:
    value: int


class Box(msgspec.Struct):
    item: Item


@post("/", sync_to_thread=False)
def handler(data: JSONBody[Item]) -> Box:
    return Box(item=data)


app = Litestar([handler], openapi_config=OpenAPIConfig(title="t", version="1", create_examples=True))
operation = app.openapi_schema.to_schema()["paths"]["/"]["post"]
assert operation["requestBody"]["content"]["application/json"]["schema"]["examples"]
assert operation["responses"]["201"]["content"]["application/json"]["schema"]["examples"]
assert not [module for module in sys.modules if module.split(".")[0] in {"pydantic", "pydantic_core"}]
"""


def test_schemas_and_examples_without_pydantic() -> None:
    root = pathlib.Path(litestar.__file__).parent.parent
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(root), os.environ.get("PYTHONPATH")]))}

    result = subprocess.run([sys.executable, "-c", BLOCKED_PYDANTIC_APP], env=env, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


NULL = {"type": "null"}


@dataclasses.dataclass
class DcUploadForm:
    file: UploadFile
    opt: Optional[UploadFile] = None


class StUploadForm(msgspec.Struct):
    file: UploadFile
    opt: Optional[UploadFile] = None


@pytest.mark.parametrize("form", [DcUploadForm, StUploadForm])
def test_optional_upload_file_in_multipart_form_is_a_type_array(form: Any) -> None:
    @post("/", signature_namespace={"form": form})
    async def handler(data: MultipartBody[form]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    properties = components(document([handler]))[form.__name__]["properties"]

    assert properties["file"] == {"type": "string", "format": "binary", "contentMediaType": "application/octet-stream"}
    assert properties["opt"] == {**properties["file"], "type": ["string", "null"]}


@dataclasses.dataclass
class BodyType:
    pass


@dataclasses.dataclass
class QueryType:
    pass


@dataclasses.dataclass
class ResponseType:
    pass


@dataclasses.dataclass
class AdditionalType:
    pass


@pytest.mark.parametrize("create_examples", [True, False])
def test_schema_mode_per_call_site(create_examples: bool) -> None:
    plugin = CapturingPlugin(BodyType, QueryType, ResponseType, AdditionalType, str)

    @post(
        "/",
        responses={400: ResponseSpec(data_container=AdditionalType)},
        response_headers=[ResponseHeader(name="x", value="1")],
    )
    def handler(data: JSONBody[BodyType], q: FromQuery[QueryType]) -> ResponseType:
        return ResponseType()

    Litestar(
        [handler],
        plugins=[plugin],
        openapi_config=OpenAPIConfig(title="t", version="1", create_examples=create_examples),
    ).openapi_schema.to_schema()

    assert {annotation: mode for annotation, (mode, _) in plugin.records.items()} == {
        BodyType: "decode",
        QueryType: "decode",
        ResponseType: "encode",
        AdditionalType: "encode",
        str: "encode",
    }


def test_generated_examples_are_next_to_the_reference() -> None:
    @post("/")
    def required(data: JSONBody[Marker]) -> None:
        return None

    @post("/optional")
    def optional(data: JSONBody[Optional[Marker]] = Marker(value=1)) -> None:
        return None

    doc = document([required, optional], create_examples=True)
    ref = {"$ref": f"{PREFIX}Marker"}

    assert body_schema(doc)["allOf"] == [ref]
    assert body_schema(doc)["examples"]
    assert body_schema(doc, "/optional")["oneOf"] == [ref, NULL]
    assert body_schema(doc, "/optional")["default"] == {"value": 1}
    assert body_schema(doc, "/optional")["examples"]
    assert components(doc) == {"Marker": MARKER_DEF}


def test_replace_and_not_generating_examples_keep_mode_and_switch() -> None:
    creator = SchemaCreator(generate_examples=True, schema_mode="encode")

    without_examples = creator.not_generating_examples
    assert without_examples.generate_examples is False
    assert without_examples.schema_mode == "encode"
    assert without_examples.schema_registry is creator.schema_registry

    assert without_examples.not_generating_examples is without_examples

    switched = creator.replace(schema_mode="decode")
    assert switched.schema_mode == "decode"
    assert switched.schema_registry is creator.schema_registry


def test_metadata_of_a_use_stays_next_to_the_reference() -> None:
    @post("/")
    def described(
        data: Annotated[Marker, Body(description="d", schema_extra={"deprecated": True})],
    ) -> Optional[Marker]:
        return None

    @post("/default")
    def with_default(data: JSONBody[Marker] = Marker(value=3)) -> None:
        return None

    @post("/const")
    def with_const(data: Annotated[Marker, Body(const=True)] = Marker(value=1)) -> None:
        return None

    @post("/plain")
    def plain(data: JSONBody[Marker]) -> Marker:
        return data

    @get("/query-described")
    def query_described(m: Annotated[Marker, QueryParameter(description="q")]) -> None:
        return None

    @get("/query-titled")
    def query_titled(m: Annotated[Marker, QueryParameter(title="t")]) -> None:
        return None

    @get("/query-plain")
    def query_plain(m: FromQuery[Marker]) -> None:
        return None

    @get("/encoded", content_encoding="base64", content_media_type="image/png")
    def encoded() -> Marker:
        return Marker()

    doc = document([described, with_default, with_const, plain, query_described, query_titled, query_plain, encoded])
    ref = {"$ref": f"{PREFIX}Marker"}
    described_param, titled_param, plain_param = (
        doc["paths"][f"/query-{name}"]["get"]["parameters"][0] for name in ("described", "titled", "plain")
    )

    assert body_schema(doc) == {"allOf": [ref], "description": "d", "deprecated": True}
    assert response_schema(doc) == {"oneOf": [ref, NULL]}
    assert body_schema(doc, "/default") == {"allOf": [ref], "default": {"value": 3}}
    assert body_schema(doc, "/const") == {"allOf": [ref], "const": {"value": 1}, "default": {"value": 1}}
    assert body_schema(doc, "/plain") == response_schema(doc, "/plain") == ref
    assert described_param["description"] == "q"
    assert described_param["schema"] == {"allOf": [ref], "description": "q"}
    assert "description" not in titled_param
    assert titled_param["schema"] == {"allOf": [ref], "title": "t"}
    assert "description" not in plain_param
    assert plain_param["schema"] == ref
    assert response_schema(doc, "/encoded", method="get") == {
        "allOf": [ref],
        "contentEncoding": "base64",
        "contentMediaType": "image/png",
    }
    assert components(doc) == {"Marker": MARKER_DEF}


class Custom:
    pass


@dataclasses.dataclass
class HoldsCustom:
    custom: Custom


@pytest.mark.parametrize("mode", ["decode", "encode"])
def test_custom_type_in_a_model_is_documented_in_its_mode_without_examples(mode: str) -> None:
    plugin = CapturingPlugin(Custom)

    @post("/", sync_to_thread=False)
    def accepts(data: JSONBody[HoldsCustom]) -> None:
        return None

    @get("/", sync_to_thread=False)
    def returns() -> HoldsCustom:
        return HoldsCustom(Custom())

    schemas = components(document([accepts if mode == "decode" else returns], plugins=[plugin], create_examples=True))

    assert schemas["HoldsCustom"]["properties"] == {"custom": {"type": "string"}}
    assert plugin.records == {Custom: (mode, False)}


def test_schema_plugin_reads_the_schema_of_a_model() -> None:
    class Page:
        pass

    class PagePlugin(OpenAPISchemaPlugin):
        def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
            return field_definition.annotation is Page

        def to_openapi_schema(self, field_definition: FieldDefinition, schema_creator: SchemaCreator) -> Schema:
            items = schema_creator.for_field_definition(FieldDefinition.from_annotation(Marker))
            assert isinstance(items, Reference)
            title = schema_creator.schema_registry.from_reference(items).schema.title
            return Schema(type=OpenAPIType.ARRAY, items=items, title=f"Page of {title}")

    @get("/", sync_to_thread=False, signature_namespace={"Page": Page})
    def handler() -> Page:
        return Page()

    doc = document([handler], plugins=[PagePlugin()])

    assert response_schema(doc, method="get") == {
        "type": "array",
        "items": {"$ref": f"{PREFIX}Marker"},
        "title": "Page of Marker",
    }


class Computed(pydantic.BaseModel):
    a: int

    @pydantic.computed_field  # type: ignore[prop-decorator]
    @property
    def b(self) -> int:
        return self.a


@dataclasses.dataclass
class DocumentedByLitestar:
    computed: Computed
    # msgspec cannot encode the default to JSON, so it has no schema for the class
    path: pathlib.Path = pathlib.Path("/srv")


def test_class_that_litestar_documents_has_a_component_per_mode() -> None:
    @post("/", sync_to_thread=False)
    def handler(data: JSONBody[DocumentedByLitestar]) -> DocumentedByLitestar:
        return data

    doc = document([handler])
    schemas = components(doc)

    assert body_schema(doc) == {"$ref": f"{PREFIX}DocumentedByLitestar-Input"}
    assert response_schema(doc) == {"$ref": f"{PREFIX}DocumentedByLitestar-Output"}
    assert schemas["DocumentedByLitestar-Input"]["properties"]["computed"] == {"$ref": f"{PREFIX}Computed-Input"}
    assert schemas["DocumentedByLitestar-Output"]["properties"]["computed"] == {"$ref": f"{PREFIX}Computed-Output"}
    assert set(schemas) == {
        "DocumentedByLitestar-Input",
        "DocumentedByLitestar-Output",
        "Computed-Input",
        "Computed-Output",
    }


@dataclasses.dataclass
class Address:
    # msgspec cannot encode the default to JSON, so it has no schema for the class or for a class that has it
    path: pathlib.Path = pathlib.Path("/srv")


@dataclasses.dataclass
class Person:
    address: Address


@dataclasses.dataclass
class Folder:
    folders: list["Folder"]
    path: pathlib.Path = pathlib.Path("/srv")


def test_class_litestar_documents_used_twice() -> None:
    @get("/address", sync_to_thread=False)
    def address() -> Address:
        return Address()

    @get("/person", sync_to_thread=False)
    def person() -> Person:
        return Person(Address())

    schemas = components(document([address, person]))

    assert schemas["Person"]["properties"] == {"address": {"$ref": f"{PREFIX}Address"}}


def test_msgspec_class_fallback_schema_is_the_component() -> None:
    class FallbackPlugin(OpenAPISchemaPlugin):
        def is_plugin_supported_field(self, field_definition: FieldDefinition) -> bool:
            return field_definition.annotation is Custom

        def to_openapi_schema(
            self, field_definition: FieldDefinition, schema_creator: SchemaCreator
        ) -> Schema | Reference:
            return schema_creator.for_msgspec_class(field_definition, lambda: Schema(type=OpenAPIType.INTEGER))

    @get("/", sync_to_thread=False)
    def handler() -> Custom:
        return Custom()

    doc = document([handler], plugins=[FallbackPlugin()])

    assert response_schema(doc, method="get") == {"$ref": f"{PREFIX}Custom"}
    assert components(doc) == {"Custom": {"type": "integer"}}


@pytest.mark.timeout(10)
def test_class_litestar_documents_contains_itself() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> Folder:
        return Folder([])

    schemas = components(document([handler]))

    assert schemas["Folder"]["properties"]["folders"] == {"type": "array", "items": {"$ref": f"{PREFIX}Folder"}}


def test_class_litestar_documents_as_parameter_and_response() -> None:
    @get("/", sync_to_thread=False)
    def handler(address: FromQuery[Address]) -> Address:
        return address

    doc = document([handler])

    assert response_schema(doc, method="get") == {"$ref": f"{PREFIX}Address"}


@dataclasses.dataclass
class Painted:
    colour: Colour = Colour.RED
    path: pathlib.Path = pathlib.Path("/srv")


def test_default_of_field_is_not_in_shared_component() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> Painted:
        return Painted()

    schemas = components(document([handler]))

    assert "default" not in schemas["Colour"]


@dataclasses.dataclass
class Labelled:
    label: str
    path: pathlib.Path = pathlib.Path("/srv")


def test_fields_of_component_have_no_generated_examples() -> None:
    @post("/", sync_to_thread=False)
    def handler(data: JSONBody[Labelled]) -> Labelled:
        return data

    schemas = components(document([handler], create_examples=True))

    # with examples, the class had one component for requests and one for responses
    assert schemas["Labelled"]["properties"]["label"] == {"type": "string"}


def test_duplicate_explicit_name_names_both_types() -> None:
    @post("/", sync_to_thread=False)
    def handler(
        data: Annotated[Marker, Body(schema_component_key="Key")],
    ) -> Annotated[Other, Body(schema_component_key="Key")]:
        return Other()

    with pytest.raises(ImproperlyConfiguredException, match=r"'Key' is the .* of both .*Marker.* and .*Other"):
        document([handler])


def test_unknown_json_schema_type_is_an_error() -> None:
    with pytest.raises(ImproperlyConfiguredException, match="Unsupported JSON schema type 'money'"):
        json_schema_to_spec({"type": "money"}, lambda ref: Reference(ref), set())
