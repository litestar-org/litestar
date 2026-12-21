from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import httpx2
import pytest
from _pytest.monkeypatch import MonkeyPatch

from litestar import Litestar, MediaType, Router, asgi, get, websocket
from litestar.connection import WebSocket
from litestar.exceptions import ImproperlyConfiguredException, WebSocketDisconnect
from litestar.params import FromPath
from litestar.response.base import ASGIResponse
from litestar.status_codes import HTTP_200_OK, HTTP_404_NOT_FOUND, HTTP_405_METHOD_NOT_ALLOWED
from litestar.testing import TestClient, create_test_client

if TYPE_CHECKING:
    from litestar.handlers import ASGIRouteHandler
    from litestar.types import Receive, Scope, Send


def test_supports_mounting() -> None:
    @asgi("/base/sub/path", is_mount=True)
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    @asgi("/sub/path", is_mount=True)
    async def asgi_handler_mount_path(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    @asgi("/not/mount")
    async def asgi_handler_not_mounted_path(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    with create_test_client(
        route_handlers=[asgi_handler, asgi_handler_mount_path, asgi_handler_not_mounted_path]
    ) as client:
        response = client.get("/base/sub/path")
        assert response.status_code == HTTP_200_OK
        assert response.text == "/"

        response = client.get("/base/sub/path/abcd")
        assert response.status_code == HTTP_200_OK
        assert response.text == "/abcd/"

        response = client.get("/base/sub/path/abcd/complex/123/terminus")
        assert response.status_code == HTTP_200_OK
        assert response.text == "/abcd/complex/123/terminus/"

        response = client.get("/sub/path/deep/path")
        assert response.status_code == HTTP_200_OK
        assert response.text == "/deep/path/"

        response = client.get("/not/mount")
        assert response.status_code == HTTP_200_OK
        assert response.text == "/not/mount"


def _mount(path: str) -> "ASGIRouteHandler":
    @asgi(path, is_mount=True)
    async def handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=f"{path} {scope['path']}".encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    return handler


def test_mount_does_not_match_partial_path_segment() -> None:
    with create_test_client(route_handlers=[_mount("/admin")]) as client:
        assert client.get("/admin/users").text == "/admin /users/"
        assert client.get("/administrator").status_code == HTTP_404_NOT_FOUND
        assert client.get("/admin-panel").status_code == HTTP_404_NOT_FOUND


def test_mount_under_router_does_not_match_partial_path_segment() -> None:
    with create_test_client(route_handlers=[Router("/api", route_handlers=[_mount("/admin")])]) as client:
        assert client.get("/api/admin/users").text == "/admin /users/"
        assert client.get("/api/administrator").status_code == HTTP_404_NOT_FOUND


def test_mount_does_not_match_partial_path_segment_for_websocket() -> None:
    @asgi("/admin", is_mount=True)
    async def mount(scope: "Scope", receive: "Receive", send: "Send") -> None:
        socket: WebSocket = WebSocket(scope, receive=receive, send=send)
        await socket.accept()
        await socket.send_text(scope["path"])
        await socket.close()

    with create_test_client(route_handlers=[mount]) as client:
        with client.websocket_connect("/admin/socket") as ws:
            assert ws.receive_text() == "/socket/"

        with pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect)), client.websocket_connect("/administrator"):
            pass


def test_mount_prefix_sibling_is_reachable() -> None:
    with create_test_client(route_handlers=[_mount("/a"), _mount("/ab")]) as client:
        assert client.get("/ab").text == "/ab /"
        assert client.get("/ab/x").text == "/ab /x/"
        assert client.get("/a/x").text == "/a /x/"
        assert client.get("/abc").status_code == HTTP_404_NOT_FOUND


def test_nested_mounts() -> None:
    with create_test_client(route_handlers=[_mount("/a"), _mount("/a/b")]) as client:
        assert client.get("/a/b").text == "/a/b /"
        assert client.get("/a/b/c").text == "/a/b /c/"
        assert client.get("/a/bc").text == "/a /bc/"


@pytest.mark.parametrize(
    ("mount_path", "near_miss"),
    [("/foo.bar", "/fooxbar"), ("/g(h", "/gh"), ("/a|b", "/a")],
)
def test_mount_path_with_regex_metacharacters(mount_path: str, near_miss: str) -> None:
    with create_test_client(route_handlers=[_mount(mount_path)]) as client:
        assert client.get(mount_path).status_code == HTTP_200_OK
        assert client.get(near_miss).status_code == HTTP_404_NOT_FOUND


