# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass, field, make_dataclass
from datetime import date
from decimal import Decimal
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Annotated, Optional, Union
from unittest.mock import MagicMock

import annotated_types
import msgspec
import pydantic
import pytest
from msgspec import Meta, Struct, to_builtins

from litestar import Litestar, Request, get, post
from litestar._openapi.schema_generation import SchemaCreator
from litestar.dto import DataclassDTO, DTOConfig, DTOField, MsgspecDTO
from litestar.dto._backend import DTOBackend, _constraints_for_field_definition, _derived_constraint_kwargs
from litestar.dto._types import CollectionType, SimpleType, TransferDTOFieldDefinition
from litestar.dto.data_structures import DTOFieldDefinition
from litestar.enums import MediaType, RequestEncodingType
from litestar.exceptions import DTOFactoryException, InvalidAnnotationException, SerializationException
from litestar.openapi.spec.example import Example
from litestar.openapi.spec.reference import Reference
from litestar.openapi.spec.schema import Schema
from litestar.params import JSONBody, KwargDefinition, MsgPackBody
from litestar.plugins.pydantic import PydanticDTO
from litestar.serialization import encode_json
from litestar.testing import RequestFactory
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from typing import Any


@dataclass
class NestedDC:
    a: int
    b: str


@dataclass
class OptionalNestedInner:
    value: str


@dataclass
class OptionalNestedOuter:
    name: str
    inner: Optional[OptionalNestedInner] = None


@dataclass
class DeepNestedMiddle:
    inner: NestedDC


@dataclass
class DeepNestedOuter:
    name: str
    middle: DeepNestedMiddle


@dataclass
class DC:
    a: int
    nested: NestedDC
    nested_list: list[NestedDC]
    nested_mapping: dict[str, NestedDC]
    integer: int
    b: str = field(default="b")
    c: list[int] = field(default_factory=list)
    optional: Optional[str] = None


DESTRUCTURED = {
    "a": 1,
    "b": "b",
    "c": [],
    "nested": {"a": 1, "b": "two"},
    "nested_list": [{"a": 1, "b": "two"}],
    "nested_mapping": {"a": {"a": 1, "b": "two"}},
    "integer": 1,
    "optional": None,
}
RAW = b'{"a":1,"nested":{"a":1,"b":"two"},"nested_list":[{"a":1,"b":"two"}],"nested_mapping":{"a":{"a":1,"b":"two"}},"integer":1,"b":"b","c":[],"optional":null}'
MSGPACK_RAW = b"\x88\xa1a\x01\xa6nested\x82\xa1a\x01\xa1b\xa3two\xabnested_list\x91\x82\xa1a\x01\xa1b\xa3two\xaenested_mapping\x81\xa1a\x82\xa1a\x01\xa1b\xa3two\xa7integer\x01\xa1b\xa1b\xa1c\x90\xa8optional\xc0"
COLLECTION_RAW = b'[{"a":1,"nested":{"a":1,"b":"two"},"nested_list":[{"a":1,"b":"two"}],"nested_mapping":{"a":{"a":1,"b":"two"}},"integer":1,"b":"b","c":[],"optional":null}]'
STRUCTURED = DC(
    a=1,
    b="b",
    c=[],
    nested=NestedDC(a=1, b="two"),
    nested_list=[NestedDC(a=1, b="two")],
    nested_mapping={"a": NestedDC(a=1, b="two")},
    optional=None,
    integer=1,
)


@pytest.fixture(name="dto_factory")
def fx_backend_factory() -> type[DataclassDTO]:
    class Factory(DataclassDTO):
        config = DTOConfig()
        model_type = DC

    return Factory


@pytest.fixture(name="asgi_connection")
def fx_asgi_connection() -> Request[Any, Any, Any]:
    @get("/", name="handler_id", media_type=MediaType.JSON)
    def _handler() -> None: ...

    return RequestFactory().get(path="/", route_handler=_handler)


def test_backend_parse_raw_json(dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]) -> None:
    assert (
        to_builtins(
            DTOBackend(
                dto_factory=dto_factory,
                field_definition=FieldDefinition.from_annotation(DC),
                model_type=DC,
                wrapper_attribute_name=None,
                is_data_field=True,
                handler_id="test",
            ).parse_raw(RAW, asgi_connection)
        )
        == DESTRUCTURED
    )


