from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Optional, Union, cast
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from pytest_lazy_fixtures import lf
from typing_extensions import TypeAliasType

from litestar import Controller, Litestar, Request, WebSocket
from litestar.connection import ASGIConnection
from litestar.datastructures import MultiDict, State
from litestar.di import NamedDependency, Provide
from litestar.di.exceptions import MissingProviderError
from litestar.dto import DataclassDTO, dto_field
from litestar.exceptions import ImproperlyConfiguredException, LitestarDeprecationWarning
from litestar.handlers import WebsocketListenerRouteHandler
from litestar.handlers.base import BaseRouteHandler
from litestar.handlers.websocket_handlers import WebsocketListener, websocket_listener
from litestar.params import FromPath, JSONBody, QueryParams
from litestar.routes import WebSocketRoute
from litestar.testing import create_test_client
from litestar.types.asgi_types import WebSocketMode

StrAlias = TypeAliasType("StrAlias", str)


@pytest.fixture
def listener_class(mock: MagicMock) -> type[WebsocketListener]:
    class Listener(WebsocketListener):
        def on_receive(self, data: str) -> str:
            mock(data)
            return data

    return Listener


@pytest.fixture
def sync_listener_callable(mock: MagicMock) -> WebsocketListenerRouteHandler:
    def listener(data: str) -> str:
        mock(data)
        return data

    return WebsocketListenerRouteHandler("/", fn=listener)


@pytest.fixture
def async_listener_callable(mock: MagicMock) -> WebsocketListenerRouteHandler:
    async def listener(data: str) -> str:
        mock(data)
        return data

    return WebsocketListenerRouteHandler("/", fn=listener)


@pytest.mark.parametrize(
    "listener",
    [
        lf("sync_listener_callable"),
        lf("async_listener_callable"),
        lf("listener_class"),
    ],
)
def test_basic_listener(
    mock: MagicMock, listener: Union[WebsocketListenerRouteHandler, type[WebsocketListener]]
) -> None:
    with create_test_client([listener]) as client, client.websocket_connect("/") as ws:
        ws.send_text("foo")
        assert ws.receive_text() == "foo"
        ws.send_text("bar")
        assert ws.receive_text() == "bar"

    assert mock.call_count == 2
    mock.assert_any_call("foo")
    mock.assert_any_call("bar")


@pytest.mark.parametrize("receive_mode", ["text", "binary"])
def test_listener_receive_bytes(receive_mode: WebSocketMode, mock: MagicMock) -> None:
    @websocket_listener("/", receive_mode=receive_mode)
    def handler(data: bytes) -> None:
        mock(data)

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send("foo", mode=receive_mode)

    mock.assert_called_once_with(b"foo")


@pytest.mark.parametrize("receive_mode", ["text", "binary"])
def test_listener_receive_string(receive_mode: WebSocketMode, mock: MagicMock) -> None:
    @websocket_listener("/", receive_mode=receive_mode)
    def handler(data: str) -> None:
        mock(data)

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send("foo", mode=receive_mode)

    mock.assert_called_once_with("foo")


@pytest.mark.parametrize("receive_mode", ["text", "binary"])
def test_listener_receive_string_through_type_alias(receive_mode: WebSocketMode, mock: MagicMock) -> None:
    @websocket_listener("/", receive_mode=receive_mode)
    def handler(data: StrAlias) -> None:
        mock(data)

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send("foo", mode=receive_mode)

    mock.assert_called_once_with("foo")


@pytest.mark.parametrize("receive_mode", ["text", "binary"])
def test_listener_receive_json(receive_mode: WebSocketMode, mock: MagicMock) -> None:
    @websocket_listener("/", receive_mode=receive_mode)
    def handler(data: list[str]) -> None:
        mock(data)

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_json(["foo", "bar"], mode=receive_mode)

    mock.assert_called_once_with(["foo", "bar"])