def test_root_mount_does_not_shadow_other_mounts() -> None:
    with create_test_client(route_handlers=[_mount("/"), _mount("/admin")]) as client:
        assert client.get("/admin").text == "/admin /"
        assert client.get("/admin/x").text == "/admin /x/"
        assert client.get("/other").text == "/ /other/"
        assert client.get("/other/x").text == "/ /other/x/"
        assert client.get("/").text == "/ /"


# https://github.com/litestar-org/litestar/issues/3535
def test_root_mount_does_not_shadow_parametrized_handler() -> None:
    @get("/dynamic/{value:int}")
    async def dynamic_handler(value: FromPath[int]) -> int:
        return value

    @get("/a/b/{value:int}/c")
    async def nested_handler(value: FromPath[int]) -> int:
        return value

    @get("/{tenant:str}/items")
    async def leading_parameter_handler(tenant: FromPath[str]) -> str:
        return tenant

    @get("/files/{file_path:path}")
    async def path_handler(file_path: FromPath[Path]) -> str:
        return file_path.as_posix()

    with create_test_client(
        route_handlers=[dynamic_handler, nested_handler, leading_parameter_handler, path_handler, _mount("/")]
    ) as client:
        assert client.get("/dynamic/1").json() == 1
        assert client.get("/a/b/2/c").json() == 2
        assert client.get("/acme/items").text == "acme"
        assert client.get("/files/a/b").text == "/a/b"


def test_root_mount_handles_requests_not_matching_a_handler() -> None:
    @get("/static")
    async def static_handler() -> str:
        return "static"

    @get("/dynamic/{value:int}")
    async def dynamic_handler(value: FromPath[int]) -> int:
        return value

    with create_test_client(route_handlers=[static_handler, dynamic_handler, _mount("/")]) as client:
        assert client.get("/").text == "/ /"
        assert client.get("/other/x").text == "/ /other/x/"
        assert client.get("/static/x").text == "/ /static/x/"
        assert client.get("/dynamic").text == "/ /dynamic/"
        assert client.get("/dynamic/1/x").text == "/ /dynamic/1/x/"
        assert client.post("/other").text == "/ /other/"


def test_handler_below_mount_handles_all_requests_matching_its_path() -> None:
    @get("/dynamic/{value:int}")
    async def dynamic_handler(value: FromPath[int]) -> int:
        return value

    @get("/admin/users/{value:int}")
    async def admin_handler(value: FromPath[int]) -> int:
        return value

    with create_test_client(route_handlers=[dynamic_handler, admin_handler, _mount("/"), _mount("/admin")]) as client:
        for path in ("/dynamic", "/admin/users"):
            assert client.get(f"{path}/1").json() == 1
            assert client.get(f"{path}/x").status_code == HTTP_404_NOT_FOUND
            assert client.post(f"{path}/1").status_code == HTTP_405_METHOD_NOT_ALLOWED

            with pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect)), client.websocket_connect(f"{path}/1"):
                pass


def test_mount_handles_requests_not_matching_a_handler_below_it() -> None:
    @get("/admin/users/{value:int}")
    async def regular_handler(value: FromPath[int]) -> int:
        return value

    with create_test_client(route_handlers=[_mount("/admin"), regular_handler]) as client:
        assert client.get("/admin").text == "/admin /"
        assert client.get("/admin/x").text == "/admin /x/"
        assert client.get("/admin/users").text == "/admin /users/"
        assert client.get("/admin/users/1/x").text == "/admin /users/1/x/"


def test_mount_is_not_shadowed_by_parametrized_asgi_handler_outside_of_it() -> None:
    @asgi("/{rest:path}")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=b"asgi handler", media_type=MediaType.TEXT)
        await response(scope, receive, send)

    with TestClient(Litestar(route_handlers=[asgi_handler, _mount("/static")], openapi_config=None)) as client:
        assert client.get("/static/a").text == "/static /a/"
        assert client.get("/static/a/b").text == "/static /a/b/"
        assert client.get("/other/a").text == "asgi handler"


def test_mount_is_not_shadowed_by_parametrized_websocket_handler_outside_of_it() -> None:
    @websocket("/{room:str}/socket")
    async def websocket_handler(socket: WebSocket, room: FromPath[str]) -> None:
        await socket.accept()
        await socket.send_text(room)
        await socket.close()

    with TestClient(Litestar(route_handlers=[websocket_handler, _mount("/static")], openapi_config=None)) as client:
        assert client.get("/static/socket").text == "/static /socket/"

        with client.websocket_connect("/other/socket") as ws:
            assert ws.receive_text() == "other"


