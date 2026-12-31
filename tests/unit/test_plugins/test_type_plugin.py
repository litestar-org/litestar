# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Generic, TypeVar

import msgspec
import pytest

from litestar import Controller, Litestar, Router, get, post, websocket_listener, websocket_stream
from litestar._openapi.schema_generation.examples import encode_examples
from litestar.datastructures import ResponseHeader
from litestar.dto import DataclassDTO
from litestar.exceptions import ImproperlyConfiguredException, SerializationException
from litestar.openapi import OpenAPIConfig
from litestar.openapi.datastructures import ResponseSpec
from litestar.openapi.spec import Example, OpenAPIType, Schema
from litestar.params import (
    Body,
    FromCookie,
    FromHeader,
    FromPath,
    FromQuery,
    JSONBody,
    MsgPackBody,
    MultipartBody,
    URLEncodedBody,
)
from litestar.plugins import (
    ConfigurablePlugin,
    InitPlugin,
    OpenAPISchemaPlugin,
    PluginConfig,
    SerializationMode,
    TypePlugin,
)
from litestar.serialization import decode_json, encode_json, get_serializer
from litestar.testing import create_test_client
from litestar.typing import FieldDefinition
from tests.helpers import PREFIX, body_schema, components, response_schema

if TYPE_CHECKING:
    from litestar.config.app import AppConfig


class UserId:
    def __init__(self, value: int) -> None:
        self.value = value

    def __eq__(self, other: object) -> bool:
        return isinstance(other, UserId) and other.value == self.value


class UserIdPlugin(TypePlugin):
    supported_type = UserId

    def decode(self, type_: type[UserId], value: Any, config: None) -> UserId:
        number = int(value)
        if number < 0:
            raise ValueError("must be positive")
        return type_(number)

    def encode(self, value: UserId, config: None) -> int:
        return value.value


@dataclass
class Post:
    author: UserId
    likes: list[UserId]


T = TypeVar("T")


class Box(Generic[T]): ...


@dataclass
class Shelf:
    box: Box[int]


@pytest.mark.parametrize("body_marker", [URLEncodedBody, MultipartBody])
def test_decode_form_field(body_marker: Any) -> None:
    @dataclass
    class Form:
        author: UserId

    @post("/", signature_namespace={"body_marker": body_marker, "Form": Form})
    async def handler(data: body_marker[Form]) -> bool:  # pyright: ignore[reportInvalidTypeForm]
        return bool(data.author == UserId(5))

    with create_test_client([handler], plugins=[UserIdPlugin()]) as client:
        kwargs: dict[str, Any] = (
            {"data": {"author": "5"}} if body_marker is URLEncodedBody else {"files": {"author": (None, "5")}}
        )
        assert client.post("/", **kwargs).json() is True


@pytest.mark.parametrize(
    "body_marker, encode",
    [
        pytest.param(JSONBody, msgspec.json.encode, id="json"),
        pytest.param(MsgPackBody, msgspec.msgpack.encode, id="msgpack"),
    ],
)
def test_decode_and_encode_body(body_marker: Any, encode: Any) -> None:
    @post("/", signature_namespace={"body_marker": body_marker})
    async def handler(data: body_marker[Post]) -> Post:  # pyright: ignore[reportInvalidTypeForm]
        assert data == Post(author=UserId(5), likes=[UserId(6)])
        return data  # type: ignore[no-any-return]

    with create_test_client([handler], plugins=[UserIdPlugin()]) as client:
        response = client.post("/", content=encode({"author": 5, "likes": [6]}))
        assert response.json() == {"author": 5, "likes": [6]}


def test_decode_parameters() -> None:
    @get("/{path:str}")
    async def handler(
        path: FromPath[UserId], query: FromQuery[UserId], header: FromHeader[UserId], cookie: FromCookie[UserId]
    ) -> list[UserId]:
        return [path, query, header, cookie]

    with create_test_client([handler], plugins=[UserIdPlugin()]) as client:
        response = client.get("/1?query=2", headers={"header": "3", "cookie": "cookie=4"})
        assert response.json() == [1, 2, 3, 4]


