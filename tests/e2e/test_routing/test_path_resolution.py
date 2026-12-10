from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

import httpx2
import pytest
from _pytest.monkeypatch import MonkeyPatch

from litestar import Controller, MediaType, Router, delete, get, post
from litestar.params import FromPath, FromQuery
from litestar.status_codes import (
    HTTP_200_OK,
    HTTP_204_NO_CONTENT,
    HTTP_404_NOT_FOUND,
    HTTP_405_METHOD_NOT_ALLOWED,
)
from litestar.testing import create_test_client


@delete(sync_to_thread=False)
def root_delete_handler() -> None:
    return None


@pytest.mark.parametrize(
    "request_path, router_path, status_code",
    [
        (
            "/path/1/2/sub/c892496f-b1fd-4b91-bdb8-b46f92df1716",
            "/path/{first:int}/{second:str}/sub/{third:uuid}",
            int(HTTP_200_OK),
        ),
        (
            "/path/1/2/sub/2535a9cb-6554-4d85-bb3b-ad38362f63c7/",
            "/path/{first:int}/{second:str}/sub/{third:uuid}/",
            int(HTTP_200_OK),
        ),
        ("/", "/", int(HTTP_200_OK)),
        ("", "", int(HTTP_200_OK)),
        (
            "/a/b/c/d/path/1/2/sub/d4aca431-2e02-4818-824b-a2ddc6a64e9c/",
            "/path/{first:int}/{second:str}/sub/{third:uuid}/",
            int(HTTP_404_NOT_FOUND),
        ),
    ],
)
def test_path_parsing_and_matching(request_path: str, router_path: str, status_code: int) -> None:
    @get(path=router_path)
    def test_method() -> None:
        return None

    with create_test_client(test_method) as client:
        response = client.get(request_path)
        assert response.status_code == status_code


def test_path_parsing_with_ambiguous_paths() -> None:
    @get(path="/{path_param:int}", media_type=MediaType.TEXT)
    def path_param(path_param: FromPath[int]) -> str:
        return str(path_param)

    @get(path="/query_param", media_type=MediaType.TEXT)
    def query_param(value: FromQuery[int]) -> str:
        return str(value)

    @get(path="/mixed/{path_param:int}", media_type=MediaType.TEXT)
    def mixed_params(path_param: FromPath[int], value: FromQuery[int]) -> str:
        return str(path_param + value)

    with create_test_client([path_param, query_param, mixed_params]) as client:
        response = client.get("/1")
        assert response.status_code == HTTP_200_OK
        response = client.get("/query_param?value=1")
        assert response.status_code == HTTP_200_OK
        response = client.get("/mixed/1/?value=1")
        assert response.status_code == HTTP_200_OK


@pytest.mark.parametrize(
    "test_path, decorator_path, delete_handler",
    [
        ("", "/something", None),
        ("/", "/something", None),
        ("", "/", None),
        ("/", "/", None),
        ("", "", None),
        ("/", "", None),
        ("", "/something", root_delete_handler),
        ("/", "/something", root_delete_handler),
        ("", "/", root_delete_handler),
        ("/", "/", root_delete_handler),
        ("", "", root_delete_handler),
        ("/", "", root_delete_handler),
    ],
)
def test_root_route_handler(test_path: str, decorator_path: str, delete_handler: Optional[Callable]) -> None:
    class MyController(Controller):
        path = test_path

        @get(path=decorator_path)
        def test_method(self) -> str:
            return "hello"

    with create_test_client([MyController, delete_handler] if delete_handler else MyController) as client:
        response = client.get(decorator_path or test_path)
        assert response.status_code == HTTP_200_OK
        if delete_handler:
            delete_response = client.delete("/")
            assert delete_response.status_code == HTTP_204_NO_CONTENT


def test_handler_multi_paths() -> None:
    @get(path=["/", "/something", "/{some_id:int}", "/something/{some_id:int}"], media_type=MediaType.TEXT)
    def handler_fn(some_id: FromPath[int] = 1) -> str:
        assert some_id
        return str(some_id)

    with create_test_client(handler_fn) as client:
        first_response = client.get("/")
        assert first_response.status_code == HTTP_200_OK
        assert first_response.text == "1"
        second_response = client.get("/2")
        assert second_response.status_code == HTTP_200_OK
        assert second_response.text == "2"
        third_response = client.get("/something")
        assert third_response.status_code == HTTP_200_OK
        assert third_response.text == "1"
        fourth_response = client.get("/something/2")
        assert fourth_response.status_code == HTTP_200_OK
        assert fourth_response.text == "2"


