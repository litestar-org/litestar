from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from litestar import Controller, Litestar, Router, WebSocket, asgi, get, post, route, websocket
from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.params import FromPath
from litestar.static_files import create_static_files_router
from litestar.status_codes import HTTP_200_OK, HTTP_405_METHOD_NOT_ALLOWED
from litestar.testing import TestClient, create_test_client

if TYPE_CHECKING:
    from litestar.types import Method, Receive, Scope, Send


def test_register_validation_duplicate_handlers_for_same_route_and_method() -> None:
    @get(path="/first")
    def first_route_handler() -> None:
        pass

    @get(path="/first")
    def second_route_handler() -> None:
        pass

    with pytest.raises(ImproperlyConfiguredException):
        Litestar(route_handlers=[first_route_handler, second_route_handler])


@pytest.mark.parametrize(
    "first_path, second_path",
    [
        ("/{id:int}", "/{id:str}"),
        ("/{id:str}", "/{id:int}"),
        ("/{id:int}", "/{other:int}"),
        ("/{id:int}", "/{id:uuid}"),
        ("/items/{id:int}/detail", "/items/{slug:str}/detail"),
        ("/{id:int}", "/{file_path:path}"),
        ("/{a:int}/x/{b:str}", "/{c:str}/x/{d:uuid}"),
    ],
)
@pytest.mark.parametrize("http_method", ["GET", "POST", "HEAD", "OPTIONS"])
def test_register_validation_paths_differing_in_path_parameters_only(
    first_path: str, second_path: str, http_method: "Method"
) -> None:
    @route(path=first_path, http_method=[http_method])
    def first_route_handler() -> None:
        pass

    @route(path=second_path, http_method=[http_method])
    def second_route_handler() -> None:
        pass

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar(route_handlers=[first_route_handler, second_route_handler])

    message = str(exc_info.value)
    assert f"Handler already registered for path {first_path!r} and http method {http_method}" in message
    assert f"The path {second_path!r}" in message
    assert "first_route_handler" in message
    assert "second_route_handler" in message


def test_register_validation_paths_differing_in_path_parameters_only_on_different_layers() -> None:
    @get(path="/{id:int}")
    def first_route_handler() -> None:
        pass

    @get(path="/{name:str}")
    def second_route_handler() -> None:
        pass

    class MyController(Controller):
        path = "/"

        @get(path="/{slug:str}")
        def third_route_handler(self) -> None:
            pass

    with pytest.raises(ImproperlyConfiguredException, match="is the same route"):
        Litestar(route_handlers=[first_route_handler, Router(path="/", route_handlers=[second_route_handler])])

    with pytest.raises(ImproperlyConfiguredException, match="is the same route"):
        Litestar(route_handlers=[first_route_handler, MyController])


def test_register_validation_handler_with_paths_differing_in_path_parameters_only() -> None:
    @get(path=["/{first:int}", "/{second:int}"])
    def route_handler() -> None:
        pass

    with pytest.raises(ImproperlyConfiguredException, match="is the same route"):
        Litestar(route_handlers=[route_handler])


def test_paths_differing_in_path_parameters_only_with_different_methods() -> None:
    @get(path="/{id:int}")
    def get_handler(id: FromPath[int]) -> dict[str, int]:
        return {"id": id}

    @post(path="/{name:str}")
    def post_handler(name: FromPath[str]) -> dict[str, str]:
        return {"name": name}

    @websocket(path="/{socket_id:int}")
    async def websocket_handler(socket: "WebSocket[Any, Any, Any]", socket_id: FromPath[int]) -> None:
        await socket.accept()
        await socket.send_json({"socket_id": socket_id})
        await socket.close()

    with create_test_client([get_handler, post_handler, websocket_handler]) as client:
        assert client.get("/1").json() == {"id": 1}
        assert client.post("/1").json() == {"name": "1"}

        with client.websocket_connect("/1") as ws:
            assert ws.receive_json() == {"socket_id": 1}


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("other_type", ["int", "str"])
def test_register_validation_path_type_not_used_by_all_handlers_of_route(reverse: bool, other_type: str) -> None:
    @get(path="/files/{file_path:path}")
    def get_handler() -> None:
        pass

    @post(path=f"/files/{{name:{other_type}}}")
    def post_handler() -> None:
        pass

    @websocket(path=f"/files/{{name:{other_type}}}")
    async def websocket_handler(socket: "WebSocket[Any, Any, Any]") -> None:
        pass

    for other_handler in (post_handler, websocket_handler):
        route_handlers = [other_handler, get_handler] if reverse else [get_handler, other_handler]

        with pytest.raises(
            ImproperlyConfiguredException, match="only one of them uses a path parameter of type 'path'"
        ):
            Litestar(route_handlers=route_handlers)


def test_path_type_used_by_all_handlers_of_route() -> None:
    @get(path="/files/{file_path:path}")
    def get_handler(file_path: FromPath[Path]) -> str:
        return str(file_path)

    @post(path="/files/{name:path}")
    def post_handler(name: FromPath[Path]) -> str:
        return str(name)

    with create_test_client([get_handler, post_handler]) as client:
        assert client.get("/files/a/b").text == "/a/b"
        assert client.post("/files/a/b").text == "/a/b"