def test_backend_parse_raw_msgpack(dto_factory: type[DataclassDTO]) -> None:
    @get("/", name="handler_id", media_type=MediaType.MESSAGEPACK)
    def _handler() -> None: ...

    asgi_connection = RequestFactory().get(
        path="/", route_handler=_handler, headers={"Content-Type": MediaType.MESSAGEPACK}
    )
    assert (
        to_builtins(
            DTOBackend(
                dto_factory=dto_factory,
                field_definition=FieldDefinition.from_annotation(DC),
                model_type=DC,
                wrapper_attribute_name=None,
                is_data_field=True,
                handler_id="test",
            ).parse_raw(MSGPACK_RAW, asgi_connection)
        )
        == DESTRUCTURED
    )


def test_backend_parse_unsupported_media_type(
    dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]
) -> None:
    @get("/", name="handler_id", media_type="text/css")
    def _handler() -> None: ...

    asgi_connection = RequestFactory().get(path="/", route_handler=_handler, headers={"Content-Type": "text/css"})

    with pytest.raises(SerializationException):
        DTOBackend(
            dto_factory=dto_factory,
            field_definition=FieldDefinition.from_annotation(DC),
            model_type=DC,
            wrapper_attribute_name=None,
            is_data_field=True,
            handler_id="test",
        ).parse_raw(b"", asgi_connection)


def test_backend_iterable_annotation(dto_factory: type[DataclassDTO]) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(list[DC]),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    field_definition = FieldDefinition.from_annotation(backend.annotation)
    assert field_definition.origin is list
    assert field_definition.has_inner_subclass_of(Struct)


def test_backend_scalar_annotation(dto_factory: type[DataclassDTO]) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DC),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    assert FieldDefinition.from_annotation(backend.annotation).is_subclass_of(Struct)


def test_backend_populate_data_from_builtins(
    dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]
) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DC),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    data = backend.populate_data_from_builtins(builtins=DESTRUCTURED, asgi_connection=asgi_connection)
    assert data == STRUCTURED


def test_backend_create_openapi_schema(dto_factory: type[DataclassDTO]) -> None:
    @post("/", dto=dto_factory, name="test")
    def handler(data: JSONBody[DC]) -> DC:
        return data

    app = Litestar(route_handlers=[handler])

    creator = SchemaCreator(plugins=app.plugins.openapi)
    ref = dto_factory.create_openapi_schema(
        route_handler=app.get_handler_index_by_name("test")["handler"],  # type: ignore[index]
        field_definition=FieldDefinition.from_annotation(DC),
        schema_creator=creator,
    )
    schemas = creator.schema_registry.generate_components_schemas()
    assert isinstance(ref, Reference)
    schema = schemas[ref.value]
    assert schema.title == "FactoryResponseBody"
    assert schema.properties is not None
    a, b, c = schema.properties["a"], schema.properties["b"], schema.properties["c"]
    assert isinstance(a, Schema)
    assert a.type == "integer"
    assert isinstance(b, Schema)
    assert b.type == "string"
    assert isinstance(c, Schema)
    assert c.type == "array"
    assert isinstance(c.items, Schema)
    assert c.items.type == "integer"
    assert isinstance(nested := schema.properties["nested"], Reference)  # noqa: RUF018
    nested_schema = schemas[nested.value]
    assert nested_schema.title == "FactoryResponseBody.nested"
    assert nested_schema.properties is not None
    nested_a, nested_b = nested_schema.properties["a"], nested_schema.properties["b"]
    assert isinstance(nested_a, Schema)
    assert nested_a.type == "integer"
    assert isinstance(nested_b, Schema)
    assert nested_b.type == "string"


def test_backend_model_name_uniqueness(dto_factory: type[DataclassDTO]) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DC),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    unique_names: set = set()

    field_definition = TransferDTOFieldDefinition.from_dto_field_definition(
        field_definition=DTOFieldDefinition.from_field_definition(
            field_definition=FieldDefinition.from_kwarg(annotation=int, name="a"),
            default_factory=None,
            dto_field=DTOField(),
            model_name="some_module.SomeModel",
        ),
        serialization_name="a",
        transfer_type=SimpleType(field_definition=FieldDefinition.from_annotation(int), nested_field_info=None),
        is_partial=False,
        is_excluded=False,
    )

    for _ in range(100):
        model_class = backend.create_transfer_model_type("some_module.SomeModel", field_definitions=(field_definition,))
        unique_names.add(model_class.__name__)

    assert len(unique_names) == 100