@pytest.mark.parametrize(
    "handler_path, request_path, expected_status_code",
    [
        ("/sub-path", "/", HTTP_404_NOT_FOUND),
        ("/sub/path", "/sub-path", HTTP_404_NOT_FOUND),
        ("/sub/path", "/sub", HTTP_404_NOT_FOUND),
        ("/sub/path/{path_param:int}", "/sub/path", HTTP_404_NOT_FOUND),
        ("/sub/path/{path_param:int}", "/sub/path/abcd", HTTP_404_NOT_FOUND),
        ("/sub/path/{path_param:uuid}", "/sub/path/100", HTTP_404_NOT_FOUND),
        ("/sub/path/{path_param:float}", "/sub/path/abcd", HTTP_404_NOT_FOUND),
    ],
)
def test_path_validation(handler_path: str, request_path: str, expected_status_code: int) -> None:
    @get(handler_path)
    def handler_fn(path_param: FromPath[Any] = None) -> None: ...

    with create_test_client(handler_fn) as client:
        response = client.get(request_path)
        assert response.status_code == expected_status_code


async def test_http_route_raises_for_unsupported_method(anyio_backend: str) -> None:
    @get()
    def my_get_handler() -> None:
        pass

    @post()
    def my_post_handler() -> None:
        pass

    with create_test_client(route_handlers=[my_get_handler, my_post_handler]) as client:
        response = client.delete("/")
        assert response.status_code == HTTP_405_METHOD_NOT_ALLOWED
        assert response.headers.get("allow", "") == "GET, POST, OPTIONS"


def test_path_order() -> None:
    @get(path=["/something/{some_id:int}", "/"], media_type=MediaType.TEXT)
    def handler_fn(some_id: FromPath[int] = 1) -> str:
        return str(some_id)

    with create_test_client(handler_fn) as client:
        first_response = client.get("/something/5")
        assert first_response.status_code == HTTP_200_OK
        assert first_response.text == "5"
        second_response = client.get("/")
        assert second_response.status_code == HTTP_200_OK
        assert second_response.text == "1"


@pytest.mark.parametrize(
    "handler_path, request_path, expected_status_code, expected_param",
    [
        ("/name:str/{name:str}", "/name:str/test", HTTP_200_OK, "test"),
        ("/user/*/{name:str}", "/user/foo/bar", HTTP_404_NOT_FOUND, None),
        ("/user/*/{name:str}", "/user/*/bar", HTTP_200_OK, "bar"),
    ],
)
def test_special_chars(
    handler_path: str, request_path: str, expected_status_code: int, expected_param: Optional[str]
) -> None:
    @get(path=handler_path, media_type=MediaType.TEXT)
    def handler_fn(name: FromPath[str]) -> str:
        return name

    with create_test_client(handler_fn) as client:
        response = client.get(request_path)
        assert response.status_code == expected_status_code

        if response.status_code == HTTP_200_OK:
            assert response.text == expected_param


def test_no_404_where_list_route_has_handlers_and_child_route_has_path_param() -> None:
    # https://github.com/litestar-org/litestar/issues/816

    # the error condition requires the path to not be a plain route, hence the prefixed path parameters
    @get("/{a:str}/b")
    def get_list() -> list[str]:
        return ["ok"]

    @get("/{a:str}/b/{c:int}")
    def get_member() -> str:
        return "ok"

    with create_test_client(route_handlers=[get_list, get_member]) as client:
        resp = client.get("/scope/b")
        assert resp.status_code == 200
        assert resp.json() == ["ok"]


def test_support_of_different_branches() -> None:
    @get("/{foo:int}/foo")
    def foo_handler(foo: FromPath[int]) -> int:
        return foo

    @get("/{bar:str}/bar")
    def bar_handler(bar: FromPath[str]) -> str:
        return bar

    with create_test_client([foo_handler, bar_handler]) as client:
        response = client.get("1/foo")
        assert response.status_code == HTTP_200_OK

        response = client.get("a/bar")
        assert response.status_code == HTTP_200_OK


def test_support_for_path_type_parameters() -> None:
    @get(path="/{string_param:str}")
    def lower_handler(string_param: FromPath[str]) -> str:
        return string_param

    @get(path="/{string_param:str}/{path_param:path}")
    def upper_handler(string_param: FromPath[str], path_param: FromPath[Path]) -> str:
        return string_param + str(path_param)

    with create_test_client([lower_handler, upper_handler]) as client:
        response = client.get("/abc")
        assert response.status_code == HTTP_200_OK

        response = client.get("/abc/a/b/c")
        assert response.status_code == HTTP_200_OK


