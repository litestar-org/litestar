# pyright: reportUnnecessaryTypeIgnoreComment=false

import dataclasses
from typing import Annotated, Any
from unittest.mock import ANY

import pydantic as pydantic_v2
import pytest
from pydantic_core import core_schema

from litestar import Litestar, get, post
from litestar.enums import RequestEncodingType
from litestar.openapi.spec import Schema
from litestar.params import Body, CookieParameter, FromPath, FromQuery, HeaderParameter, JSONBody, QueryParameter
from litestar.plugins.pydantic import PydanticDTO, PydanticInitPlugin, PydanticPlugin
from litestar.serialization import decode_json
from litestar.status_codes import HTTP_400_BAD_REQUEST
from litestar.testing import TestClient, create_test_client
from tests.unit.test_plugins.test_pydantic.models import PydanticPerson

from . import BaseModelType, PydanticVersion


@pytest.mark.parametrize(("meta",), [(None,), (Body(media_type=RequestEncodingType.URL_ENCODED),)])
def test_pydantic_v2_validation_error_raises_400(meta: Any) -> None:
    class Model(pydantic_v2.BaseModel):
        foo: str = pydantic_v2.Field(max_length=2)

    ModelDTO = PydanticDTO[Model]

    annotation: Any
    annotation = Annotated[Model, meta] if meta is not None else Model

    @post(dto=ModelDTO, signature_namespace={"annotation": annotation})
    def handler(data: JSONBody[annotation]) -> Any:  # pyright: ignore[reportInvalidTypeForm]
        return data

    model_json = {"foo": "too long"}
    expected_errors: list[dict[str, Any]]

    expected_errors = [
        {
            "type": "string_too_long",
            "loc": ["foo"],
            "msg": "String should have at most 2 characters",
            "input": "too long",
            "ctx": {"max_length": 2},
        }
    ]

    with create_test_client(route_handlers=handler) as client:
        kws = {"data": model_json} if meta else {"json": model_json}
        response = client.post("/", **kws)  # type: ignore[arg-type]

        extra = response.json()["extra"]
        extra[0].pop("url")

        assert response.status_code == 400
        assert extra == expected_errors


def test_default_error_handling() -> None:
    @post("/{param:int}")
    def my_route_handler(param: FromPath[int], data: JSONBody[PydanticPerson]) -> None: ...

    with create_test_client(my_route_handler) as client:
        response = client.post("/123", json={"first_name": "moishe"})
        extra = response.json().get("extra")
        assert extra is not None
        assert len(extra) == 5


def test_serialize_raw_errors_v2() -> None:
    # https://github.com/litestar-org/litestar/issues/2365
    class User(pydantic_v2.BaseModel):
        user_id: int

        @pydantic_v2.field_validator("user_id")
        @classmethod
        def validate_user_id(cls, user_id: int) -> None:
            raise ValueError("user id must be greater than 0")

    @post("/", dto=PydanticDTO[User])
    async def create_user(data: JSONBody[User]) -> User:
        return data

    with create_test_client(create_user) as client:
        response = client.post("/", json={"user_id": -1})
        extra = response.json().get("extra")
        assert extra == [
            {
                "type": "value_error",
                "loc": ["user_id"],
                "msg": "Value error, user id must be greater than 0",
                "input": -1,
                "ctx": {"error": "ValueError"},
                "url": ANY,
            }
        ]


def test_signature_model_invalid_input(base_model: BaseModelType, pydantic_version: PydanticVersion) -> None:
    class OtherChild(base_model):  # type: ignore[misc, valid-type]
        val: list[int]

    class Child(base_model):  # type: ignore[misc, valid-type]
        val: int
        other_val: int

    class Parent(base_model):  # type: ignore[misc, valid-type]
        child: Child
        other_child: OtherChild

    @post("/")
    def test(
        data: JSONBody[Parent],
        int_param: FromQuery[int],
        length_param: Annotated[str, QueryParameter(min_length=2)],
        int_header: Annotated[int, HeaderParameter(name="X-SOME-INT")],
        int_cookie: Annotated[int, CookieParameter(name="int-cookie")],
    ) -> None: ...

    with create_test_client(route_handlers=[test], signature_types=[Parent]) as client:
        client.cookies.update({"int-cookie": "cookie"})
        response = client.post(
            "/",
            json={"child": {"val": "a", "other_val": "b"}, "other_child": {"val": [1, "c"]}},
            params={"int_param": "param", "length_param": "d"},
            headers={"X-SOME-INT": "header"},
        )

        assert response.status_code == HTTP_400_BAD_REQUEST

        data = response.json()

        assert data.get("extra") == [
            {
                "message": "Input should be a valid integer, unable to parse string as an integer",
                "key": "child.val",
                "source": "body",
            },
            {
                "message": "Input should be a valid integer, unable to parse string as an integer",
                "key": "child.other_val",
                "source": "body",
            },
            {
                "message": "Input should be a valid integer, unable to parse string as an integer",
                "key": "other_child.val[1]",
                "source": "body",
            },
            {"message": "Expected `int`, got `str`", "key": "int_param", "source": "query"},
            {"message": "Expected `str` of length >= 2", "key": "length_param", "source": "query"},
            {"message": "Expected `int`, got `str`", "key": "X-SOME-INT", "source": "header"},
            {"message": "Expected `int`, got `str`", "key": "int-cookie", "source": "cookie"},
        ]