def test_backend_populate_data_from_raw(
    dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]
) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DC),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    data = backend.populate_data_from_raw(RAW, asgi_connection)
    assert data == STRUCTURED


def test_backend_populate_collection_data_from_raw(
    dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]
) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(list[DC]),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    data = backend.populate_data_from_raw(COLLECTION_RAW, asgi_connection)
    assert data == [STRUCTURED]


def test_backend_encode_data(dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DC),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=False,
    )
    data = backend.encode_data(STRUCTURED)
    assert encode_json(data) == RAW


def test_backend_encode_collection_data(
    dto_factory: type[DataclassDTO], asgi_connection: Request[Any, Any, Any]
) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(list[DC]),
        model_type=DC,
        wrapper_attribute_name=None,
        is_data_field=False,
    )
    data = backend.encode_data([STRUCTURED])
    assert encode_json(data) == COLLECTION_RAW


def test_backend_encode_optional_nested_none() -> None:
    """Encoding a model with an optional nested field set to None should not crash."""

    class OuterDTO(DataclassDTO[OptionalNestedOuter]):
        config = DTOConfig()

    backend = DTOBackend(
        handler_id="test",
        dto_factory=OuterDTO,
        field_definition=FieldDefinition.from_annotation(OptionalNestedOuter),
        model_type=OptionalNestedOuter,
        wrapper_attribute_name=None,
        is_data_field=False,
    )
    data = backend.encode_data(OptionalNestedOuter(name="test", inner=None))
    result = to_builtins(data)
    assert result["name"] == "test"
    assert result["inner"] is None


@dataclass
class DefaultsDC:
    a: int
    b: str
    c: Optional[str] = None
    d: int = 5


class RaisingAttribute:
    a = 1
    b = "two"

    def __init__(self, raising: str) -> None:
        self.raising = raising

    def __getattribute__(self, name: str) -> Any:
        if name == object.__getattribute__(self, "raising"):
            raise AttributeError(name)
        return object.__getattribute__(self, name)


class PartialDefaultsDTO(DataclassDTO[DefaultsDC]):
    config = DTOConfig(partial=True)


class DefaultingAccessorDTO(DataclassDTO[DefaultsDC]):
    attribute_accessor = staticmethod(lambda obj, attr: getattr(obj, attr, "default"))


def _defaults_backend(
    dto_factory: type[DataclassDTO] = DataclassDTO[DefaultsDC], is_data_field: bool = False
) -> DTOBackend:
    return DTOBackend(
        handler_id="test",
        dto_factory=dto_factory,
        field_definition=FieldDefinition.from_annotation(DefaultsDC),
        model_type=DefaultsDC,
        wrapper_attribute_name=None,
        is_data_field=is_data_field,
    )


@pytest.mark.parametrize(
    ("dto_factory", "source", "expected"),
    [
        pytest.param(DataclassDTO[DefaultsDC], SimpleNamespace(a=1, b="two"), {"c": None, "d": 5}, id="absent"),
        pytest.param(DataclassDTO[DefaultsDC], RaisingAttribute("c"), {"c": None, "d": 5}, id="raising"),
        pytest.param(PartialDefaultsDTO, SimpleNamespace(a=1, b="two"), {}, id="partial"),
        pytest.param(DefaultingAccessorDTO, SimpleNamespace(a=1, b="two"), {"c": None, "d": "default"}, id="accessor"),
    ],
)
def test_backend_encode_object_lacking_defaulted_attribute(
    dto_factory: type[DataclassDTO], source: Any, expected: dict[str, Any]
) -> None:
    assert to_builtins(_defaults_backend(dto_factory).encode_data(source)) == {"a": 1, "b": "two", **expected}


def test_backend_encode_reads_defaulted_attribute_with_its_default() -> None:
    source = inspect.getsource(_defaults_backend()._encode_data)

    assert re.search(r"\(a=(\w+)\.a, b=\1\.b, c=getattr\(\1, 'c', None\), d=getattr\(\1, 'd', \w+\)\)", source)


@pytest.mark.parametrize(
    "source", [pytest.param(SimpleNamespace(a=1), id="absent"), pytest.param(RaisingAttribute("b"), id="raising")]
)
def test_backend_encode_object_lacking_required_attribute(source: Any) -> None:
    with pytest.raises(TypeError, match="Missing required argument 'b'"):
        _defaults_backend().encode_data(source)


class FactoryValue:
    pass


