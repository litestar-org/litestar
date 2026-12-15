"""A large part of the tests in this file were adapted from:

https://github.com/encode/starlette/blob/master/tests/test_requests.py. And are meant to ensure our compatibility with
their API.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call, patch

import pytest

from litestar import Request, asgi, get, post
from litestar.connection.base import AuthT, StateT, UserT, empty_send
from litestar.datastructures import Address, Cookie, State
from litestar.exceptions import (
    ClientException,
    InternalServerException,
    LitestarException,
    LitestarWarning,
    SerializationException,
)
from litestar.params import RawBody
from litestar.response.base import ASGIResponse
from litestar.serialization import encode_json, encode_msgpack
from litestar.status_codes import HTTP_400_BAD_REQUEST, HTTP_413_REQUEST_ENTITY_TOO_LARGE
from litestar.testing import RequestFactory, create_test_client

if TYPE_CHECKING:
    from litestar.types import ASGIApp, Receive, Scope, Send


@get("/", sync_to_thread=False, request_max_body_size=None)
def _route_handler() -> None:
    pass


@pytest.fixture(name="scope")
def scope_fixture(create_scope: Callable[..., Scope]) -> Scope:
    return create_scope(type="http", route_handler=_route_handler)


async def test_request_empty_body_to_json(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=b""):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        request_json = await request_empty_payload.json()
        assert request_json is None


async def test_request_invalid_body_to_json(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=b"invalid"), pytest.raises(SerializationException):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        await request_empty_payload.json()


async def test_request_valid_body_to_json(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=b'{"test": "valid"}'):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        request_json = await request_empty_payload.json()
        assert request_json == {"test": "valid"}


async def test_request_empty_body_to_msgpack(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=b""):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        request_msgpack = await request_empty_payload.msgpack()
        assert request_msgpack is None


async def test_request_invalid_body_to_msgpack(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=b"invalid"), pytest.raises(SerializationException):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        await request_empty_payload.msgpack()


async def test_request_valid_body_to_msgpack(anyio_backend: str, scope: Scope) -> None:
    with patch.object(Request, "body", return_value=encode_msgpack({"test": "valid"})):
        request_empty_payload: Request[Any, Any, State] = Request(scope=scope)
        request_msgpack = await request_empty_payload.msgpack()
        assert request_msgpack == {"test": "valid"}


def test_request_url_for() -> None:
    @get(path="/proxy", name="proxy")
    def proxy() -> None:
        pass

    @get(path="/test", signature_namespace={"dict": dict})
    def root(request: Request[Any, Any, State]) -> dict[str, str]:
        return {"url": request.url_for("proxy")}

    @get(path="/test-none", signature_namespace={"dict": dict})
    def test_none(request: Request[Any, Any, State]) -> dict[str, str]:
        return {"url": request.url_for("none")}

    with create_test_client(route_handlers=[proxy, root, test_none]) as client:
        response = client.get("/test")
        assert response.json() == {"url": "http://testserver.local/proxy"}

        response = client.get("/test-none")
        assert response.status_code == 500


def test_request_url_for_by_name() -> None:
    @get(path="/proxy")
    def proxy() -> None:
        pass

    @get(path="/test", signature_namespace={"dict": dict})
    def root(request: Request[Any, Any, State]) -> dict[str, str]:
        return {"url": request.url_for(proxy)}

    with create_test_client(route_handlers=[proxy, root]) as client:
        response = client.get("/test")
        assert response.json() == {"url": "http://testserver.local/proxy"}


def test_route_handler_property() -> None:
    value: Any = {}

    @get("/")
    def handler(request: Request[Any, Any, State]) -> None:
        value["handler"] = request.route_handler

    with create_test_client(route_handlers=[handler]) as client:
        client.get("/")
        assert str(value["handler"]) == str(handler)


def test_custom_request_class() -> None:
    value: Any = {}

    class MyRequest(Request[UserT, AuthT, StateT]):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.scope["called"] = True  # type: ignore[typeddict-unknown-key]

    @get("/", signature_types=[MyRequest])
    def handler(request: MyRequest[Any, Any, State]) -> None:
        value["called"] = request.scope.get("called")

    with create_test_client(route_handlers=[handler], request_class=MyRequest) as client:
        client.get("/")
        assert value["called"]


def test_request_url() -> None:
    mock = MagicMock()

    @get(["/", "123"])
    def handler(request: Request) -> None:
        mock({"method": request.method, "url": str(request.url)})

    with create_test_client(handler, raise_server_exceptions=True) as client:
        assert client.get("/").status_code == 200
        assert client.get("/123?a=abc").status_code == 200

    mock.assert_has_calls(
        [
            call({"method": "GET", "url": "http://testserver.local/"}),
            call({"method": "GET", "url": "http://testserver.local/123?a=abc"}),
        ]
    )


def test_request_query_params() -> None:
    mock = MagicMock()

    @get("/")
    def handler(request: Request) -> None:
        mock(dict(request.query_params))

    with create_test_client(handler) as client:
        client.get("/?a=123&b=456")

    mock.assert_called_once_with({"a": "123", "b": "456"})


def test_request_headers() -> None:
    mock = MagicMock()

    @get("/")
    def handler(request: Request) -> None:
        mock(dict(request.headers))

    with create_test_client(handler) as client:
        client.get("/", headers={"host": "example.org"})

    mock.assert_called_once_with(
        {
            "host": "example.org",
            "user-agent": "testclient",
            "accept-encoding": "gzip, deflate, br, zstd",
            "accept": "*/*",
            "connection": "keep-alive",
        }
    )


def test_request_accept_header() -> None:
    mock = MagicMock()

    @get("/")
    def handler(request: Request) -> None:
        mock(list(request.accept))

    with create_test_client(handler) as client:
        client.get("/", headers={"Accept": "text/plain, application/xml;q=0.7, text/html;p=test"})

    mock.assert_called_once_with(["text/html;p=test", "text/plain", "application/xml;q=0.7"])


@pytest.mark.parametrize(
    "scope_values,expected_client",
    (
        ({"type": "http", "route_handler": _route_handler, "client": ["client", 42]}, Address("client", 42)),
        ({"type": "http", "route_handler": _route_handler, "client": None}, None),
        ({"type": "http", "route_handler": _route_handler}, None),
    ),
)
def test_request_client(
    scope_values: dict[str, Any], expected_client: Address | None, create_scope: Callable[..., Scope]
) -> None:
    scope = create_scope()
    scope.update(scope_values)  # type: ignore[typeddict-item]
    if "client" not in scope_values:
        del scope["client"]  # type: ignore[misc]
    client = Request[Any, Any, State](scope).client
    assert client == expected_client


def test_request_body() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        body = await request.body()
        return encode_json({"body": body.decode()})

    with create_test_client([handler]) as client:
        response = client.post("/")
        assert response.json() == {"body": ""}

        response = client.post("/", content="foo")
        assert response.json() == {"body": "foo"}


def test_request_stream() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        body = b""
        async for chunk in request.stream():
            body += chunk
        return encode_json({"body": body.decode()})

    with create_test_client([handler]) as client:
        response = client.post("/")
        assert response.json() == {"body": ""}

        response = client.post("/", content="abc")
        assert response.json() == {"body": "abc"}


def test_request_form_urlencoded() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        form = await request.form()

        return encode_json({"form": dict(form)})

    with create_test_client([handler]) as client:
        response = client.post("/", data={"abc": "123 @"})
        assert response.json() == {"form": {"abc": "123 @"}}


def test_request_form_urlencoded_multi_keys() -> None:
    @post("/")
    async def handler(request: Request) -> Any:
        return (await request.form()).getall("foo")

    with create_test_client(handler) as client:
        assert client.post("/", data={"foo": ["1", "2"]}).json() == ["1", "2"]


def test_request_form_multipart_multi_keys() -> None:
    @post("/")
    async def handler(request: Request) -> int:
        return len((await request.form()).getall("foo"))

    with create_test_client(handler) as client:
        assert client.post("/", data={"foo": "1"}, files={"foo": b"a"}).json() == 2


def test_request_body_then_stream() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        body = await request.body()
        chunks = b""
        async for chunk in request.stream():
            chunks += chunk
        return encode_json({"body": body.decode(), "stream": chunks.decode()})

    with create_test_client([handler]) as client:
        response = client.post("/", content="abc")
        assert response.json() == {"body": "abc", "stream": "abc"}


def test_request_stream_then_body() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        chunks = b""
        async for chunk in request.stream():
            chunks += chunk
        try:
            body = await request.body()
        except InternalServerException:
            body = b"<stream consumed>"
        return encode_json({"body": body.decode(), "stream": chunks.decode()})

    with create_test_client([handler]) as client:
        response = client.post("/", content="abc")
        assert response.json() == {"body": "<stream consumed>", "stream": "abc"}


def test_request_json() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        data = await request.json()
        return encode_json({"json": data})

    with create_test_client(handler) as client:
        response = client.post("/", json={"a": "123"})
        assert response.json() == {"json": {"a": "123"}}


def test_request_raw_path() -> None:
    mock = MagicMock()

    @get("/he/llo")
    def handler(request: Request) -> None:
        path = str(request.scope["path"])
        raw_path = str(request.scope["raw_path"])
        mock(f"{path}, {raw_path}")

    with create_test_client(handler) as client:
        client.get("/he%2Fllo")

    mock.assert_called_once_with("/he/llo, b'/he%2Fllo'")


async def test_request_disconnect(create_scope: Callable[..., Scope]) -> None:
    """If a client disconnect occurs while reading request body then InternalServerException should be raised."""

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        request = Request[Any, Any, State](scope, receive)
        await request.body()

    async def receiver() -> dict[str, str]:
        return {"type": "http.disconnect"}

    with pytest.raises(InternalServerException):
        await app(
            create_scope(type="http", route_handler=_route_handler, method="POST", path="/"),
            receiver,  # type: ignore[arg-type]
            empty_send,
        )


def test_request_state() -> None:
    @get("/", signature_namespace={"dict": dict})
    def handler(request: Request[Any, Any, State]) -> dict[Any, Any]:
        request.state.test = 1
        assert request.state.test == 1
        return request.state.dict()

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.json()["test"] == 1


def test_request_cookies() -> None:
    @get("/")
    def handler(request: Request) -> ASGIResponse:
        mycookie = request.cookies.get("mycookie")
        if mycookie:
            return ASGIResponse(body=mycookie.encode("utf-8"), media_type="text/plain")
        return ASGIResponse(
            body=b"Hello, world!",
            media_type="text/plain",
            cookies=[Cookie(key="mycookie", value="Hello, cookies!")],
        )

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.text == "Hello, world!"
        response = client.get("/")
        assert response.text == "Hello, cookies!"


def test_request_cookies_from_multiple_cookie_headers_in_scope() -> None:
    scope = RequestFactory().get().scope
    scope["headers"] = [(b"cookie", b"a=1; dup=first"), (b"cookie", b"dup=second; b=2")]

    assert Request[Any, Any, Any](scope).cookies == {"a": "1", "dup": "first", "b": "2"}


def test_request_cookies_from_multiple_cookie_headers() -> None:
    @get("/")
    def handler(request: Request) -> dict[str, str]:
        return request.cookies

    with create_test_client(handler) as client:
        response = client.get("/", headers=[("cookie", "a=1; dup=first"), ("cookie", "dup=second; b=2")])
        assert response.json() == {"a": "1", "dup": "first", "b": "2"}


def test_chunked_encoding() -> None:
    @post("/")
    async def handler(request: Request) -> bytes:
        body = await request.body()
        return encode_json({"body": body.decode()})

    with create_test_client([handler]) as client:

        def post_body() -> Generator[bytes, None, None]:
            yield b"foo"
            yield b"bar"

        response = client.post("/", content=post_body())
        assert response.json() == {"body": "foobar"}


def test_request_send_push_promise() -> None:
    @asgi("/")
    async def handler(scope: Scope, receive: Receive, send: Send) -> None:
        # the server is push-enabled
        scope["extensions"]["http.response.push"] = {}  # type: ignore[index]

        request = Request[Any, Any, State](scope, receive, send)
        await request.send_push_promise("/style.css")

        response = ASGIResponse(body=encode_json({"json": "OK"}))
        await response(scope, receive, send)

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.json() == {"json": "OK"}


def test_request_send_push_promise_without_push_extension() -> None:
    """If server does not support the `http.response.push` extension,

    .send_push_promise() does nothing.
    """

    @get("/")
    async def handler(request: Request) -> str:
        with pytest.warns(LitestarWarning, match="Attempted to send a push promise"):
            await request.send_push_promise("/style.css")
        return "Ok"

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.text == "Ok"


def test_request_send_push_promise_without_push_extension_raises() -> None:
    """If server does not support the `http.response.push` extension,

    .send_push_promise() does nothing.
    """

    @get("/")
    async def handler(request: Request) -> str:
        await request.send_push_promise("/style.css", raise_if_unavailable=True)
        return "Ok"

    with create_test_client([handler], raise_server_exceptions=True) as client:
        with pytest.raises(LitestarException, match="Attempted to send a push promise"):
            client.get("/")


class BeforeRequestMiddleWare:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope["state"]["main"] = 1
        await self.app(scope, receive, send)


def test_state() -> None:
    def before_request(request: Request[Any, Any, State]) -> None:
        assert request.state.main == 1
        request.state.main = 2

    @get(path="/", signature_namespace={"dict": dict})
    async def get_state(request: Request[Any, Any, State]) -> dict[str, str]:
        return {"state": request.state.main}

    with create_test_client(
        route_handlers=[get_state], middleware=[BeforeRequestMiddleWare], before_request=before_request
    ) as client:
        response = client.get("/")
        assert response.json() == {"state": 2}


def test_request_body_exceeding_content_length_is_allowed() -> None:
    """Body larger than Content-Length but within request_max_body_size succeeds.

    Decompression middleware can legitimately produce a body larger than the
    wire-format Content-Length. Content-length enforcement is delegated to the
    ASGI server (e.g. uvicorn).
    """

    @post("/", request_max_body_size=10)
    def handler(body: RawBody) -> bytes:
        return body

    with create_test_client([handler]) as client:
        response = client.post("/", headers={"content-length": "1"}, content=b"ab")
        assert response.status_code == 201
        assert response.content == b"ab"


def test_request_body_exceeding_content_length_still_enforces_max_body_size() -> None:
    """Content-length mismatch is allowed, but request_max_body_size is still enforced."""

    @post("/", request_max_body_size=1)
    def handler(body: RawBody) -> bytes:
        return body

    with create_test_client([handler]) as client:
        response = client.post("/", headers={"content-length": "1"}, content=b"ab")
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE


def test_request_body_exceeds_max_request_body_size() -> None:
    @post("/one", request_max_body_size=1)
    async def handler_one(request: Request) -> None:
        await request.body()

    @post("/two", request_max_body_size=1)
    async def handler_two(body: RawBody) -> None:
        pass

    with create_test_client([handler_one, handler_two]) as client:
        response = client.post("/one", headers={"content-length": "2"}, content=b"ab")
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE

        response = client.post("/two", headers={"content-length": "2"}, content=b"ab")
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE


def test_request_body_exceeds_max_request_body_size_chunked() -> None:
    @post("/one", request_max_body_size=1)
    async def handler_one(request: Request) -> None:
        assert request.headers["transfer-encoding"] == "chunked"
        await request.body()

    @post("/two", request_max_body_size=1)
    async def handler_two(body: RawBody, request: Request) -> None:
        assert request.headers["transfer-encoding"] == "chunked"
        await request.body()

    def generator() -> Generator[bytes, None, None]:
        yield b"1"
        yield b"2"

    with create_test_client([handler_one, handler_two]) as client:
        response = client.post("/one", content=generator())
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE

        response = client.post("/two", content=generator())
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE


def test_request_content_length() -> None:
    @post("/")
    def handler(request: Request) -> dict:
        return {"content-length": request.content_length}

    with create_test_client([handler]) as client:
        assert client.post("/", content=b"1").json() == {"content-length": 1}


def test_request_invalid_content_length() -> None:
    @post("/")
    def handler(request: Request) -> dict:
        return {"content-length": request.content_length}

    with create_test_client([handler]) as client:
        response = client.post("/", content=b"1", headers={"content-length": "a"})
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json() == {"detail": "Invalid content-length: 'a'", "status_code": 400}


@pytest.mark.parametrize("build_headers_first", [False, True])
def test_request_headers_read_from_raw_scope_headers(
    create_scope: Callable[..., Scope], build_headers_first: bool
) -> None:
    request = Request[Any, Any, State](
        create_scope(
            headers=[
                (b"Content-Length", b"3"),
                (b"content-length", b"9"),
                (b"Content-Type", b"text/plain; charset=utf-8"),
                (b"content-type", b"application/json"),
                (b"Cookie", b"session=abc\xe9"),
                (b"cookie", b"theme=dark; session=ignored"),
            ]
        )
    )
    if build_headers_first:
        assert request.headers.getall("content-length") == ["3", "9"]

    assert request.content_length == 3
    assert request.content_type == ("text/plain", {"charset": "utf-8"})
    assert request.cookies == {"session": "abc\xe9", "theme": "dark"}


@pytest.mark.parametrize("build_headers_first", [False, True])
def test_request_missing_and_invalid_raw_scope_headers(
    create_scope: Callable[..., Scope], build_headers_first: bool
) -> None:
    request = Request[Any, Any, State](create_scope(headers=[(b"Content-Length", b"a")]))
    if build_headers_first:
        assert request.headers.get("content-length") == "a"

    assert request.content_type == ("", {})
    assert request.cookies == {}
    with pytest.raises(ClientException, match="Invalid content-length: 'a'"):
        request.content_length
