# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import msgspec
import pytest

from litestar import Controller, Litestar, Router, get, post, websocket_listener, websocket_stream
from litestar.dto import DataclassDTO
from litestar.exceptions import ImproperlyConfiguredException, SerializationException
from litestar.params import (
    FromCookie,
    FromHeader,
    FromPath,
    FromQuery,
    JSONBody,
    MsgPackBody,
    MultipartBody,
    URLEncodedBody,
)
from litestar.plugins import ConfigurablePlugin, InitPlugin, PluginConfig, TypePlugin
from litestar.serialization import decode_json, encode_json, get_serializer
from litestar.testing import create_test_client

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