class MutableDefaultsModel(pydantic.BaseModel):
    a: int
    factory: object = pydantic.Field(default_factory=FactoryValue)
    mutable: object = []


@pytest.mark.parametrize(("field_name", "default_type"), [("factory", FactoryValue), ("mutable", list)])
def test_backend_encode_objects_lacking_mutable_default_attribute_do_not_share_it(
    field_name: str, default_type: type
) -> None:
    backend = DTOBackend(
        handler_id="test",
        dto_factory=PydanticDTO[MutableDefaultsModel],
        field_definition=FieldDefinition.from_annotation(MutableDefaultsModel),
        model_type=MutableDefaultsModel,
        wrapper_attribute_name=None,
        is_data_field=False,
    )
    sources = [SimpleNamespace(a=1, factory=[1], mutable=[1]) for _ in range(2)]
    for source in sources:
        delattr(source, field_name)

    first, second = (getattr(backend.encode_data(source), field_name) for source in sources)

    assert type(first) is type(second) is default_type
    assert first is not second


@pytest.mark.parametrize(
    ("is_data_field", "use"),
    [
        pytest.param(True, lambda backend: backend.encode_data(DefaultsDC(a=1, b="two")), id="request"),
        pytest.param(False, lambda backend: backend.transfer_data_from_builtins({"a": 1}), id="return"),
    ],
)
def test_backend_used_in_the_other_direction_raises(is_data_field: bool, use: Callable[[DTOBackend], Any]) -> None:
    with pytest.raises(
        DTOFactoryException,
        match=rf"^This DTO backend was created for {'request' if is_data_field else 'return'} data ",
    ):
        use(_defaults_backend(is_data_field=is_data_field))


class SubDC(DC):
    pass


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(STRUCTURED, id="instance"),
        pytest.param(SubDC(**vars(STRUCTURED)), id="subclass"),
        pytest.param(DESTRUCTURED, id="mapping"),
        pytest.param(
            SimpleNamespace(**{k: v for k, v in vars(STRUCTURED).items() if k not in {"b", "c"}}), id="defaults"
        ),
    ],
)
def test_backend_encode_model_with_nested_fields(source: Any) -> None:
    backend = DTOBackend(DataclassDTO[DC], FieldDefinition.from_annotation(DC), False, DC, None, handler_id="test")

    assert encode_json(backend.encode_data(source)) == RAW
    with pytest.raises(TypeError, match="Missing required argument 'nested'"):
        backend.encode_data(SimpleNamespace(a=1, nested_list=[], nested_mapping={}, integer=1))


def _custom_accessor(obj: object, attr: str) -> Any:
    return getattr(obj, attr)


@pytest.mark.parametrize("accessor", [getattr, _custom_accessor])
def test_backend_transfer_nested_model_through_access_chain(
    asgi_connection: Request[Any, Any, Any], accessor: Callable[[object, str], Any]
) -> None:
    class Factory(DataclassDTO):
        config = DTOConfig(max_nested_depth=2)
        attribute_accessor = accessor  # type: ignore[assignment]

    return_backend, data_backend = (
        DTOBackend(
            handler_id="test",
            dto_factory=Factory,
            field_definition=FieldDefinition.from_annotation(DeepNestedOuter),
            model_type=DeepNestedOuter,
            wrapper_attribute_name=None,
            is_data_field=is_data_field,
        )
        for is_data_field in (False, True)
    )
    structured = DeepNestedOuter(name="test", middle=DeepNestedMiddle(inner=NestedDC(a=1, b="two")))
    destructured = {"name": "test", "middle": {"inner": {"a": 1, "b": "two"}}}

    assert to_builtins(return_backend.encode_data(structured)) == destructured
    assert data_backend.populate_data_from_builtins(destructured, asgi_connection) == structured


def test_backend_transfer_nested_model_behind_non_word_field_name() -> None:
    class Factory(DataclassDTO):
        config = DTOConfig()

    model_type = make_dataclass("NonWordFieldName", [("name", str), ("a\u00b7b", NestedDC)])
    backend = DTOBackend(
        handler_id="test",
        dto_factory=Factory,
        field_definition=FieldDefinition.from_annotation(model_type),
        model_type=model_type,
        wrapper_attribute_name=None,
        is_data_field=False,
    )

    instance = model_type(name="test", **{"a\u00b7b": NestedDC(a=1, b="two")})

    assert to_builtins(backend.encode_data(instance)) == {"name": "test", "a\u00b7b": {"a": 1, "b": "two"}}