def test_decode_and_encode_dto() -> None:
    @post("/", dto=DataclassDTO[Post])
    async def handler(data: JSONBody[Post]) -> Post:
        assert data == Post(author=UserId(5), likes=[UserId(6)])
        return data

    with create_test_client([handler], plugins=[UserIdPlugin()]) as client:
        assert client.post("/", json={"author": 5, "likes": [6]}).json() == {"author": 5, "likes": [6]}


def test_decode_and_encode_websocket_listener() -> None:
    @websocket_listener("/", dto=DataclassDTO[Post])
    async def handler(data: Post) -> Post:
        assert data == Post(author=UserId(5), likes=[UserId(6)])
        return data

    with (
        create_test_client([handler], plugins=[UserIdPlugin()]) as client,
        client.websocket_connect("/") as websocket,
    ):
        websocket.send_json({"author": 5, "likes": [6]})
        assert websocket.receive_json() == {"author": 5, "likes": [6]}


def test_decode_gets_value_as_sent() -> None:
    class Raw:
        def __init__(self, value: Any) -> None:
            self.value = value

    class RawPlugin(TypePlugin):
        supported_type = Raw

        def decode(self, type_: type[Raw], value: Any, config: None) -> Raw:
            return Raw(value)

    @post("/", signature_types=[Raw])
    async def handler(data: JSONBody[Raw], raw: FromQuery[Raw]) -> dict[str, Any]:
        return {"body": data.value, "query": raw.value}

    with create_test_client([handler], plugins=[RawPlugin()]) as client:
        response = client.post("/?raw=1", json={"title": 1, "tags": ["a", 2]})
        assert response.json() == {"body": {"title": 1, "tags": ["a", 2]}, "query": "1"}


def test_invalid_value() -> None:
    @post("/")
    async def handler(data: JSONBody[Post]) -> None: ...

    with create_test_client([handler], plugins=[UserIdPlugin()]) as client:
        response = client.post("/", json={"author": 1, "likes": [2, -1]})
        assert response.status_code == 400
        assert response.json()["extra"] == [{"message": "must be positive", "key": "likes[1]", "source": "body"}]


def test_encode_only() -> None:
    class Token:
        value = "a"

    class TokenPlugin(TypePlugin):
        supported_type = Token

        def encode(self, value: Token, config: None) -> str:
            return value.value

    @get("/")
    async def handler() -> Token:
        return Token()

    with create_test_client([handler], plugins=[TokenPlugin()], signature_types=[Token]) as client:
        assert client.get("/").json() == "a"


def test_hooks_of_application_and_handler_take_precedence() -> None:
    @post("/app")
    async def app_handler(data: JSONBody[Post]) -> Post:
        return data

    @post(
        "/handler",
        type_decoders=[(lambda type_: type_ is UserId, lambda type_, value: UserId(value + 1))],
        type_encoders={UserId: lambda value: f"handler: {value.value}"},
    )
    async def handler(data: JSONBody[Post]) -> Post:
        return data

    with create_test_client(
        [app_handler, handler], plugins=[UserIdPlugin()], type_encoders={UserId: lambda value: f"app: {value.value}"}
    ) as client:
        data = {"author": 5, "likes": []}
        assert client.post("/app", json=data).json() == {"author": "app: 5", "likes": []}
        assert client.post("/handler", json=data).json() == {"author": "handler: 6", "likes": []}


def test_hooks_outside_of_a_handler() -> None:
    app = Litestar(plugins=[UserIdPlugin()])
    value = decode_json(b'{"author": 5, "likes": [6]}', target_type=Post, type_decoders=app.type_decoders)
    assert value == Post(author=UserId(5), likes=[UserId(6)])
    assert encode_json(value, get_serializer(app.type_encoders)) == b'{"author":5,"likes":[6]}'
    with pytest.raises(SerializationException, match="must be positive - at `\\$.author`"):
        decode_json(b'{"author": -1, "likes": []}', target_type=Post, type_decoders=app.type_decoders)


class Money:
    def __init__(self, cents: int) -> None:
        self.cents = cents