@pytest.mark.parametrize("reverse_registration", [False, True])
def test_specific_route_matches_before_path_type_catchall(reverse_registration: bool) -> None:
    # https://github.com/litestar-org/litestar/issues/4991
    @get("/{slug:str}/hello", media_type=MediaType.TEXT)
    def slug_handler(slug: FromPath[str]) -> str:
        return slug

    @get("/{path:path}", media_type=MediaType.TEXT)
    def catchall_handler(path: FromPath[Path]) -> str:
        return path.as_posix()

    handlers = [catchall_handler, slug_handler] if reverse_registration else [slug_handler, catchall_handler]

    with create_test_client(handlers) as client:
        specific_response = client.get("/foo/hello")
        assert specific_response.status_code == HTTP_200_OK
        assert specific_response.text == "foo"

        catchall_response = client.get("/foo/bar/baz")
        assert catchall_response.status_code == HTTP_200_OK
        assert catchall_response.text == "/foo/bar/baz"

        single_segment_response = client.get("/foo")
        assert single_segment_response.status_code == HTTP_200_OK
        assert single_segment_response.text == "/foo"


def test_specific_route_with_deeper_static_suffix_matches_before_path_type_catchall() -> None:
    # https://github.com/litestar-org/litestar/issues/4991
    @get("/{slug:str}/hello/world", media_type=MediaType.TEXT)
    def slug_handler(slug: FromPath[str]) -> str:
        return slug

    @get("/{path:path}", media_type=MediaType.TEXT)
    def catchall_handler(path: FromPath[Path]) -> str:
        return path.as_posix()

    with create_test_client([slug_handler, catchall_handler]) as client:
        specific_response = client.get("/foo/hello/world")
        assert specific_response.status_code == HTTP_200_OK
        assert specific_response.text == "foo"

        catchall_response = client.get("/foo/hello/other")
        assert catchall_response.status_code == HTTP_200_OK
        assert catchall_response.text == "/foo/hello/other"

        catchall_response_2 = client.get("/foo/bar/baz")
        assert catchall_response_2.status_code == HTTP_200_OK
        assert catchall_response_2.text == "/foo/bar/baz"


def test_path_type_node_without_handlers_is_not_found() -> None:
    # https://github.com/litestar-org/litestar/issues/4991
    @get("/{path:path}/foo", media_type=MediaType.TEXT)
    def handler(path: FromPath[Path]) -> str:
        return path.as_posix()

    with create_test_client([handler]) as client:
        assert client.get("/a/b").status_code == HTTP_404_NOT_FOUND


@pytest.mark.parametrize("reverse_registration", [False, True])
def test_nested_path_type_node_without_handlers_keeps_outer_catchall(reverse_registration: bool) -> None:
    # https://github.com/litestar-org/litestar/issues/4991
    @get("/{slug:str}/{inner:path}/end", media_type=MediaType.TEXT)
    def nested_handler(slug: FromPath[str], inner: FromPath[Path]) -> str:
        return f"{slug}:{inner.as_posix()}"

    @get("/{path:path}", media_type=MediaType.TEXT)
    def catchall_handler(path: FromPath[Path]) -> str:
        return path.as_posix()

    handlers = [catchall_handler, nested_handler] if reverse_registration else [nested_handler, catchall_handler]

    with create_test_client(handlers) as client:
        nested_response = client.get("/foo/bar/end")
        assert nested_response.status_code == HTTP_200_OK
        assert nested_response.text == "foo:bar"

        catchall_response = client.get("/foo/bar/other")
        assert catchall_response.status_code == HTTP_200_OK
        assert catchall_response.text == "/foo/bar/other"

        intermediate_response = client.get("/foo/bar")
        assert intermediate_response.status_code == HTTP_200_OK
        assert intermediate_response.text == "/foo/bar"


def test_base_path_param_resolution() -> None:
    # https://github.com/litestar-org/litestar/issues/1830
    @get("/{name:str}")
    async def hello_world(name: FromPath[str]) -> str:
        return f"Hello, {name}!"

    with create_test_client(hello_world) as client:
        response = client.get("/jon")
        assert response.status_code == HTTP_200_OK
        assert response.text == "Hello, jon!"

        response = client.get("/jon/bon")
        assert response.status_code == HTTP_404_NOT_FOUND

        response = client.get("/jon/bon/jovi")
        assert response.status_code == HTTP_404_NOT_FOUND