@pytest.mark.parametrize(
    "field_names",
    [
        pytest.param(("class", "b"), id="keyword"),
        pytest.param(("\u00b5", "\u03bc"), id="nfkc_pair"),
        pytest.param(("\ufb01eld",), id="nfkc_unstable"),
        pytest.param(("__debug__",), id="debug"),
    ],
)
def test_backend_transfer_field_name_not_valid_as_attribute_syntax(
    asgi_connection: Request[Any, Any, Any], field_names: tuple[str, ...]
) -> None:
    class Factory(MsgspecDTO):
        config = DTOConfig(underscore_fields_private=False)

    model_type = msgspec.defstruct("AttributeSyntaxFieldNames", [(name, int) for name in field_names])
    return_backend, data_backend = (
        DTOBackend(
            handler_id="test",
            dto_factory=Factory,
            field_definition=FieldDefinition.from_annotation(model_type),
            model_type=model_type,
            wrapper_attribute_name=None,
            is_data_field=is_data_field,
        )
        for is_data_field in (False, True)
    )
    destructured = {name: index for index, name in enumerate(field_names, start=1)}
    structured = model_type(**destructured)

    assert to_builtins(return_backend.encode_data(structured)) == destructured
    assert data_backend.populate_data_from_builtins(destructured, asgi_connection) == structured


def test_transfer_only_touches_included_attributes() -> None:
    """Ensure attribute that are not included are never touched in any way during
    transfer.

    https://github.com/litestar-org/litestar/issues/2125
    """
    mock = MagicMock()

    @dataclass()
    class Foo:
        id: str
        bar: str = ""

    class Factory(DataclassDTO):
        config = DTOConfig(include={"id"})

    backend = DTOBackend(
        handler_id="test",
        dto_factory=Factory,
        field_definition=TransferDTOFieldDefinition.from_annotation(Foo),
        model_type=Foo,
        wrapper_attribute_name=None,
        is_data_field=False,
    )

    Foo.bar = property(fget=lambda s: mock(return_value=""), fset=lambda s, v: None)  # type: ignore[assignment]

    backend.encode_data(Foo(id="1"))
    assert mock.call_count == 0


def test_custom_attribute_accessor() -> None:
    mock = MagicMock()

    @dataclass()
    class Foo:
        id: str
        bar: str = ""

    def my_getattr(obj: object, attr: str) -> Any:
        mock(attr)
        return getattr(obj, attr)

    class MyDataclassDTO(DataclassDTO):
        attribute_accessor = my_getattr  # type: ignore[assignment]

    class Factory(MyDataclassDTO):
        config = DTOConfig(include={"id"})

    backend = DTOBackend(
        handler_id="test",
        dto_factory=Factory,
        field_definition=TransferDTOFieldDefinition.from_annotation(Foo),
        model_type=Foo,
        wrapper_attribute_name=None,
        is_data_field=False,
    )

    backend.encode_data(Foo(id="1"))
    mock.assert_called_once_with("id")


def test_codegen_attribute_accessor_not_used_when_default() -> None:
    # when no custom 'attribute_accessor' is used, we expect the logic to be skipped
    # entirely, and plain 'obj.value' attribute access to be performed, as this is more
    # performant than using the default 'getattr'

    @dataclass()
    class Foo:
        some_field: str

    class Factory(DataclassDTO):
        config = DTOConfig()

    return_backend, data_backend = (
        DTOBackend(
            handler_id="test",
            dto_factory=Factory,
            field_definition=TransferDTOFieldDefinition.from_annotation(Foo),
            model_type=Foo,
            wrapper_attribute_name=None,
            is_data_field=is_data_field,
        )
        for is_data_field in (False, True)
    )

    to_model_source = inspect.getsource(data_backend._transfer_to_model_type)
    encode_source = inspect.getsource(return_backend._encode_data)

    assert ".some_field" in to_model_source
    assert ".some_field" in encode_source
    assert "__getattr_impl" not in to_model_source
    assert "__getattr_impl" not in encode_source