class MoneyPlugin(TypePlugin["MoneyConfig"]):
    supported_type = Money

    def decode(self, type_: type[Money], value: Any, config: MoneyConfig | None) -> Money:
        return Money(int(value.removesuffix(f" {config.unit if config else 'ct'}")))

    def encode(self, value: Money, config: MoneyConfig | None) -> str:
        config = config or MoneyConfig()
        return f"{value.cents:0{config.places}} {config.unit}"


@dataclass(frozen=True)
class MoneyConfig(PluginConfig):
    plugin_class = MoneyPlugin

    unit: str = "ct"
    places: int = 0

    def merge(self, outer: MoneyConfig) -> MoneyConfig:
        return MoneyConfig(self.unit, self.places or outer.places)


@dataclass
class Price:
    amount: Money


def test_plugin_config_of_handler() -> None:
    @post("/configured", plugin_configs=[MoneyConfig("EUR")])
    async def configured(data: JSONBody[Money]) -> Money:
        return data

    @post("/default")
    async def default(data: JSONBody[Money]) -> Money:
        return data

    with create_test_client([configured, default], plugins=[MoneyPlugin()]) as client:
        assert client.post("/configured", json="5 EUR").json() == "5 EUR"
        assert client.post("/default", json="5 ct").json() == "5 ct"


def test_plugin_config_of_later_plugin() -> None:
    class SettingsPlugin(InitPlugin):
        def on_app_init(self, app_config: AppConfig) -> AppConfig:
            app_config.plugin_configs = [MoneyConfig("EUR")]
            return app_config

    @get("/")
    async def handler() -> Money:
        return Money(5)

    with create_test_client([handler], plugins=[MoneyPlugin(), SettingsPlugin()]) as client:
        assert client.get("/").json() == "5 EUR"


def test_plugin_config_outside_of_a_handler() -> None:
    app = Litestar(plugins=[MoneyPlugin()], plugin_configs=[MoneyConfig("EUR")])
    value = decode_json(b'{"amount": "5 EUR"}', target_type=Price, type_decoders=app.type_decoders)
    assert value.amount.cents == 5
    assert encode_json(value, get_serializer(app.type_encoders)) == b'{"amount":"5 EUR"}'


def test_plugin_config_of_subclass_of_plugin() -> None:
    class EuroPlugin(MoneyPlugin):
        pass

    @get("/", plugin_configs=[MoneyConfig("EUR")])
    async def handler() -> Money:
        return Money(5)

    with create_test_client([handler], plugins=[EuroPlugin()]) as client:
        assert client.get("/").json() == "5 EUR"


def test_plugin_config_of_closest_layer() -> None:
    @get("/")
    async def handler() -> Money:
        return Money(5)

    class MoneyController(Controller):
        path = "/controller"
        plugin_configs = [MoneyConfig("controller")]

        @get("/")
        async def handler(self) -> Money:
            return Money(5)

        @get("/handler", plugin_configs=[MoneyConfig("handler")])
        async def configured(self) -> Money:
            return Money(5)

    router = Router("/router", route_handlers=[handler, MoneyController], plugin_configs=[MoneyConfig("router")])
    with create_test_client([handler, router], plugins=[MoneyPlugin()], plugin_configs=[MoneyConfig("app")]) as client:
        assert client.get("/").json() == "5 app"
        assert client.get("/router").json() == "5 router"
        assert client.get("/router/controller").json() == "5 controller"
        assert client.get("/router/controller/handler").json() == "5 handler"


def test_plugin_config_merge() -> None:
    @get("/", plugin_configs=[MoneyConfig("EUR")])
    async def handler() -> Money:
        return Money(5)

    router = Router("/router", route_handlers=[handler], plugin_configs=[MoneyConfig(places=3)])
    with create_test_client([router], plugins=[MoneyPlugin()]) as client:
        assert client.get("/router").json() == "005 EUR"


def test_plugin_config_of_merged_handler() -> None:
    @get("/", plugin_configs=[MoneyConfig("EUR")])
    async def handler() -> Money:
        return Money(5)

    router = Router("/router", route_handlers=[], plugin_configs=[MoneyConfig(places=3)])
    assert handler.merge(router).plugin_configs == (MoneyConfig("EUR", 3),)