@dataclass
class User:
    name: str
    hidden: str = field(default="super secret", metadata=dto_field("private"))


@pytest.mark.parametrize("receive_mode", ["text", "binary"])
def test_listener_receive_with_dto(receive_mode: WebSocketMode) -> None:
    user_dto = DataclassDTO[User]
    value: Any = None

    @websocket_listener("/", receive_mode=receive_mode, dto=user_dto, return_dto=None)
    def handler(data: User) -> None:
        nonlocal value
        value = data

    with create_test_client([handler], openapi_config=None) as client, client.websocket_connect("/") as ws:
        ws.send_json({"name": "litestar user", "hidden": "whoops"}, mode=receive_mode)

    assert isinstance(value, User)
    assert value.name == "litestar user"
    assert value.hidden == "super secret"


@pytest.mark.parametrize("send_mode", ["text", "binary"])
def test_listener_return_bytes(send_mode: WebSocketMode) -> None:
    @websocket_listener("/", send_mode=send_mode)
    def handler(data: str) -> bytes:
        return data.encode("utf-8")

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("foo")
        if send_mode == "text":
            assert ws.receive_text() == "foo"
        else:
            assert ws.receive_bytes() == b"foo"


@pytest.mark.parametrize("send_mode", ["text", "binary"])
def test_listener_send_json(send_mode: WebSocketMode) -> None:
    @websocket_listener("/", send_mode=send_mode)
    def handler(data: str) -> dict[str, str]:
        return {"data": data}

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("foo")
        assert ws.receive_json(mode=send_mode) == {"data": "foo"}


@pytest.mark.parametrize("send_mode", ["text", "binary"])
def test_listener_send_with_dto(send_mode: WebSocketMode, mock: MagicMock) -> None:
    @dataclass
    class User:
        name: str
        hidden: str = field(default="super secret", metadata=dto_field("private"))

    user_dto = DataclassDTO[User]

    @websocket_listener("/", send_mode=send_mode, dto=user_dto, signature_namespace={"User": User})
    def handler(data: User) -> User:
        return data

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_json({"name": "litestar user"})
        assert ws.receive_json(mode=send_mode) == {"name": "litestar user"}


def test_listener_return_none() -> None:
    @websocket_listener("/")
    def handler(data: str) -> None:
        return data  # type: ignore[return-value]

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("foo")


def test_listener_return_optional_none() -> None:
    @websocket_listener("/s")
    def str_handler(data: str) -> Optional[str]:
        return "world" if data == "hello" else None

    @websocket_listener("/d")
    def dict_handler(data: str) -> Optional[dict[str, str]]:
        return {"message": "world"} if data == "hello" else None

    with create_test_client([str_handler, dict_handler]) as client:
        with client.websocket_connect("/s") as ws:
            ws.send_text("hello")
            assert ws.receive_text() == "world"
            ws.send_text("goodbye")

        with client.websocket_connect("/d") as ws:
            ws.send_text("hello")
            assert ws.receive_json() == {"message": "world"}
            ws.send_text("goodbye")


def test_listener_pass_socket(mock: MagicMock) -> None:
    @websocket_listener("/")
    def handler(data: str, socket: WebSocket) -> dict[str, str]:
        mock(socket=socket)
        return {"data": data}

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("foo")
        assert ws.receive_json() == {"data": "foo"}

    assert isinstance(mock.call_args.kwargs["socket"], WebSocket)


def test_listener_pass_additional_dependencies(mock: MagicMock) -> None:
    async def foo_dependency(state: State) -> int:
        if not hasattr(state, "foo"):
            state.foo = 0
        state.foo += 1
        return cast("int", state.foo)

    @websocket_listener("/", dependencies={"foo": Provide(foo_dependency)})
    def handler(data: str, foo: NamedDependency[int]) -> dict[str, Union[str, int]]:
        return {"data": data, "foo": foo}

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("something")
        ws.send_text("something")
        assert ws.receive_json() == {"data": "something", "foo": 1}
        assert ws.receive_json() == {"data": "something", "foo": 1}