def test_parse_model_nested_exclude(create_module: Callable[[str], ModuleType]) -> None:
    module = create_module(
        """
from dataclasses import dataclass
from typing import List

from litestar.dto import DataclassDTO

@dataclass
class NestedNestedModel:
    e: int
    f: int

@dataclass
class NestedModel:
    c: int
    d: list[NestedNestedModel]

@dataclass
class Model:
    a: int
    b: NestedModel

dto_type = DataclassDTO[Model]
    """
    )

    class Factory(DataclassDTO):
        config = DTOConfig(max_nested_depth=2, exclude={"a", "b.c", "b.d.0.e"})

    backend = DTOBackend(
        handler_id="test",
        dto_factory=Factory,
        field_definition=FieldDefinition.from_annotation(module.Model),
        model_type=module.Model,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    parsed = backend.parsed_field_definitions
    assert next(f for f in parsed if f.name == "a").is_excluded
    assert parsed[1].name == "b"
    b_transfer_type = parsed[1].transfer_type
    assert isinstance(b_transfer_type, SimpleType)
    b_nested_info = b_transfer_type.nested_field_info
    assert b_nested_info is not None
    assert next(f for f in b_nested_info.field_definitions if f.name == "c").is_excluded
    assert b_nested_info.field_definitions[1].name == "d"
    b_d_transfer_type = b_nested_info.field_definitions[1].transfer_type
    assert isinstance(b_d_transfer_type, CollectionType)
    assert isinstance(b_d_transfer_type.inner_type, SimpleType)
    b_d_nested_info = b_d_transfer_type.inner_type.nested_field_info
    assert b_d_nested_info is not None
    assert next(f for f in b_d_nested_info.field_definitions if f.name == "e").is_excluded
    assert b_d_nested_info.field_definitions[1].name == "f"


def test_parse_model_nested_include(create_module: Callable[[str], ModuleType]) -> None:
    module = create_module(
        """
from dataclasses import dataclass
from typing import List

from litestar.dto import DataclassDTO

@dataclass
class NestedNestedModel:
    e: int
    f: int

@dataclass
class NestedModel:
    c: int
    d: list[NestedNestedModel]

@dataclass
class Model:
    a: int
    b: NestedModel

dto_type = DataclassDTO[Model]
    """
    )

    class Factory(DataclassDTO):
        config = DTOConfig(max_nested_depth=2, include={"a", "b.c", "b.d.0.e"})

    backend = DTOBackend(
        handler_id="test",
        dto_factory=Factory,
        field_definition=FieldDefinition.from_annotation(module.Model),
        model_type=module.Model,
        wrapper_attribute_name=None,
        is_data_field=True,
    )
    parsed = backend.parsed_field_definitions
    assert not next(f for f in parsed if f.name == "a").is_excluded
    assert parsed[1].name == "b"
    b_transfer_type = parsed[1].transfer_type
    assert isinstance(b_transfer_type, SimpleType)
    b_nested_info = b_transfer_type.nested_field_info
    assert b_nested_info is not None
    assert not next(f for f in b_nested_info.field_definitions if f.name == "c").is_excluded
    assert b_nested_info.field_definitions[1].name == "d"
    b_d_transfer_type = b_nested_info.field_definitions[1].transfer_type
    assert isinstance(b_d_transfer_type, CollectionType)
    assert isinstance(b_d_transfer_type.inner_type, SimpleType)
    b_d_nested_info = b_d_transfer_type.inner_type.nested_field_info
    assert b_d_nested_info is not None
    assert not next(f for f in b_d_nested_info.field_definitions if f.name == "e").is_excluded
    assert b_d_nested_info.field_definitions[1].name == "f"


@pytest.mark.parametrize(
    ("constraint_kwargs",),
    (
        ({},),
        ({"gt": 0, "lt": 2},),
        ({"ge": 0, "le": 2},),
        ({"min_length": 1, "max_length": 2},),
        ({"pattern": "test"},),
    ),
)
def test_derived_constraint_kwargs(constraint_kwargs: Any) -> None:
    mock_field = MagicMock(spec=TransferDTOFieldDefinition, is_partial=False)
    mock_field.kwarg_definition = KwargDefinition(
        description="test",
        examples=[Example(value=1)],
        title="test",
        **constraint_kwargs,
    )
    assert _derived_constraint_kwargs(mock_field) == {
        "description": "test",
        "examples": [1],
        "title": "test",
        **constraint_kwargs,
    }


@pytest.mark.parametrize(
    "simple_type, value",
    [
        ("None", [{"value": "hello"}]),
        ("None", None),
        ("None,int", None),
        ("None,int", 1),
        ("None,int", [{"value": "hello"}]),
        ("int", [{"value": "hello"}]),
        ("int", 1),
        ("bool", [{"value": "hello"}]),
        ("bool", True),
        ("bool,str,int", True),
        ("bool,str,int", 1),
        ("bool,str,int", "hello"),
        ("bool,str,int", [{"value": "hello"}]),
        ("bool,Inner", {"value": "hello"}),
        ("bool,Inner", [{"value": "hello"}]),
        ("bool,Inner", True),
    ],
)
def test_transfer_nested_simple_type_union(
    asgi_connection: Request[Any, Any, Any],
    create_module: Callable[[str], ModuleType],
    simple_type: str,
    value: Any,
) -> None:
    # https://github.com/litestar-org/litestar/issues/4273

    module = create_module(f"""
from typing import Union
import msgspec

class Inner(msgspec.Struct):
    value: str

class Outer(msgspec.Struct):
    some_field: Union[{simple_type}, list[Inner]]
""")

    backend = DTOBackend(
        handler_id="test",
        dto_factory=MsgspecDTO[module.Outer],  # type: ignore[name-defined]
        field_definition=TransferDTOFieldDefinition.from_annotation(module.Outer),
        model_type=module.Outer,
        wrapper_attribute_name=None,
        is_data_field=True,
    )

    data = backend.populate_data_from_builtins({"some_field": value}, asgi_connection)
    assert isinstance(data, module.Outer)
    if isinstance(value, list):
        assert data.some_field == msgspec.convert(value, type=list[module.Inner])  # type: ignore[name-defined]
    elif isinstance(value, dict):
        assert data.some_field == msgspec.convert(value, type=module.Inner)
    else:
        assert data.some_field == value


def test_nested_union_with_multiple_composite_types_raises(
    asgi_connection: Request[Any, Any, Any],
    create_module: Callable[[str], ModuleType],
) -> None:
    module = create_module("""
from typing import Union
import dataclasses

@dataclasses.dataclass
class Inner:
    value: str


@dataclasses.dataclass
class Outer:
    some_field: Union[list[str], dict[str, str], Inner]
""")

    with pytest.raises(
        RuntimeError,
        match=re.escape(
            "Multiple composite types within unions are not supported. Received: list[str], dict[str, str]"
        ),
    ):
        DTOBackend(
            handler_id="test",
            dto_factory=DataclassDTO[module.Outer],  # type: ignore[name-defined]
            field_definition=TransferDTOFieldDefinition.from_annotation(module.Outer),
            model_type=module.Outer,
            wrapper_attribute_name=None,
            is_data_field=True,
        )


class Cents:
    def __init__(self, value: int) -> None:
        self.value = value

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Cents) and other.value == self.value