def test_root_mount_does_not_shadow_parametrized_websocket_handler() -> None:
    @websocket("/socket/{value:int}")
    async def websocket_handler(socket: WebSocket, value: FromPath[int]) -> None:
        await socket.accept()
        await socket.send_json(value)
        await socket.close()

    @asgi("/", is_mount=True)
    async def mount(scope: "Scope", receive: "Receive", send: "Send") -> None:
        socket: WebSocket = WebSocket(scope, receive=receive, send=send)
        await socket.accept()
        await socket.send_text(scope["path"])
        await socket.close()

    with create_test_client(route_handlers=[websocket_handler, mount]) as client:
        with client.websocket_connect("/socket/1") as ws:
            assert ws.receive_json() == 1

        with client.websocket_connect("/socket") as ws:
            assert ws.receive_text() == "/socket/"

        with client.websocket_connect("/other/1") as ws:
            assert ws.receive_text() == "/other/1/"


def test_root_mount_does_not_shadow_parametrized_asgi_handler() -> None:
    @asgi("/raw/{value:int}")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=str(scope["path_params"]["value"]).encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    with create_test_client(route_handlers=[asgi_handler, _mount("/")]) as client:
        assert client.get("/raw/1").text == "1"
        assert client.post("/raw/1").text == "1"
        assert client.get("/raw").text == "/ /raw/"


def test_parametrized_asgi_handler() -> None:
    @asgi("/raw/{value:int}")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=str(scope["path_params"]["value"]).encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    with create_test_client(route_handlers=[asgi_handler]) as client:
        assert client.get("/raw/1").text == "1"
        assert client.get("/raw/x").status_code == HTTP_404_NOT_FOUND


def test_path_parameter_directly_below_root_mount_raises() -> None:
    @get("/{value:int}")
    async def regular_handler(value: FromPath[int]) -> int:
        return value

    with pytest.raises(ImproperlyConfiguredException):
        Litestar(route_handlers=[regular_handler, _mount("/")])


def test_parametrized_handler_sharing_a_prefix_with_a_mount() -> None:
    @get("/administrator/{user_id:int}")
    async def regular_handler(user_id: FromPath[int]) -> int:
        return user_id

    with create_test_client(route_handlers=[_mount("/admin"), regular_handler]) as client:
        assert client.get("/administrator/7").json() == 7
        assert client.get("/admin/7").text == "/admin /7/"


def test_supports_sub_routes_below_asgi_handlers() -> None:
    @asgi("/base/sub/path")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    @get("/base/sub/path/abc")
    def regular_handler() -> None:
        return

    assert Litestar(route_handlers=[asgi_handler, regular_handler])


def test_does_not_support_asgi_handlers_on_same_level_as_regular_handlers() -> None:
    @asgi("/base/sub/path")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    @get("/base/sub/path")
    def regular_handler() -> None:
        return

    with pytest.raises(ImproperlyConfiguredException):
        Litestar(route_handlers=[asgi_handler, regular_handler])


def test_does_not_support_asgi_handlers_on_same_level_as_websockets() -> None:
    @asgi("/base/sub/path")
    async def asgi_handler(scope: "Scope", receive: "Receive", send: "Send") -> None:
        response = ASGIResponse(body=scope["path"].encode(), media_type=MediaType.TEXT)
        await response(scope, receive, send)

    @websocket("/base/sub/path")
    async def regular_handler(socket: "WebSocket") -> None:
        return

    with pytest.raises(ImproperlyConfiguredException):
        Litestar(route_handlers=[asgi_handler, regular_handler])


@pytest.mark.parametrize(
    "server_command",
    [
        pytest.param(["uvicorn", "app:app", "--port", "9999"], id="uvicorn"),
        pytest.param(["hypercorn", "app:app", "--bind", "127.0.0.1:9999"], id="hypercorn"),
        pytest.param(["daphne", "app:app", "--port", "9999"], id="daphne"),
    ],
)
@pytest.mark.xdist_group("live_server_test")
@pytest.mark.server_integration
def test_path_mounting_live_server(
    tmp_path: Path, monkeypatch: MonkeyPatch, server_command: list[str], run_server: Callable[[str, list[str]], None]
) -> None:
    app = """
from litestar import asgi, Litestar
from litestar.types import Receive, Scope, Send
from litestar.response.base import ASGIResponse

@asgi("/sub/path", is_mount=True)
async def handler(scope: Scope, receive: Receive, send: Send) -> None:
    response = ASGIResponse(body=scope["path"].encode())
    await response(scope, receive, send)


app = Litestar(route_handlers=[handler])
"""
    run_server(app, server_command)

    res = httpx2.get("http://127.0.0.1:9999/sub/path/fragment")
    assert res.status_code == 200
    assert res.text == "/fragment/"