def test_listener_callback_no_data_arg_raises() -> None:
    with pytest.raises(ImproperlyConfiguredException):

        @websocket_listener("/")
        def handler() -> None: ...

        handler.on_registration(WebSocketRoute(path="/", route_handler=handler), app=Litestar())


def test_listener_callback_request_arg_raises() -> None:
    @websocket_listener("/")
    def handler(data: str, request: Request) -> None: ...

    with pytest.raises(MissingProviderError, match="has no provider for dependency Request"):
        Litestar([handler])


def test_listener_accept_connection_callback() -> None:
    async def accept_connection(socket: WebSocket) -> None:
        await socket.accept(headers={"Cookie": "custom-cookie"})

    @websocket_listener("/", connection_accept_handler=accept_connection)
    def handler(data: bytes) -> None:
        return None

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        assert ws.extra_headers == [(b"cookie", b"custom-cookie")]


def test_connection_callbacks() -> None:
    on_accept_mock = MagicMock()
    on_disconnect_mock = MagicMock()

    def on_accept(socket: WebSocket) -> None:
        on_accept_mock()

    def on_disconnect(socket: WebSocket) -> None:
        on_disconnect_mock()

    @websocket_listener("/", on_accept=on_accept, on_disconnect=on_disconnect)
    def handler(data: bytes) -> None:
        pass

    with create_test_client([handler]) as client, client.websocket_connect("/"):
        pass

    on_accept_mock.assert_called_once()
    on_disconnect_mock.assert_called_once()


def test_connection_lifespan() -> None:
    on_accept = MagicMock()
    on_disconnect = MagicMock()

    @asynccontextmanager
    async def lifespan(socket: WebSocket) -> AsyncGenerator[None, None]:
        on_accept(socket)
        try:
            yield
        finally:
            on_disconnect(socket)

    @websocket_listener("/", connection_lifespan=lifespan)
    def handler(data: bytes) -> None:
        pass

    with create_test_client([handler]) as client, client.websocket_connect("/", timeout=1):
        pass

    on_accept.assert_called_once()
    on_disconnect.assert_called_once()


def test_listener_in_controller() -> None:
    # test for https://github.com/litestar-org/litestar/issues/1615

    class ClientController(Controller):
        path: str = "/"

        @websocket_listener("/ws")
        async def websocket_handler(self, data: str, socket: WebSocket) -> str:
            return data

    with create_test_client(ClientController) as client, client.websocket_connect("/ws") as ws:
        ws.send_text("foo")
        data = ws.receive_text(timeout=1)
        assert data == "foo"


def test_lifespan_dependencies() -> None:
    mock = MagicMock()

    @asynccontextmanager
    async def lifespan(name: FromPath[str], state: State, query: QueryParams) -> AsyncGenerator[None, None]:
        mock(name=name, state=state, query=query)
        yield

    @websocket_listener("/{name:str}", connection_lifespan=lifespan)
    async def handler(data: str) -> None:
        pass

    with pytest.warns(LitestarDeprecationWarning, match="'QueryParams', which is deprecated"):
        client = create_test_client([handler])
    with client, client.websocket_connect("/foo") as ws:
        ws.send_text("")

    assert mock.call_args_list[0].kwargs["name"] == "foo"
    assert isinstance(mock.call_args_list[0].kwargs["state"], State)
    assert isinstance(mock.call_args_list[0].kwargs["query"], MultiDict)