@dataclass
class Price:
    amount: Cents


def test_backend_populate_data_from_raw_without_connection() -> None:
    backend = DataclassDTO[DC].create_for_field_definition(FieldDefinition.from_annotation(JSONBody[DC], name="data"))

    assert backend.populate_data_from_raw(RAW) == STRUCTURED


def test_backend_populate_data_from_builtins_without_connection() -> None:
    backend = DataclassDTO[DC].create_for_field_definition(FieldDefinition.from_annotation(JSONBody[DC], name="data"))

    assert backend.populate_data_from_builtins(DESTRUCTURED) == STRUCTURED


def test_backend_encode_data_without_connection() -> None:
    backend = DataclassDTO[DC].create_for_field_definition(FieldDefinition.from_annotation(DC))

    encoded = backend.encode_data(STRUCTURED)

    assert isinstance(encoded, backend.transfer_model_type)
    assert to_builtins(encoded) == DESTRUCTURED


def test_backend_populate_data_from_raw_with_media_type() -> None:
    backend = DataclassDTO[DC].create_for_field_definition(FieldDefinition.from_annotation(JSONBody[DC], name="data"))

    assert backend.populate_data_from_raw(MSGPACK_RAW, media_type=RequestEncodingType.MESSAGEPACK) == STRUCTURED


@pytest.mark.parametrize(
    "populate",
    [
        lambda backend: backend.populate_data_from_raw(b'{"amount":1250}'),
        lambda backend: backend.populate_data_from_builtins({"amount": 1250}),
    ],
)
def test_backend_type_decoders_given_at_construction(populate: Callable[[DTOBackend], Any]) -> None:
    backend = DataclassDTO[Price].create_for_field_definition(
        FieldDefinition.from_annotation(JSONBody[Price], name="data"),
        type_decoders=[(lambda target_type: target_type is Cents, lambda target_type, value: target_type(value))],
    )

    assert populate(backend) == Price(amount=Cents(1250))