def test_hooks_take_precedence_over_plugin_config() -> None:
    @get("/", plugin_configs=[MoneyConfig("EUR")], type_encoders={Money: lambda value: f"handler: {value.cents}"})
    async def handler() -> Money:
        return Money(5)

    with create_test_client([handler], plugins=[MoneyPlugin()]) as client:
        assert client.get("/").json() == "handler: 5"


def test_plugin_config_of_websocket_listener() -> None:
    @websocket_listener("/", dto=DataclassDTO[Price], plugin_configs=[MoneyConfig("EUR")])
    async def handler(data: Price) -> Price:
        return data

    with (
        create_test_client([handler], plugins=[MoneyPlugin()]) as client,
        client.websocket_connect("/") as websocket,
    ):
        websocket.send_json({"amount": "5 EUR"})
        assert websocket.receive_json() == {"amount": "5 EUR"}


def test_plugin_config_of_websocket_stream() -> None:
    @websocket_stream("/", plugin_configs=[MoneyConfig("EUR")])
    async def handler() -> AsyncGenerator[Money, None]:
        yield Money(5)

    with (
        create_test_client([handler], plugins=[MoneyPlugin()]) as client,
        client.websocket_connect("/") as websocket,
    ):
        assert websocket.receive_json() == "5 EUR"


class AuditPlugin(InitPlugin, ConfigurablePlugin["AuditConfig"]):
    pass


@dataclass(frozen=True)
class AuditConfig(PluginConfig):
    plugin_class = AuditPlugin

    level: str


def test_plugin_config_of_configurable_plugin() -> None:
    @get("/", plugin_configs=[AuditConfig("handler")])
    async def handler() -> None:
        return None

    with create_test_client([handler], plugins=[AuditPlugin()]) as client:
        assert client.get("/").status_code == 200


def test_plugin_config_without_plugin_raises() -> None:
    @get("/", plugin_configs=[MoneyConfig()])
    async def handler() -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException, match="handler declares .* no plugin of the class MoneyPlugin"):
        Litestar([handler], plugins=[UserIdPlugin()])


def test_type_without_need_for_plugin_raises() -> None:
    class PostPlugin(TypePlugin):
        supported_type = Post

        def decode(self, type_: type[Post], value: Any, config: None) -> Post: ...  # type: ignore[empty-body]

    with pytest.raises(ImproperlyConfiguredException, match="PostPlugin supports .* decodes and encodes without it"):
        Litestar(plugins=[PostPlugin()])


def test_json_schema_for_mode() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schema(self, type_: Any, mode: SerializationMode, config: None) -> dict[str, Any]:
            return {"type": "integer", "description": mode}

    @post("/")
    async def handler(data: JSONBody[Post], reader: FromQuery[UserId]) -> UserId:
        return reader

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    request_schema = {"type": "integer", "description": "decode"}
    assert document["paths"]["/"]["post"]["parameters"][0]["schema"] == request_schema
    assert components(document)["Post"]["properties"] == {
        "author": request_schema,
        "likes": {"type": "array", "items": request_schema},
    }
    assert response_schema(document) == {"type": "integer", "description": "encode"}


def test_json_schema_with_reference_raises() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schema(self, type_: Any, mode: SerializationMode, config: None) -> dict[str, Any]:
            return {"type": "array", "items": {"$ref": "#/$defs/Digit"}}

    @post("/")
    async def handler(data: JSONBody[UserId]) -> None: ...

    app = Litestar([handler], plugins=[SchemaPlugin()])

    with pytest.raises(
        ImproperlyConfiguredException,
        match=r"SchemaPlugin returned a JSON schema with the reference '#/\$defs/Digit' for .*UserId",
    ):
        app.openapi_schema