def test_base_path_param_resolution_2() -> None:
    # https://github.com/litestar-org/litestar/issues/1830#issuecomment-1642291149
    @get("/{name:str}")
    async def name_greeting(name: FromPath[str]) -> str:
        return f"Hello, {name}!"

    @get("/{age:int}")
    async def age_greeting(name: FromPath[str], age: FromPath[int]) -> str:
        return f"Hello, {name}! {age} is a great age to be!"

    age_router = Router("/{name:str}/age", route_handlers=[age_greeting])
    name_router = Router("/name", route_handlers=[name_greeting, age_router])

    with create_test_client(name_router) as client:
        response = client.get("/name/jon")
        assert response.status_code == HTTP_200_OK
        assert response.text == "Hello, jon!"

        response = client.get("/name/jon/age/42")
        assert response.status_code == HTTP_200_OK
        assert response.text == "Hello, jon! 42 is a great age to be!"

        response = client.get("/name/jon/bon")
        assert response.status_code == HTTP_404_NOT_FOUND


@pytest.mark.parametrize(
    "server_command",
    [
        pytest.param(["uvicorn", "app:app", "--port", "9999", "--root-path", "/test"], id="uvicorn"),
        pytest.param(["hypercorn", "app:app", "--bind", "127.0.0.1:9999", "--root-path", "/test"], id="hypercorn"),
        pytest.param(["daphne", "app:app", "--port", "9999", "--root-path", "/test"], id="daphne"),
    ],
)
@pytest.mark.xdist_group("live_server_test")
@pytest.mark.server_integration
def test_server_root_path_handling(
    tmp_path: Path, monkeypatch: MonkeyPatch, server_command: list[str], run_server: Callable[[str, list[str]], None]
) -> None:
    # https://github.com/litestar-org/litestar/issues/2998
    app = """
from litestar import Litestar, get, Request
from typing import List

@get("/handler")
async def handler(request: Request) -> List[str]:
    return [request.scope["path"], request.scope["root_path"]]

app = Litestar(route_handlers=[handler], dependency_scopes=("request", "handler"))
    """

    run_server(app, server_command)

    assert httpx2.get("http://127.0.0.1:9999/handler").json() == ["/handler", "/test"]


@pytest.mark.parametrize(
    "server_command",
    [
        pytest.param(["uvicorn", "app:app", "--port", "9999", "--root-path", "/test"], id="uvicorn"),
        pytest.param(["hypercorn", "app:app", "--bind", "127.0.0.1:9999", "--root-path", "/test"], id="hypercorn"),
        pytest.param(["daphne", "app:app", "--port", "9999", "--root-path", "/test"], id="daphne"),
    ],
)
@pytest.mark.xdist_group("live_server_test")
@pytest.mark.server_integration
def test_server_root_path_handling_empty_path(
    tmp_path: Path, monkeypatch: MonkeyPatch, server_command: list[str], run_server: Callable[[str, list[str]], None]
) -> None:
    # https://github.com/litestar-org/litestar/issues/3041
    app = """
from pathlib import Path

from litestar import Litestar
from litestar.handlers import get
from typing import Optional
from litestar.params import FromPath

@get(path=["/", "/{path:path}"])
async def pathfinder(path: FromPath[Optional[Path]] = None) -> str:
    return str(path)

app = Litestar(route_handlers=[pathfinder], debug=True, dependency_scopes=("request", "handler"))
    """

    run_server(app, server_command)

    assert httpx2.get("http://127.0.0.1:9999/").text == "None"
    assert httpx2.get("http://127.0.0.1:9999/something").text == "/something"


@pytest.mark.parametrize(
    "server_command",
    [
        pytest.param(["uvicorn", "app:app", "--port", "9999", "--root-path", "/test"], id="uvicorn"),
        pytest.param(["hypercorn", "app:app", "--bind", "127.0.0.1:9999", "--root-path", "/test"], id="hypercorn"),
        pytest.param(["daphne", "app:app", "--port", "9999", "--root-path", "/test"], id="daphne"),
    ],
)
@pytest.mark.xdist_group("live_server_test")
@pytest.mark.server_integration
def test_no_path_traversal_from_static_directory(
    tmp_path: Path, monkeypatch: MonkeyPatch, server_command: list[str], run_server: Callable[[str, list[str]], None]
) -> None:
    import http.client

    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("Hello, World!")

    app = """
from pathlib import Path
from litestar import Litestar
from litestar.static_files import create_static_files_router
import uvicorn

app = Litestar(
    route_handlers=[
        create_static_files_router(path="/static", directories=["static"]),
    ],
    dependency_scopes=("request", "handler"),
)
    """

    def send_request(host: str, port: int, path: str) -> http.client.HTTPResponse:
        connection = http.client.HTTPConnection(host, port)
        connection.request("GET", path)
        resp = connection.getresponse()
        connection.close()
        return resp

    run_server(app, server_command)

    response = send_request("127.0.0.1", 9999, "/static/index.html")
    assert response.status == 200

    response = send_request("127.0.0.1", 9999, "/static/../app.py")
    assert response.status == 404