class V2ModelWithPrivateFields(pydantic_v2.BaseModel):
    _field: str = pydantic_v2.PrivateAttr()
    bar: str


@pytest.mark.parametrize("model_type", [V2ModelWithPrivateFields])
def test_private_fields(model_type: BaseModelType) -> None:
    @post("/")
    async def handler(data: JSONBody[V2ModelWithPrivateFields]) -> V2ModelWithPrivateFields:
        return data

    with create_test_client([handler]) as client:
        res = client.post("/", json={"bar": "value"})
        assert res.status_code == 201
        assert res.json() == {"bar": "value"}


@pytest.mark.parametrize(
    ("base_model", "type_", "in_"),
    [
        pytest.param(pydantic_v2.BaseModel, pydantic_v2.JsonValue, {"foo": "bar"}, id="pydantic_v2.JsonValue"),
        pytest.param(
            pydantic_v2.BaseModel, pydantic_v2.IPvAnyAddress, "127.0.0.1", id="pydantic_v2.IPvAnyAddress (v4)"
        ),
        pytest.param(
            pydantic_v2.BaseModel,
            pydantic_v2.IPvAnyAddress,
            "2001:db8::ff00:42:8329",
            id="pydantic_v2.IPvAnyAddress (v6)",
        ),
        pytest.param(
            pydantic_v2.BaseModel, pydantic_v2.IPvAnyInterface, "127.0.0.1/24", id="pydantic_v2.IPvAnyInterface (v4)"
        ),
        pytest.param(
            pydantic_v2.BaseModel,
            pydantic_v2.IPvAnyInterface,
            "2001:db8::ff00:42:8329/128",
            id="pydantic_v2.IPvAnyInterface (v6)",
        ),
        pytest.param(
            pydantic_v2.BaseModel, pydantic_v2.IPvAnyNetwork, "127.0.0.1/32", id="pydantic_v2.IPvAnyNetwork (v4)"
        ),
        pytest.param(
            pydantic_v2.BaseModel,
            pydantic_v2.IPvAnyNetwork,
            "2001:db8::ff00:42:8329/128",
            id="pydantic_v2.IPvAnyNetwork (v6)",
        ),
        pytest.param(pydantic_v2.BaseModel, pydantic_v2.EmailStr, "test@example.com", id="pydantic_v2.EmailStr"),
    ],
)
def test_dto_with_non_instantiable_types(base_model: BaseModelType, type_: Any, in_: Any) -> None:
    class Model(base_model):  # type: ignore[misc, valid-type]
        foo: type_  # pyright: ignore[reportInvalidTypeForm]

    @post("/", dto=PydanticDTO[Model])
    async def handler(data: JSONBody[Model]) -> Model:
        return data

    with create_test_client(handler) as client:
        res = client.post("/", json={"foo": in_})
        assert res.status_code == 201
        assert res.json() == {"foo": in_}