def test_hook_dependencies() -> None:
    on_accept_mock = MagicMock()
    on_disconnect_mock = MagicMock()

    def some_dependency() -> str:
        return "hello"

    def on_accept(name: FromPath[str], state: State, query: QueryParams, some: NamedDependency[str]) -> None:
        on_accept_mock(name=name, state=state, query=query, some=some)

    def on_disconnect(name: FromPath[str], state: State, query: QueryParams, some: NamedDependency[str]) -> None:
        on_disconnect_mock(name=name, state=state, query=query, some=some)

    @websocket_listener("/{name: str}", on_accept=on_accept, on_disconnect=on_disconnect)
    def handler(data: bytes) -> None:
        pass

    with pytest.warns(LitestarDeprecationWarning, match="'QueryParams', which is deprecated"):
        client = create_test_client([handler], dependencies={"some": some_dependency})
    with client, client.websocket_connect("/foo") as ws:
        ws.send_text("")

    on_accept_kwargs = on_accept_mock.call_args_list[0].kwargs
    assert on_accept_kwargs["name"] == "foo"
    assert on_accept_kwargs["some"] == "hello"
    assert isinstance(on_accept_kwargs["state"], State)
    assert isinstance(on_accept_kwargs["query"], MultiDict)

    on_disconnect_kwargs = on_disconnect_mock.call_args_list[0].kwargs
    assert on_disconnect_kwargs["name"] == "foo"
    assert on_disconnect_kwargs["some"] == "hello"
    assert isinstance(on_disconnect_kwargs["state"], State)
    assert isinstance(on_disconnect_kwargs["query"], MultiDict)


def test_websocket_listener_class_hook_dependencies() -> None:
    on_accept_mock = MagicMock()
    on_disconnect_mock = MagicMock()

    def some_dependency() -> str:
        return "hello"

    class Listener(WebsocketListener):
        path = "/{name: str}"

        def on_accept(self, name: FromPath[str], state: State, query: QueryParams, some: NamedDependency[str]) -> None:
            on_accept_mock(name=name, state=state, query=query, some=some)

        def on_disconnect(
            self, name: FromPath[str], state: State, query: QueryParams, some: NamedDependency[str]
        ) -> None:
            on_disconnect_mock(name=name, state=state, query=query, some=some)

        def on_receive(self, data: bytes) -> None:
            pass

    with pytest.warns(LitestarDeprecationWarning, match="'QueryParams', which is deprecated"):
        client = create_test_client([Listener], dependencies={"some": some_dependency})
    with client, client.websocket_connect("/foo") as ws:
        ws.send_text("")

    on_accept_kwargs = on_accept_mock.call_args_list[0].kwargs
    assert on_accept_kwargs["name"] == "foo"
    assert on_accept_kwargs["some"] == "hello"
    assert isinstance(on_accept_kwargs["state"], State)
    assert isinstance(on_accept_kwargs["query"], MultiDict)

    on_disconnect_kwargs = on_disconnect_mock.call_args_list[0].kwargs
    assert on_disconnect_kwargs["name"] == "foo"
    assert on_disconnect_kwargs["some"] == "hello"
    assert isinstance(on_disconnect_kwargs["state"], State)
    assert isinstance(on_disconnect_kwargs["query"], MultiDict)


@pytest.mark.parametrize("argument", ["on_accept", "on_disconnect"])
def test_hook_partial(argument: str) -> None:
    mock = MagicMock()

    async def hook(prefix: str, name: FromPath[str]) -> None:
        mock(prefix, name)

    hooks: dict[str, Any] = {argument: partial(hook, "bound")}

    @websocket_listener("/{name:str}", **hooks)
    def handler(data: bytes) -> None:
        pass

    with create_test_client([handler]) as client, client.websocket_connect("/foo"):
        pass

    mock.assert_called_once_with("bound", "foo")


def test_connection_lifespan_partial() -> None:
    mock = MagicMock()

    @asynccontextmanager
    async def lifespan(prefix: str, socket: WebSocket, name: FromPath[str]) -> AsyncGenerator[None, None]:
        mock(prefix, name)
        await socket.accept()
        yield

    @websocket_listener("/{name:str}", connection_lifespan=partial(lifespan, "bound"))
    def handler(data: bytes) -> None:
        pass

    with create_test_client([handler]) as client, client.websocket_connect("/foo", timeout=1):
        pass

    mock.assert_called_once_with("bound", "foo")


