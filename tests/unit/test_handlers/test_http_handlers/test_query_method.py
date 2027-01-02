from typing import Annotated, Any

import pytest

from litestar import HttpMethod, Request, get, query, route
from litestar.config.cors import CORSConfig
from litestar.config.csrf import CSRFConfig
from litestar.exceptions import ImproperlyConfiguredException
from litestar.params import Body, JSONBody, MsgPackBody, RawBody, URLEncodedBody
from litestar.status_codes import (
    HTTP_200_OK,
    HTTP_204_NO_CONTENT,
    HTTP_400_BAD_REQUEST,
    HTTP_405_METHOD_NOT_ALLOWED,
    HTTP_415_UNSUPPORTED_MEDIA_TYPE,
)
from litestar.testing import create_test_client
from litestar.types import Method


def test_query_request_with_json_body() -> None:
    @query("/search")
    async def handler(data: JSONBody[dict[str, Any]]) -> dict[str, Any]:
        return {"received": data}

    with create_test_client(handler) as client:
        response = client.request("QUERY", "/search", json={"term": "litestar"})
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"received": {"term": "litestar"}}


@pytest.mark.parametrize("http_method", ["QUERY", HttpMethod.QUERY])
def test_route_decorator_with_query_method(http_method: Any) -> None:
    @route("/", http_method=http_method)
    async def handler(data: JSONBody[dict[str, int]]) -> dict[str, int]:
        return data

    with create_test_client(handler) as client:
        response = client.request("QUERY", "/", json={"a": 1})
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"a": 1}


def test_route_decorator_with_get_and_query_methods() -> None:
    @route("/", http_method=["GET", "QUERY"])
    async def handler(request: Request[Any, Any, Any]) -> dict[str, str]:
        return {"method": request.method, "body": (await request.body()).decode()}

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"method": "GET", "body": ""}

        response = client.request("QUERY", "/", content=b"select 1", headers={"content-type": "text/plain"})
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"method": "QUERY", "body": "select 1"}


def test_query_on_get_only_route_is_not_allowed() -> None:
    @get("/")
    async def handler() -> None:
        return None

    with create_test_client(handler) as client:
        response = client.request("QUERY", "/", json={})
        assert response.status_code == HTTP_405_METHOD_NOT_ALLOWED
        assert response.headers["allow"] == "GET, OPTIONS"


def test_get_on_query_only_route_is_not_allowed() -> None:
    @query("/")
    async def handler() -> None:
        return None

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_405_METHOD_NOT_ALLOWED
        assert response.headers["allow"] == "QUERY, OPTIONS"


def test_options_response_lists_query() -> None:
    @route("/", http_method=["GET", "QUERY"])
    async def handler() -> None:
        return None

    with create_test_client(handler) as client:
        response = client.options("/")
        assert response.status_code == HTTP_204_NO_CONTENT
        assert response.headers["allow"] == "GET, OPTIONS, QUERY"


def test_csrf_middleware_treats_query_as_safe() -> None:
    @query("/")
    async def handler(data: JSONBody[dict[str, int]]) -> dict[str, int]:
        return data

    with create_test_client(handler, csrf_config=CSRFConfig(secret="secret")) as client:
        response = client.request("QUERY", "/", json={"a": 1})
        assert response.status_code == HTTP_200_OK
        assert response.json() == {"a": 1}
        assert "csrftoken" in response.cookies

        response = client.request("QUERY", "/", headers={"content-type": "multipart/form-data"})
        assert response.status_code == HTTP_415_UNSUPPORTED_MEDIA_TYPE


@pytest.mark.parametrize(
    "allow_methods, expected_status_code", [(["GET", "QUERY"], HTTP_204_NO_CONTENT), (["GET"], HTTP_400_BAD_REQUEST)]
)
def test_cors_preflight_for_query_with_explicit_methods(allow_methods: list[Any], expected_status_code: int) -> None:
    @query("/")
    async def handler() -> None:
        return None

    cors_config = CORSConfig(allow_origins=["https://example.com"], allow_methods=allow_methods)
    with create_test_client(handler, cors_config=cors_config) as client:
        response = client.options(
            "/", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "QUERY"}
        )
        assert response.status_code == expected_status_code
        if expected_status_code == HTTP_204_NO_CONTENT:
            assert response.headers["access-control-allow-methods"] == "GET, QUERY"


def test_cached_query_responses_are_keyed_like_other_methods() -> None:
    calls: list[dict[str, int]] = []

    @query("/", cache=True)
    async def handler(data: JSONBody[dict[str, int]]) -> dict[str, int]:
        calls.append(data)
        return data

    with create_test_client(handler) as client:
        responses = [
            client.request("QUERY", "/", params={"q": q}, json={"a": a}).json()
            for q, a in (("1", 1), ("1", 2), ("2", 3))
        ]

    assert responses == [{"a": 1}, {"a": 1}, {"a": 3}]
    assert calls == [{"a": 1}, {"a": 3}]


