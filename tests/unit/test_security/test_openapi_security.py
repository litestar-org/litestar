"""Tests for per-operation OpenAPI security documentation on AbstractSecurityConfig."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from litestar import Litestar, Router, get, route
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi import OpenAPIConfig
from litestar.params import FromPath
from litestar.security.jwt import JWTAuth, JWTCookieAuth, Token
from litestar.testing import TestClient

if TYPE_CHECKING:
    from litestar.connection import ASGIConnection

BEARER: dict[str, list[str]] = {"BearerToken": []}


def retrieve_user(token: Token, connection: ASGIConnection[Any, Any, Any, Any]) -> None:
    return None


def make_jwt_auth(**kwargs: Any) -> JWTAuth[Any]:
    return JWTAuth[Any](token_secret="secret", retrieve_user_handler=retrieve_user, **kwargs)


def collect_operations(app: Litestar) -> dict[str, list[dict[str, list[str]]] | None]:
    paths = app.openapi_schema.paths or {}
    result: dict[str, list[dict[str, list[str]]] | None] = {}
    for path, path_item in paths.items():
        for method in ("get", "post", "put", "patch", "delete", "head", "options"):
            if (operation := getattr(path_item, method)) is not None:
                result[f"{method.upper()} {path}"] = operation.security
    return result


@get("/private", sync_to_thread=False)
def private_handler() -> None: ...


@get("/opt-out", sync_to_thread=False, opt={"exclude_from_auth": True})
def opt_out_handler() -> None: ...


@get("/pub/page", sync_to_thread=False)
def public_page_handler() -> None: ...


@get("/items/{item_id:int}", sync_to_thread=False)
def item_handler(item_id: FromPath[int]) -> None: ...


@route("/multi", http_method=["GET", "HEAD"], sync_to_thread=False)
def multi_method_handler() -> None: ...


@get("/custom-security", sync_to_thread=False, security=[{"ApiKey": []}])
def custom_security_handler() -> None: ...


@pytest.mark.parametrize(
    ("operation", "url", "expected_secured"),
    [
        ("GET /private", "/private", True),
        ("GET /opt-out", "/opt-out", False),
        ("GET /pub/page", "/pub/page", False),
        ("GET /api/pub/page", "/api/pub/page", False),
        ("GET /multi", "/multi", True),
        ("HEAD /multi", "/multi", False),
    ],
)
def test_openapi_security_matches_enforcement(operation: str, url: str, expected_secured: bool) -> None:
    app = Litestar(
        route_handlers=[
            private_handler,
            opt_out_handler,
            public_page_handler,
            multi_method_handler,
            Router("/api", route_handlers=[public_page_handler]),
        ],
        on_app_init=[make_jwt_auth(exclude=[r"^/pub/", r"^/api/pub/"], exclude_http_methods=["HEAD"]).on_app_init],
    )
    documented = collect_operations(app)
    assert documented[operation] == ([BEARER] if expected_secured else None)
    assert app.openapi_schema.security is None

    with TestClient(app) as client:
        method = operation.split(maxsplit=1)[0]
        assert (client.request(method, url).status_code == 401) is expected_secured


def test_exclude_on_parametrized_path_stays_secured_while_exclude_path_pattern_omits() -> None:
    app_dynamic = Litestar(
        route_handlers=[item_handler],
        on_app_init=[make_jwt_auth(exclude=[r"^/items/\d+$"]).on_app_init],
    )
    assert collect_operations(app_dynamic)["GET /items/{item_id}"] == [BEARER]

    app_static = Litestar(
        route_handlers=[item_handler],
        on_app_init=[make_jwt_auth(exclude_path_pattern=r"^/items/").on_app_init],
    )
    assert collect_operations(app_static)["GET /items/{item_id}"] is None


def test_scopes_without_http_omits_http_security() -> None:
    app = Litestar(
        route_handlers=[private_handler],
        on_app_init=[make_jwt_auth(scopes={"websocket"}).on_app_init],
    )
    assert collect_operations(app) == {"GET /private": None}


def test_handler_security_is_left_unchanged_and_document_security_is_preserved() -> None:
    app = Litestar(
        route_handlers=[private_handler, opt_out_handler, custom_security_handler],
        on_app_init=[make_jwt_auth().on_app_init],
        openapi_config=OpenAPIConfig(title="API", version="1.0.0", security=[{"GlobalKey": []}]),
    )
    documented = collect_operations(app)
    assert documented["GET /private"] == [{"GlobalKey": []}, BEARER]
    assert documented["GET /opt-out"] is None
    assert documented["GET /custom-security"] == [{"ApiKey": []}]


def test_multiple_backends_require_distinct_scheme_names() -> None:
    cookie_default = JWTCookieAuth[Any](token_secret="secret", retrieve_user_handler=retrieve_user)
    clashing = Litestar(
        route_handlers=[private_handler],
        on_app_init=[make_jwt_auth().on_app_init, cookie_default.on_app_init],
    )
    with pytest.raises(ImproperlyConfiguredException, match="BearerToken"):
        _ = clashing.openapi_schema

    cookie_named = JWTCookieAuth[Any](
        token_secret="secret",
        retrieve_user_handler=retrieve_user,
        openapi_security_scheme_name="CookieToken",
    )
    app = Litestar(
        route_handlers=[private_handler],
        on_app_init=[make_jwt_auth().on_app_init, cookie_named.on_app_init],
        openapi_config=OpenAPIConfig(title="API", version="1.0.0", security=[{"GlobalKey": []}]),
    )
    assert collect_operations(app) == {"GET /private": [{"GlobalKey": []}, BEARER, {"CookieToken": []}]}