def test_json_schemas() -> None:
    calls: list[Any] = []

    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            calls.append(types)
            definitions = {"Id": {"properties": {"digit": {"$ref": "#/$defs/Digit"}}}, "Digit": {"type": "integer"}}
            return [{"$ref": "#/$defs/Id"} for _ in types], definitions

    @post("/")
    async def handler(data: JSONBody[Post]) -> UserId:
        return data.author

    @get("/")
    async def other_handler() -> Post:
        raise NotImplementedError

    document = Litestar([handler, other_handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert calls == [[UserId], [UserId]]
    assert response_schema(document) == {"$ref": f"{PREFIX}Id"}
    assert sorted(components(document)) == ["Digit", "Id", "Post"]
    assert components(document)["Id"] == {"properties": {"digit": {"$ref": f"{PREFIX}Digit"}}}
    assert components(document)["Post"]["properties"]["author"] == {"$ref": f"{PREFIX}Id"}


def test_json_schemas_component_key() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": {"type": "integer"}}

    @post("/")
    async def handler(data: Annotated[UserId, Body(schema_component_key="NewId")]) -> UserId:
        return data

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {"Id": {"type": "integer"}, "NewId": {"type": "integer"}}
    assert body_schema(document) == {"$ref": f"{PREFIX}NewId"}


@pytest.mark.parametrize("definition_first", [True, False])
def test_json_schemas_component_key_with_definition_name(definition_first: bool) -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": {"type": "integer"}}

    @get("/plain")
    async def plain() -> UserId:
        raise NotImplementedError

    @get("/keyed")
    async def keyed() -> Annotated[UserId, Body(schema_component_key="Id")]:
        raise NotImplementedError

    handlers = [plain, keyed] if definition_first else [keyed, plain]
    document = Litestar(handlers, plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {"Id": {"type": "integer"}, "Id_2": {"type": "integer"}}
    assert response_schema(document, "/keyed", "get") == {"$ref": f"{PREFIX}Id"}
    assert response_schema(document, "/plain", "get") == {"$ref": f"{PREFIX}Id_2"}


def test_json_schemas_without_definition() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"type": "integer"} for _ in types], {}

    @post("/")
    async def handler(data: JSONBody[UserId]) -> UserId:
        return data

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {"UserId": {"type": "integer"}}
    assert body_schema(document) == {"$ref": f"{PREFIX}UserId"}


def test_json_schemas_definition_that_is_a_reference() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Alias"} for _ in types], {
                "Alias": {"$ref": "#/$defs/Id"},
                "Id": {"type": "integer"},
            }

    @post("/")
    async def handler(data: JSONBody[UserId]) -> None: ...

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {"Alias": {"allOf": [{"$ref": f"{PREFIX}Id"}]}, "Id": {"type": "integer"}}


def test_json_schemas_definition_name_with_invalid_characters() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Id[int]"} for _ in types], {"Id[int]": {"type": "integer"}}

    @post("/")
    async def handler(data: JSONBody[UserId]) -> None: ...

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {"Id_int_": {"type": "integer"}}
    assert body_schema(document) == {"$ref": f"{PREFIX}Id_int_"}


def test_json_schemas_definition_with_name_of_class() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Post"} for _ in types], {"Post": {"type": "integer"}}

    @post("/")
    async def handler(data: JSONBody[Post]) -> None: ...

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document)["Post"] == {"type": "integer"}
    assert body_schema(document) == {"$ref": f"{PREFIX}tests_unit_test_plugins_test_type_plugin_Post"}


def test_json_schemas_definition_with_schema_name_of_class() -> None:
    @dataclass
    class Account:
        __schema_name__ = "Id"

        number: int

    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": {"type": "integer"}}

    @post("/")
    async def handler(data: JSONBody[UserId]) -> Account:
        raise NotImplementedError

    document = Litestar([handler], plugins=[SchemaPlugin()], signature_types=[Account]).openapi_schema.to_schema()

    assert body_schema(document) == {"$ref": f"{PREFIX}Id_2"}
    assert response_schema(document) == {"$ref": f"{PREFIX}Id"}
    assert components(document)["Id_2"] == {"type": "integer"}


def test_json_schemas_parameter() -> None:
    calls: list[Any] = []

    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            calls.append(types)
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": {"type": "integer", "description": "An ID"}}

    @get("/")
    async def handler(reader: FromQuery[UserId], editor: FromQuery[UserId]) -> None: ...

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert calls == [[UserId]]
    assert [
        (parameter["schema"], parameter["description"]) for parameter in document["paths"]["/"]["get"]["parameters"]
    ] == [({"$ref": f"{PREFIX}Id"}, "An ID")] * 2