@pytest.mark.parametrize(
    "annotation, expected",
    [
        pytest.param(Annotated[int, annotated_types.Ge(1)], (Meta(ge=1),), id="derived"),
        pytest.param(Annotated[int, Meta(ge=1), annotated_types.Ge(3)], (Meta(ge=1),), id="own_meta_wins"),
        pytest.param(
            Annotated[int, Meta(ge=1), annotated_types.Le(5)], (Meta(ge=1), Meta(le=5)), id="own_meta_and_derived"
        ),
        pytest.param(Annotated[int, Meta(gt=0), annotated_types.Ge(5)], (Meta(gt=0),), id="own_meta_conflict"),
        pytest.param(Annotated[Decimal, annotated_types.Gt(0)], (), id="derived_rejected_type"),
        pytest.param(Annotated[int, annotated_types.Ge(1.5)], (), id="derived_rejected_value"),
        pytest.param(Annotated[date, annotated_types.Ge(date(2020, 1, 1))], (), id="derived_not_numeric"),
        pytest.param(Annotated[int, annotated_types.Ge(1), annotated_types.Gt(0)], (), id="derived_conflict"),
        pytest.param(Annotated[str, KwargDefinition(min_length=2, ge=1)], (Meta(min_length=2),), id="partly_rejected"),
    ],
)
def test_constraints_for_field_definition(annotation: Any, expected: tuple[Meta, ...]) -> None:
    field_definition = FieldDefinition.from_annotation(annotation)
    assert _constraints_for_field_definition(field_definition, field_definition.annotation) == expected


@dataclass
class UnionMemberA:
    a: int


@dataclass
class UnionMemberB:
    b: int


@dataclass
class UnionHolder:
    f: Union[UnionMemberA, UnionMemberB]


_UNION_HOLDER_BACKEND_KWARGS: dict[str, Any] = {
    "dto_factory": DataclassDTO[UnionHolder],
    "field_definition": FieldDefinition.from_annotation(UnionHolder),
    "model_type": UnionHolder,
    "wrapper_attribute_name": None,
    "is_data_field": True,
}


@pytest.mark.parametrize(
    "method_name", ["parse_raw", "parse_builtins", "populate_data_from_raw", "populate_data_from_builtins"]
)
def test_backend_subclass_with_own_parsing_is_not_checked(method_name: str) -> None:
    own_parsing_backend = type("OwnParsingBackend", (DTOBackend,), {method_name: lambda self, *args: None})

    own_parsing_backend(**_UNION_HOLDER_BACKEND_KWARGS)
    with pytest.raises(InvalidAnnotationException):
        DTOBackend(**_UNION_HOLDER_BACKEND_KWARGS)


def test_startup_error_falls_back_to_msgspec_message_when_field_search_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_search(*args: Any) -> Any:
        raise KeyError("f")

    monkeypatch.setattr("litestar.dto._backend.find_rejected_field", failing_search)

    with pytest.raises(InvalidAnnotationException) as exc_info:
        DTOBackend(**_UNION_HOLDER_BACKEND_KWARGS)

    assert isinstance(exc_info.value.__cause__, TypeError)
    assert (
        str(exc_info.value) == f"msgspec cannot decode the transfer model of 'UnionHolder': {exc_info.value.__cause__}"
    )


def test_create_for_annotation() -> None:
    data_backend = DataclassDTO[DC].create_for_annotation(JSONBody[DC])
    return_backend = DataclassDTO[DC].create_for_annotation(DC)

    assert data_backend.populate_data_from_raw(RAW) == STRUCTURED
    assert to_builtins(return_backend.encode_data(STRUCTURED)) == DESTRUCTURED


def test_create_for_annotation_decodes_with_the_media_type_of_the_body() -> None:
    backend = DataclassDTO[DC].create_for_annotation(MsgPackBody[DC])

    assert backend.populate_data_from_raw(msgspec.msgpack.encode(msgspec.json.decode(RAW))) == STRUCTURED


def test_create_for_annotation_type_decoders() -> None:
    backend = DataclassDTO[Price].create_for_annotation(
        JSONBody[Price],
        type_decoders=[(lambda target_type: target_type is Cents, lambda target_type, value: target_type(value))],
    )

    assert backend.populate_data_from_raw(b'{"amount":1250}') == Price(amount=Cents(1250))