@pytest.mark.parametrize(
    "plugin_params, response",
    (
        (
            {"exclude": {"alias"}},
            {
                "none": None,
                "default": "default",
            },
        ),
        ({"exclude_defaults": True}, {"alias": "prefer_alias"}),
        ({"exclude_none": True}, {"alias": "prefer_alias", "default": "default"}),
        ({"exclude_unset": True}, {"alias": "prefer_alias"}),
        ({"include": {"alias"}}, {"alias": "prefer_alias"}),
        ({"prefer_alias": True}, {"prefer_alias": "prefer_alias", "default": "default", "none": None}),
    ),
    ids=(
        "Exclude alias field",
        "Exclude default fields",
        "Exclude None field",
        "Exclude unset fields",
        "Include alias field",
        "Use alias in response",
    ),
)
def test_params(plugin_params: dict, response: dict) -> None:
    class ModelV2(pydantic_v2.BaseModel):
        alias: str = pydantic_v2.fields.Field(serialization_alias="prefer_alias")
        default: str = "default"
        none: None = None

    @post("/v2")
    async def handler_v2() -> ModelV2:
        return ModelV2(alias="prefer_alias")

    with create_test_client([handler_v2], plugins=[PydanticPlugin(**plugin_params)]) as client:
        assert client.post("/v2").json() == response


@pytest.mark.parametrize(
    "validate_strict,expect_error",
    [
        (False, False),
        (None, False),
        (True, True),
    ],
)
def test_v2_strict_validate(
    validate_strict: bool,
    expect_error: bool,
) -> None:
    # https://github.com/litestar-org/litestar/issues/3572

    class Model(pydantic_v2.BaseModel):
        test_bool: pydantic_v2.StrictBool

    @post("/")
    async def handler(data: JSONBody[Model]) -> None:
        return None

    plugins = []
    if validate_strict is not None:
        plugins.append(PydanticInitPlugin(validate_strict=validate_strict))

    with create_test_client([handler], plugins=plugins) as client:
        res = client.post("/", json={"test_bool": "YES"})
        assert res.status_code == 400 if expect_error else 201


def test_model_defaults(pydantic_version: PydanticVersion) -> None:
    class Model(pydantic_v2.BaseModel):
        a: int
        b: int = pydantic_v2.Field(default=1)
        c: int = pydantic_v2.Field(default_factory=lambda: 3)

    @post("/")
    async def handler(data: JSONBody[Model]) -> dict[str, int]:
        return {"a": data.a, "b": data.b, "c": data.c}

    with create_test_client([handler]) as client:
        schema = client.app.openapi_schema.components.schemas["test_model_defaults.Model"]
        res = client.post("/", json={"a": 5})
        assert res.status_code == 201
        assert res.json() == {"a": 5, "b": 1, "c": 3}
        assert schema.required == ["a"]
        assert schema.properties["b"].default == 1  # type: ignore[union-attr, index]
        assert schema.properties["c"].default is None  # type: ignore[index, union-attr]


@pytest.mark.parametrize("with_dto", [True, False])
def test_v2_computed_fields(with_dto: bool) -> None:
    # https://github.com/litestar-org/litestar/issues/3656

    class Model(pydantic_v2.BaseModel):
        foo: int = 1

        @pydantic_v2.computed_field
        def bar(self) -> int:
            return 2

        @pydantic_v2.computed_field(examples=[1], json_schema_extra={"title": "this is computed"})
        def baz(self) -> int:
            return 3

    @get("/", return_dto=PydanticDTO[Model] if with_dto else None)
    async def handler() -> Model:
        return Model()

    component_name = "HandlerModelResponseBody" if with_dto else "test_v2_computed_fields.Model"

    with create_test_client([handler]) as client:
        schema = client.app.openapi_schema.components.schemas[component_name]
        res = client.get("/")
        assert isinstance(schema, Schema)
        assert list(schema.properties.keys()) == ["foo", "bar", "baz"]  # type: ignore[union-attr]
        assert schema.properties["baz"].title == "this is computed"  # type: ignore[union-attr, index]
        assert schema.properties["baz"].examples == [1]  # type: ignore[union-attr, index]
        assert res.json() == {"foo": 1, "bar": 2, "baz": 3}


def test_pydantic_v2_round_trip() -> None:
    class Submodel(pydantic_v2.BaseModel):
        bar: str
        baz: list[int]

    class Model(pydantic_v2.BaseModel):
        foo: pydantic_v2.Json[Submodel]

    resp = '{"bar":"abc","baz":[1,2,3]}'

    @get("/")
    async def handler() -> Model:
        return Model(foo=resp)  # type: ignore[arg-type]

    with create_test_client([handler], plugins=[PydanticPlugin(round_trip=True)]) as client:
        assert client.get("/").json() == {"foo": resp}


class _CustomId:
    def __init__(self, value: str) -> None:
        self.value = value

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any) -> Any:
        def validate(value: Any) -> "_CustomId":
            if isinstance(value, cls):
                return value
            if len(value) > 4:
                raise ValueError("id too long")
            return cls(value)

        return core_schema.no_info_plain_validator_function(validate)