def test_json_schema_plugin_config() -> None:
    class SchemaPlugin(MoneyPlugin):
        def get_json_schema(self, type_: Any, mode: SerializationMode, config: MoneyConfig | None) -> dict[str, Any]:
            return {"type": "string", "description": config and config.unit}

    @post("/", plugin_configs=[MoneyConfig("EUR")], responses={400: ResponseSpec(Money, generate_examples=False)})
    async def handler(data: JSONBody[Money], limit: FromQuery[Money]) -> Money:
        return data

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    schema = {"type": "string", "description": "EUR"}
    assert document["paths"]["/"]["post"]["parameters"][0]["schema"] == schema
    assert body_schema(document) == schema
    assert response_schema(document) == schema
    assert response_schema(document, status="400") == schema


def test_json_schema_plugin_config_of_response_header() -> None:
    class Token(str):
        __slots__ = ()

    class TokenPlugin(TypePlugin["TokenConfig"]):
        supported_type = Token

        def get_json_schema(self, type_: Any, mode: SerializationMode, config: TokenConfig | None) -> dict[str, Any]:
            return {"type": "string", "description": config and config.kind}

    @dataclass(frozen=True)
    class TokenConfig(PluginConfig):
        plugin_class = TokenPlugin

        kind: str

    @get("/", plugin_configs=[TokenConfig("bearer")], response_headers=[ResponseHeader("token", value=Token("a"))])
    async def handler() -> None: ...

    # with generated examples, the response headers have a schema creator of their own
    document = Litestar(
        [handler], plugins=[TokenPlugin()], openapi_config=OpenAPIConfig("Test", "1", create_examples=True)
    ).openapi_schema.to_schema()

    assert document["paths"]["/"]["get"]["responses"]["200"]["headers"]["token"]["schema"] == {
        "type": "string",
        "description": "bearer",
    }