def test_hook_dependencies_resolved_before_accept() -> None:
    events: list[str] = []

    async def provide_value() -> str:
        events.append("dependency")
        return "value"

    async def accept(socket: WebSocket) -> None:
        events.append("accept")
        await socket.accept()

    async def on_disconnect(value: NamedDependency[str]) -> None:
        events.append("on_disconnect")

    @websocket_listener(
        "/", connection_accept_handler=accept, on_disconnect=on_disconnect, dependencies={"value": provide_value}
    )
    def handler(data: bytes) -> None:
        pass

    with create_test_client([handler]) as client, client.websocket_connect("/"):
        pass

    assert events == ["dependency", "accept", "on_disconnect"]


def test_overridden_default_connection_lifespan_dependencies() -> None:
    mock = MagicMock()

    class Handler(WebsocketListenerRouteHandler):
        @asynccontextmanager
        async def default_connection_lifespan(  # type: ignore[override]
            self,
            socket: WebSocket,
            name: FromPath[str],
            on_accept_dependencies: NamedDependency[Optional[dict[str, Any]]] = None,
            on_disconnect_dependencies: NamedDependency[Optional[dict[str, Any]]] = None,
        ) -> AsyncGenerator[None, None]:
            mock(lifespan=name)
            async with super().default_connection_lifespan(socket, on_accept_dependencies, on_disconnect_dependencies):
                yield

    async def on_accept(name: FromPath[str]) -> None:
        mock(on_accept=name)

    def handler(data: bytes) -> None:
        pass

    with (
        create_test_client([Handler("/{name:str}", fn=handler, on_accept=on_accept)]) as client,
        client.websocket_connect("/foo"),
    ):
        pass

    assert mock.call_args_list == [call(lifespan="foo"), call(on_accept="foo")]


@pytest.mark.parametrize(
    "argument, kind",
    [
        pytest.param("on_accept", "on_accept hook", id="on_accept"),
        pytest.param("on_disconnect", "on_disconnect hook", id="on_disconnect"),
        pytest.param("connection_lifespan", "connection lifespan", id="connection_lifespan"),
    ],
)
def test_listener_callable_declaring_body_raises(argument: str, kind: str) -> None:
    async def callback(payload: JSONBody[dict[str, str]]) -> None: ...

    callables: dict[str, Any] = {argument: callback}

    @websocket_listener("/", **callables)
    def handler(data: bytes) -> None:
        pass

    with pytest.raises(
        ImproperlyConfiguredException,
        match=f"Parameter 'payload' of {kind} 'callback' declares the request body, which a websocket handler does",
    ):
        Litestar([handler])


@pytest.mark.parametrize("hook_name", ["on_accept", "on_disconnect", "connection_accept_handler"])
def test_listeners_lifespan_hooks_and_manager_raises(hook_name: str) -> None:
    @asynccontextmanager
    async def lifespan() -> AsyncGenerator[None, None]:
        yield

    hook_callback = AsyncMock()

    with pytest.raises(ImproperlyConfiguredException):

        @websocket_listener("/", **{hook_name: hook_callback}, connection_lifespan=lifespan)  # pyright: ignore[reportArgumentType, reportCallIssue]
        def handler(data: bytes) -> None:
            pass


def test_websocket_listener_applies_guards() -> None:
    guard_called = False

    async def custom_guard(connection: ASGIConnection, _: BaseRouteHandler) -> None:
        nonlocal guard_called
        guard_called = True

    @websocket_listener("/", guards=[custom_guard])
    async def handler(data: str) -> str:
        return data

    with create_test_client([handler]) as client, client.websocket_connect("/") as ws:
        ws.send_text("test")

        assert ws.receive_text() == "test"
        assert guard_called is True