def test_generated_options_handler_does_not_replace_options_handler() -> None:
    @route(path="/{id:int}", http_method=["OPTIONS"])
    def options_handler() -> str:
        return "options"

    @get(path="/{name:str}")
    def get_handler() -> None:
        pass

    for route_handlers in ([options_handler, get_handler], [get_handler, options_handler]):
        with create_test_client(route_handlers) as client:
            assert client.options("/1").text == "options"


def test_register_validation_static_files_router_next_to_path_parameter(tmp_path: "Path") -> None:
    @get(path="/{slug:str}")
    def route_handler() -> None:
        pass

    with pytest.raises(ImproperlyConfiguredException, match="is the same route"):
        Litestar(route_handlers=[route_handler, create_static_files_router(path="/", directories=[tmp_path])])


def test_static_path_next_to_path_parameter() -> None:
    @get(path="/users/me")
    def static_handler() -> str:
        return "me"

    @get(path="/users/{user_id:int}")
    def parameter_handler(user_id: FromPath[int]) -> int:
        return user_id

    with create_test_client([static_handler, parameter_handler]) as client:
        assert client.get("/users/me").text == "me"
        assert client.get("/users/1").text == "1"


@pytest.mark.parametrize(
    "first_path, second_path", [("/", "/"), ("/{id:int}", "/{id:int}"), ("/{id:int}", "/{id:str}")]
)
def test_register_validation_duplicate_websocket_handlers(first_path: str, second_path: str) -> None:
    @websocket(path=first_path)
    async def first_route_handler(socket: "WebSocket[Any, Any, Any]") -> None:
        pass

    @websocket(path=second_path)
    async def second_route_handler(socket: "WebSocket[Any, Any, Any]") -> None:
        pass

    with pytest.raises(
        ImproperlyConfiguredException, match=f"WebSocket handler already registered for path {first_path!r}"
    ) as exc_info:
        Litestar(route_handlers=[first_route_handler, second_route_handler])

    assert ("is the same route" in str(exc_info.value)) is (first_path != second_path)


def test_register_validation_duplicate_asgi_handlers() -> None:
    @asgi(path="/first")
    async def first_route_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        pass

    @asgi(path="/first")
    async def second_route_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        pass

    with pytest.raises(
        ImproperlyConfiguredException, match="ASGI handler already registered for path '/first'"
    ) as exc_info:
        Litestar(route_handlers=[first_route_handler, second_route_handler])

    assert "is the same route" not in str(exc_info.value)


def test_register_validation_duplicate_handler_registered_on_app_instance() -> None:
    @get(path="/{id:int}")
    def first_route_handler() -> None:
        pass

    @get(path="/{name:str}")
    def second_route_handler() -> None:
        pass

    @post(path="/{name:str}")
    def third_route_handler() -> None:
        pass

    @route(path="/{name:str}", http_method=["POST", "GET"])
    def fourth_route_handler() -> None:
        pass

    app = Litestar(route_handlers=[first_route_handler])

    for route_handler in (second_route_handler, fourth_route_handler):
        with pytest.warns(LitestarWarning), pytest.raises(ImproperlyConfiguredException, match="is the same route"):
            app.register(route_handler)

    with TestClient(app) as client:
        assert client.post("/1").status_code == HTTP_405_METHOD_NOT_ALLOWED

    with pytest.warns(LitestarWarning):
        app.register(third_route_handler)


def test_register_validation_path_type_does_not_change_route() -> None:
    @get(path="/files/{id:int}")
    def get_handler(id: FromPath[int]) -> int:
        return id

    @post(path="/files/{file_path:path}")
    def post_handler(file_path: FromPath[str]) -> None:
        pass

    app = Litestar(route_handlers=[get_handler])

    with pytest.warns(LitestarWarning), pytest.raises(ImproperlyConfiguredException, match="type 'path'"):
        app.register(post_handler)

    with TestClient(app) as client:
        response = client.get("/files/1")
        assert response.status_code == HTTP_200_OK
        assert response.json() == 1


def test_construct_routing_trie_twice() -> None:
    @get(path="/{id:int}")
    def route_handler() -> None:
        pass

    app = Litestar(route_handlers=[route_handler])
    app.asgi_router.construct_routing_trie()


def test_supports_websocket_and_http_handlers() -> None:
    @get(path="/")
    def http_handler() -> dict:
        return {"hello": "world"}

    @websocket(path="/")
    async def websocket_handler(socket: "WebSocket[Any, Any, Any]") -> None:
        await socket.accept()
        await socket.send_json({"hello": "world"})
        await socket.close()

    with create_test_client([http_handler, websocket_handler]) as client:
        response = client.get("/")
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"hello": "world"}

        with client.websocket_connect("/") as ws:
            ws_response = ws.receive_json()
            assert ws_response == {"hello": "world"}


def test_controller_supports_websocket_and_http_handlers() -> None:
    class MyController(Controller):
        path = "/"

        @get()
        def http_handler(
            self,
        ) -> dict:
            return {"hello": "world"}

        @websocket()
        async def websocket_handler(self, socket: "WebSocket[Any, Any, Any]") -> None:
            await socket.accept()
            await socket.send_json({"hello": "world"})
            await socket.close()

    with create_test_client(MyController) as client:
        response = client.get("/")
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"hello": "world"}

        with client.websocket_connect("/") as ws:
            ws_response = ws.receive_json()
            assert ws_response == {"hello": "world"}
