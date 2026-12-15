from typing import Any

import pytest

from litestar import Request, Response, Router, asgi, get
from litestar.exceptions import NotFoundException, WebSocketDisconnect
from litestar.exceptions.responses import create_exception_response
from litestar.params import FromPath
from litestar.response.base import ASGIResponse
from litestar.status_codes import HTTP_404_NOT_FOUND
from litestar.testing import create_test_client


def test_parse_path_to_route_mounted_app_path_root() -> None:
    # test that paths are correctly dispatched to handlers when mounting an app
    # and other handlers to root path /

    @asgi("/foobar", is_mount=True)
    async def mounted_handler(scope: Any, receive: Any, send: Any) -> None:
        response = ASGIResponse(body="mounted")
        await response(scope, receive, send)

    @get("/{number:int}/foobar/")
    async def parametrized_handler() -> str:
        return "parametrized"

    @get("/static/foobar/")
    async def static_handler() -> str:
        return "static"

    with create_test_client(
        [
            mounted_handler,
            parametrized_handler,
            static_handler,
        ]
    ) as client:
        response = client.get("/foobar")
        assert response.text == "mounted"

        response = client.get("/foobar/123/")
        assert response.text == "mounted"

        response = client.get("/123/foobar/")
        assert response.text == "parametrized"

        response = client.get("/static/foobar/")
        assert response.text == "static"

        response = client.get("/unknown/foobar/")
        assert response.status_code == HTTP_404_NOT_FOUND


def test_parse_path_to_route_mounted_app_path_router() -> None:
    # test that paths are correctly dispatched to handlers when mounting an app
    # and other handlers inside subrouter

    @asgi("/foobar", is_mount=True)
    async def mounted_handler(scope: Any, receive: Any, send: Any) -> None:
        response = ASGIResponse(body="mounted")
        await response(scope, receive, send)

    @get("/{number:int}/foobar/")
    async def parametrized_handler() -> str:
        return "parametrized"

    @get("/static/foobar/")
    async def static_handler() -> str:
        return "static"

    sub_router = Router(
        path="/sub",
        route_handlers=[
            mounted_handler,
            parametrized_handler,
            static_handler,
        ],
    )
    base_router = Router(path="/base", route_handlers=[sub_router])

    with create_test_client([base_router]) as client:
        response = client.get("/foobar")
        assert response.status_code == HTTP_404_NOT_FOUND

        response = client.get("/base/sub/foobar")
        assert response.text == "mounted"

        response = client.get("/base/sub/foobar/123/")
        assert response.text == "mounted"

        response = client.get("/base/sub/123/foobar/")
        assert response.text == "parametrized"

        response = client.get("/base/sub/static/foobar/")
        assert response.text == "static"

        response = client.get("/base/sub/unknown/foobar/")
        assert response.status_code == HTTP_404_NOT_FOUND


def test_websocket_upgrade_to_http_only_route_is_bad_request() -> None:
    # a route that exists but doesn't support the websocket protocol is a client error
    # (400), distinct from a route that doesn't exist at all (404).
    @get("/")
    async def index() -> str:
        return "hello"

    with (
        create_test_client([index]) as client,
        pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect)) as exc_info,
        client.websocket_connect("/"),
    ):
        pass

    assert isinstance(exc_info.value.exceptions[0], WebSocketDisconnect)
    assert exc_info.value.exceptions[0].detail == "Bad Request"


def test_not_found_exception_is_not_chained() -> None:
    caught: list[Exception] = []

    def handler(request: Request, exc: Exception) -> Response:
        caught.append(exc)
        return create_exception_response(request, exc)

    @get("/int/{value:int}")
    async def int_handler(value: FromPath[int]) -> int:
        return value

    with create_test_client([int_handler], exception_handlers={NotFoundException: handler}) as client:
        response = client.get("/unknown/path")
        assert response.status_code == HTTP_404_NOT_FOUND
        assert response.content == b'{"status_code":404,"detail":"Not Found"}'
        unknown_path_exc = caught[-1]
        assert unknown_path_exc.__cause__ is None
        assert unknown_path_exc.__context__ is None

        response = client.get("/int/abc")
        assert response.status_code == HTTP_404_NOT_FOUND
        invalid_param_exc = caught[-1]
        assert isinstance(invalid_param_exc.__cause__, ValueError)
        assert not isinstance(invalid_param_exc.__cause__, NotFoundException)