@pytest.mark.parametrize("http_methods", [["GET", "QUERY"], ["GET", "HEAD"]])
def test_handler_serving_get_cannot_declare_data(http_methods: list[Method]) -> None:
    @route("/", http_method=http_methods)
    async def handler(data: JSONBody[dict[str, int]]) -> None:
        return None

    with (
        pytest.raises(ImproperlyConfiguredException, match="which a handler whose methods include 'GET' does not take"),
        create_test_client(handler),
    ):
        pass


@query("/json")
async def query_json(data: JSONBody[dict[str, int]]) -> dict[str, int]:
    return data


@query("/msgpack")
async def query_msgpack(data: MsgPackBody[dict[str, int]]) -> dict[str, int]:
    return data


@query("/form")
async def query_form(data: URLEncodedBody[dict[str, str]]) -> dict[str, str]:
    return data


@query("/raw")
async def query_raw(body: RawBody) -> int:
    return len(body)


@query("/request")
async def query_request(request: Request[Any, Any, Any]) -> int:
    return len(await request.body())


@query("/both")
async def query_both(data: JSONBody[dict[str, int]], body: RawBody) -> int:
    return len(body)


@query("/custom-case")
async def query_custom_case(data: Annotated[dict[str, int], Body(media_type="Application/JSON")]) -> dict[str, int]:
    return data


@query("/custom-parameters")
async def query_custom_parameters(
    data: Annotated[dict[str, int], Body(media_type="application/json; charset=utf-8")],
) -> dict[str, int]:
    return data


@pytest.mark.parametrize(
    "path, content, content_type, status_code, accept_query",
    [
        ("/json", b'{"a": 1}', None, HTTP_400_BAD_REQUEST, None),
        ("/json", b'{"a": 1}', "text/plain", HTTP_415_UNSUPPORTED_MEDIA_TYPE, "application/json"),
        ("/json", b'{"a": 1}', "application/json; charset=utf-8", HTTP_200_OK, None),
        ("/json", b'{"a": 1}', "application/vnd.api+json", HTTP_200_OK, None),
        ("/json", b"", "application/json", HTTP_400_BAD_REQUEST, None),
        ("/msgpack", b"\x81\xa1a\x01", "application/x-msgpack", HTTP_200_OK, None),
        ("/msgpack", b'{"a": 1}', "application/json", HTTP_415_UNSUPPORTED_MEDIA_TYPE, "application/vnd.msgpack"),
        ("/form", b"a=1", "application/x-www-form-urlencoded", HTTP_200_OK, None),
        (
            "/form",
            b'{"a": 1}',
            "application/json",
            HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "application/x-www-form-urlencoded",
        ),
        ("/raw", b"abc", None, HTTP_400_BAD_REQUEST, None),
        ("/raw", b"abc", "text/csv", HTTP_200_OK, None),
        ("/request", b"abc", None, HTTP_400_BAD_REQUEST, None),
        ("/request", b"", None, HTTP_400_BAD_REQUEST, None),
        ("/request", b"abc", "text/csv", HTTP_200_OK, None),
        ("/both", b'{"a": 1}', "application/json", HTTP_200_OK, None),
        ("/both", b'{"a": 1}', "text/plain", HTTP_415_UNSUPPORTED_MEDIA_TYPE, "application/json"),
        ("/custom-case", b'{"a": 1}', "application/json", HTTP_200_OK, None),
        ("/custom-parameters", b'{"a": 1}', "application/json", HTTP_200_OK, None),
    ],
)
def test_query_request_content_type_must_match_the_declared_body(
    path: str, content: bytes, content_type: str | None, status_code: int, accept_query: str | None
) -> None:
    headers = {"content-type": content_type} if content_type else {}
    handlers = [
        query_json,
        query_msgpack,
        query_form,
        query_raw,
        query_request,
        query_both,
        query_custom_case,
        query_custom_parameters,
    ]
    with create_test_client(handlers) as client:
        response = client.request("QUERY", path, content=content, headers=headers)

    assert response.status_code == status_code
    assert response.headers.get("accept-query") == accept_query


def test_post_request_content_type_is_not_checked() -> None:
    @route("/", http_method=["POST", "QUERY"])
    async def handler(data: JSONBody[dict[str, int]]) -> dict[str, int]:
        return data

    with create_test_client(handler) as client:
        assert client.post("/", content=b'{"a": 1}').status_code == 201
        assert client.request("QUERY", "/", content=b'{"a": 1}').status_code == HTTP_400_BAD_REQUEST