def test_json_schemas_plugin_config() -> None:
    class SchemaPlugin(MoneyPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: MoneyConfig | None) -> Any:
            definition = {"type": "string", "description": config.unit if config else "ct"}
            return [{"$ref": "#/$defs/Money"} for _ in types], {"Money": definition}

    @get("/default")
    async def default() -> Money:
        raise NotImplementedError

    @get("/configured", plugin_configs=[MoneyConfig("EUR")])
    async def configured() -> Money:
        raise NotImplementedError

    document = Litestar([default, configured], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {
        "Money": {"type": "string", "description": "ct"},
        "Money_2": {"type": "string", "description": "EUR"},
    }
    assert response_schema(document, "/default", "get") == {"$ref": f"{PREFIX}Money"}
    assert response_schema(document, "/configured", "get") == {"$ref": f"{PREFIX}Money_2"}


def test_components_of_plugin_configs_with_equal_schemas() -> None:
    class SchemaPlugin(MoneyPlugin):
        def get_json_schema(self, type_: Any, mode: SerializationMode, config: MoneyConfig | None) -> dict[str, Any]:
            return {"type": "string", "description": config.unit if config else "ct"}

    @get("/default")
    async def default() -> Price:
        raise NotImplementedError

    @get("/euro", plugin_configs=[MoneyConfig("EUR")])
    async def euro() -> Price:
        raise NotImplementedError

    @get("/euro-with-places", plugin_configs=[MoneyConfig("EUR", places=2)])
    async def euro_with_places() -> Price:
        raise NotImplementedError

    document = Litestar([default, euro, euro_with_places], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert [components(document)[name]["properties"]["amount"]["description"] for name in ("Price", "Price_2")] == [
        "ct",
        "EUR",
    ]
    assert response_schema(document, "/default", "get") == {"$ref": f"{PREFIX}Price"}
    assert response_schema(document, "/euro", "get") == {"$ref": f"{PREFIX}Price_2"}
    assert response_schema(document, "/euro-with-places", "get") == {"$ref": f"{PREFIX}Price_2"}


def test_json_schemas_plugin_configs_that_compare_equal() -> None:
    class SchemaPlugin(MoneyPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: Any) -> Any:
            return [{"$ref": "#/$defs/Money"} for _ in types], {"Money": {"type": "string", "description": config.unit}}

    class UnitConfig(PluginConfig):
        plugin_class = MoneyPlugin

        def __init__(self, unit: str) -> None:
            self.unit = unit

        def __eq__(self, other: object) -> bool:
            return isinstance(other, UnitConfig)

    @get("/euro", plugin_configs=[UnitConfig("EUR")])
    async def euro() -> Money:
        raise NotImplementedError

    @get("/dollar", plugin_configs=[UnitConfig("USD")])
    async def dollar() -> Money:
        raise NotImplementedError

    document = Litestar([euro, dollar], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert components(document) == {
        "Money": {"type": "string", "description": "EUR"},
        "Money_2": {"type": "string", "description": "USD"},
    }


def test_plugin_config_that_does_not_alter_schema() -> None:
    calls: list[Any] = []

    class SchemaPlugin(MoneyPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: MoneyConfig | None) -> Any:
            calls.append(config)
            return [{"$ref": "#/$defs/Money"} for _ in types], {"Money": {"type": "string"}}

    class FormatConfig(MoneyConfig):
        def alters_schema(self, mode: str) -> bool:
            return False

    @get("/default")
    async def default() -> Money:
        raise NotImplementedError

    @get("/padded", plugin_configs=[FormatConfig(places=2)])
    async def padded() -> Money:
        raise NotImplementedError

    @get("/euro", plugin_configs=[MoneyConfig("EUR")])
    async def euro() -> Money:
        raise NotImplementedError

    document = Litestar([default, padded, euro], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert calls == [None, MoneyConfig("EUR")]
    assert components(document) == {"Money": {"type": "string"}}


def test_plugin_config_that_alters_schema_of_one_mode() -> None:
    calls: list[Any] = []

    class SchemaPlugin(MoneyPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: MoneyConfig | None) -> Any:
            calls.append((mode, config))
            return [{"$ref": "#/$defs/Money"} for _ in types], {"Money": {"type": "string"}}

    class ResponseConfig(MoneyConfig):
        def alters_schema(self, mode: str) -> bool:
            return mode == "encode"

    @post("/", plugin_configs=[ResponseConfig("EUR")])
    async def handler(data: JSONBody[Money]) -> Money:
        return data

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert calls == [("decode", None), ("encode", ResponseConfig("EUR"))]
    assert components(document) == {"Money": {"type": "string"}}


def test_json_schema_of_generic_type_in_dataclass() -> None:
    class BoxPlugin(TypePlugin):
        supported_type = Box

        def get_json_schema(self, type_: Any, mode: SerializationMode, config: None) -> dict[str, Any]:
            return {"title": str(type_.__args__[0].__name__)}

    @get("/")
    async def handler() -> Shelf:
        raise NotImplementedError

    document = Litestar([handler], plugins=[BoxPlugin()]).openapi_schema.to_schema()

    assert components(document)["Shelf"]["properties"] == {"box": {"title": "int"}}


def test_schema_plugin_takes_precedence_over_type_plugin() -> None:
    class JSONSchemaPlugin(UserIdPlugin):
        def get_json_schema(self, type_: Any, mode: SerializationMode, config: None) -> dict[str, Any]:
            return {"type": "integer"}

    class SchemaPlugin(OpenAPISchemaPlugin):
        @staticmethod
        def is_plugin_supported_type(value: Any) -> bool:
            return value is UserId

        def to_openapi_schema(self, field_definition: Any, schema_creator: Any) -> Schema:
            return Schema(type=OpenAPIType.STRING)

    @post("/")
    async def handler(data: JSONBody[UserId]) -> None: ...

    document = Litestar([handler], plugins=[JSONSchemaPlugin(), SchemaPlugin()]).openapi_schema.to_schema()

    assert body_schema(document) == {"type": "string"}


def test_from_reference_before_json_schemas_raises() -> None:
    class JSONSchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: None) -> Any:
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": {"type": "integer"}}

    class SchemaPlugin(OpenAPISchemaPlugin):
        @staticmethod
        def is_plugin_supported_type(value: Any) -> bool:
            return value is Post

        def to_openapi_schema(self, field_definition: Any, schema_creator: Any) -> Schema:
            reference = schema_creator.for_field_definition(FieldDefinition.from_annotation(UserId))
            return schema_creator.schema_registry.from_reference(reference).schema  # type: ignore[no-any-return]

    @post("/")
    async def handler(data: JSONBody[Post]) -> None: ...

    app = Litestar([handler], plugins=[JSONSchemaPlugin(), SchemaPlugin()])

    with pytest.raises(
        ImproperlyConfiguredException,
        match=r"The schema of .*UserId'> cannot be read yet: JSONSchemaPlugin generates the schemas of its types",
    ):
        app.openapi_schema


def test_json_schemas_for_mode() -> None:
    class SchemaPlugin(UserIdPlugin):
        def get_json_schemas(self, types: Any, mode: SerializationMode, config: None) -> Any:
            definition = {"type": "integer" if mode == "decode" else "string"}
            return [{"$ref": "#/$defs/Id"} for _ in types], {"Id": definition}

    @post("/")
    async def handler(data: JSONBody[Post]) -> Post:
        return data

    document = Litestar([handler], plugins=[SchemaPlugin()]).openapi_schema.to_schema()

    assert sorted(components(document)) == ["Id-Input", "Id-Output", "Post-Input", "Post-Output"]
    assert body_schema(document) == {"$ref": f"{PREFIX}Post-Input"}
    assert response_schema(document) == {"$ref": f"{PREFIX}Post-Output"}
    assert components(document)["Post-Input"]["properties"]["author"] == {"$ref": f"{PREFIX}Id-Input"}
    assert components(document)["Post-Output"]["properties"]["author"] == {"$ref": f"{PREFIX}Id-Output"}


@pytest.mark.parametrize("mode", ["decode", "encode"])
def test_generated_example_is_encoded(mode: SerializationMode) -> None:
    plugin = MoneyPlugin()
    app = Litestar(plugins=[plugin])

    examples = encode_examples(
        [Example(value=Money(1))],
        FieldDefinition.from_annotation(Money),
        mode,
        [plugin],
        app.type_encoders,
        app.type_decoders,
    )

    assert [example.value for example in examples] == ["1 ct"]


@pytest.mark.parametrize("mode, expected", [("decode", "2 ct"), ("encode", "3 ct")])
def test_generated_example_is_encoded_for_mode(mode: SerializationMode, expected: str) -> None:
    class ModePlugin(MoneyPlugin):
        def encode_schema_value(self, value: Money, mode: SerializationMode, config: MoneyConfig | None) -> str:
            return "2 ct" if mode == "decode" else "3 ct"

    plugin = ModePlugin()
    app = Litestar(plugins=[plugin])

    examples = encode_examples(
        [Example(value=Money(1))],
        FieldDefinition.from_annotation(Money),
        mode,
        [plugin],
        app.type_encoders,
        app.type_decoders,
    )

    assert [example.value for example in examples] == [expected]


@dataclass
class Tip:
    amount: Money = Money(1)  # noqa: RUF009


def test_default_is_encoded_for_mode() -> None:
    class ModePlugin(MoneyPlugin):
        def encode_schema_value(self, value: Money, mode: SerializationMode, config: MoneyConfig | None) -> str:
            return "2 ct" if mode == "decode" else "3 ct"

    @post("/")
    async def handler(data: JSONBody[Tip], tip: FromQuery[Money] = Money(1)) -> Tip:
        return data

    document = Litestar([handler], plugins=[ModePlugin()]).openapi_schema.to_schema()

    (parameter,) = document["paths"]["/"]["post"]["parameters"]
    assert parameter["schema"]["default"] == "2 ct"
    assert components(document)["Tip-Input"]["properties"]["amount"]["default"] == "2 ct"
    assert components(document)["Tip-Output"]["properties"]["amount"]["default"] == "3 ct"


def test_default_is_encoded_with_plugin_config_of_handler() -> None:
    @get("/", plugin_configs=[MoneyConfig(unit="EUR")])
    async def handler(tip: FromQuery[Money] = Money(1)) -> None:
        return None

    document = Litestar([handler], plugins=[MoneyPlugin()]).openapi_schema.to_schema()

    (parameter,) = document["paths"]["/"]["get"]["parameters"]
    assert parameter["schema"]["default"] == "1 EUR"