@pytest.mark.parametrize("plugins", [[], [PydanticPlugin(validate_strict=True)]])
def test_custom_pydantic_types_as_parameters(plugins: list[Any]) -> None:
    @get("/{custom_id:str}")
    async def handler(
        custom_id: FromPath[_CustomId],
        secret: FromQuery[pydantic_v2.SecretStr],
        url: FromQuery[pydantic_v2.HttpUrl | None] = None,
        any_urls: FromQuery[list[pydantic_v2.AnyUrl] | None] = None,
    ) -> dict[str, Any]:
        assert isinstance(custom_id, _CustomId)
        assert isinstance(secret, pydantic_v2.SecretStr)
        assert url is None or isinstance(url, pydantic_v2.HttpUrl)
        assert all(isinstance(any_url, pydantic_v2.AnyUrl) for any_url in any_urls or [])
        return {
            "custom_id": custom_id.value,
            "secret": secret.get_secret_value(),
            "url": str(url),
            "any_urls": [str(any_url) for any_url in any_urls or []],
        }

    with create_test_client([handler], plugins=plugins) as client:
        response = client.get("/abcd?secret=hunter2&url=https://example.com&any_urls=ftp://a.b&any_urls=http://c.d")
        assert response.status_code == 200
        assert response.json() == {
            "custom_id": "abcd",
            "secret": "hunter2",
            "url": "https://example.com/",
            "any_urls": ["ftp://a.b/", "http://c.d/"],
        }

        assert client.get("/abcd?secret=hunter2").json()["url"] == "None"


def test_custom_pydantic_types_as_parameters_validation_error() -> None:
    @get("/{custom_id:str}")
    async def handler(custom_id: FromPath[_CustomId], url: FromQuery[pydantic_v2.HttpUrl]) -> None:
        return None

    with create_test_client([handler]) as client:
        response = client.get("/toolong?url=https://example.com")
        assert response.status_code == 400
        assert response.json()["extra"] == [
            {"message": "Value error, id too long", "key": "custom_id", "source": "path"}
        ]

        response = client.get("/abcd?url=nope")
        assert response.status_code == 400
        assert response.json()["extra"] == [
            {"message": "Input should be a valid URL, relative URL without a base", "key": "url", "source": "query"}
        ]


def test_custom_pydantic_types_in_body() -> None:
    @dataclasses.dataclass
    class Payload:
        custom_id: _CustomId
        secret: pydantic_v2.SecretStr

    @post("/", signature_namespace={"Payload": Payload})
    async def handler(data: JSONBody[Payload]) -> dict[str, str]:
        return {"custom_id": data.custom_id.value, "secret": data.secret.get_secret_value()}

    with create_test_client([handler]) as client:
        response = client.post("/", json={"custom_id": "abcd", "secret": "hunter2"})
        assert response.status_code == 201
        assert response.json() == {"custom_id": "abcd", "secret": "hunter2"}

        response = client.post("/", json={"custom_id": "toolong", "secret": "hunter2"})
        assert response.status_code == 400
        assert response.json()["extra"] == [
            {"message": "Value error, id too long", "key": "custom_id", "source": "body"}
        ]


def test_custom_pydantic_type_user_type_decoder_takes_precedence() -> None:
    type_decoders = [(lambda t: t is _CustomId, lambda t, v: _CustomId(f"user-{v}"))]

    @get("/handler", type_decoders=type_decoders)
    async def handler(custom_id: FromQuery[_CustomId]) -> str:
        return custom_id.value

    @get("/app")
    async def app_handler(custom_id: FromQuery[_CustomId]) -> str:
        return custom_id.value

    with create_test_client([handler]) as client:
        assert client.get("/handler?custom_id=toolong").text == "user-toolong"

    with TestClient(Litestar([app_handler], type_decoders=type_decoders)) as client:
        assert client.get("/app?custom_id=toolong").text == "user-toolong"


def test_custom_pydantic_types_with_standalone_decoders() -> None:
    @dataclasses.dataclass
    class Payload:
        custom_id: _CustomId
        url: pydantic_v2.HttpUrl

    decoded = decode_json(
        b'{"custom_id": "abcd", "url": "https://example.com"}',
        target_type=Payload,
        type_decoders=PydanticInitPlugin.decoders(),
    )

    assert isinstance(decoded.custom_id, _CustomId)
    assert decoded.custom_id.value == "abcd"
    assert decoded.url == pydantic_v2.HttpUrl("https://example.com")
