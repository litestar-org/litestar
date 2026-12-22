from typing import Any

import pytest

from litestar import Litestar, get, post
from litestar._openapi.plugin import OpenAPIPlugin
from litestar.connection import ASGIConnection
from litestar.di import NamedDependency, Provider
from litestar.exceptions import (
    ClientException,
    HTTPException,
    NotAuthorizedException,
    NotFoundException,
    PermissionDeniedException,
)
from litestar.handlers import BaseRouteHandler
from litestar.openapi.datastructures import ResponseSpec
from litestar.openapi.spec import Example
from litestar.params import FromQuery
from litestar.plugins import CheckFinding


def _check(app: Litestar) -> list[CheckFinding]:
    return list(app.plugins.get(OpenAPIPlugin).check(app))


def test_valid_schema() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> None: ...

    app = Litestar([handler])

    assert _check(app) == []
    assert app.plugins.get(OpenAPIPlugin)._openapi is None


def test_duplicate_operation_id() -> None:
    @get("/one", operation_id="dup", sync_to_thread=False)
    def one() -> None: ...

    @get("/two", operation_id="dup", sync_to_thread=False)
    def two() -> None: ...

    (finding,) = _check(Litestar([one, two]))

    assert finding.code == "openapi.schema-error"
    assert finding.level == "error"
    assert finding.message.startswith("operation_ids must be unique")


def test_schema_cannot_be_encoded() -> None:
    @get(
        "/",
        responses={400: ResponseSpec(data_container=dict[str, str], examples=[Example(value=object())])},
        sync_to_thread=False,
    )
    def handler() -> None: ...

    (finding,) = _check(Litestar([handler]))

    assert finding.code == "openapi.schema-error"


def test_schema_is_encoded_with_type_encoders() -> None:
    class Custom: ...

    @get(
        "/",
        responses={400: ResponseSpec(data_container=dict[str, str], examples=[Example(value=Custom())])},
        sync_to_thread=False,
    )
    def handler() -> None: ...

    assert _check(Litestar([handler], type_encoders={Custom: lambda _: "custom"})) == []


def test_other_exception() -> None:
    def create_operation_id(*_: Any) -> str:
        raise KeyError("name")

    @get("/", operation_id=create_operation_id, sync_to_thread=False)
    def handler() -> None: ...

    (finding,) = _check(Litestar([handler]))

    assert finding.message.startswith("KeyError('name')")


def test_openapi_disabled() -> None:
    assert _check(Litestar([], openapi_config=None)) == []


def test_undocumented_exception() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> None:
        raise NotFoundException

    app = Litestar([handler])

    assert _check(app) == [
        CheckFinding(
            code="openapi.undocumented-response",
            message="can respond with 404 (NotFoundException), which is not in 'raises' or 'responses'",
            level="warning",
            route_handler=app.route_handler_method_map["/"]["GET"],
            file=__file__,
            line=handler.fn.__code__.co_firstlineno + 2,
        )
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"raises": [NotFoundException]},
        {"responses": {404: ResponseSpec(data_container=dict[str, str])}},
    ],
    ids=["raises", "responses"],
)
def test_documented_exception(kwargs: dict[str, Any]) -> None:
    @get("/", sync_to_thread=False, **kwargs)
    def handler(name: FromQuery[str]) -> None:
        if name == "invalid":
            raise ClientException
        raise NotFoundException

    assert _check(Litestar([handler])) == []


def test_status_code_reported_once() -> None:
    @get(["/one", "/two"], sync_to_thread=False)
    def handler(name: FromQuery[str]) -> None:
        if name == "taken":
            raise HTTPException("taken", status_code=409)
        raise HTTPException("reserved", status_code=409)

    (finding,) = _check(Litestar([handler]))

    assert finding.line == handler.fn.__code__.co_firstlineno + 3


def test_guard_and_dependency() -> None:
    def guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        raise PermissionDeniedException

    def user() -> str:
        raise NotAuthorizedException

    @get("/one", sync_to_thread=False)
    def one() -> None: ...

    @get("/two", dependencies={"user": Provider(user, key="user", sync_to_thread=False)}, sync_to_thread=False)
    def two(user: NamedDependency[str]) -> None: ...

    findings = _check(Litestar([one, two], guards=[guard]))

    assert [
        (finding.route_handler.handler_name, finding.message[:20]) for finding in findings if finding.route_handler
    ] == [("one", "can respond with 403"), ("two", "can respond with 403"), ("two", "can respond with 401")]


@pytest.mark.parametrize("path, expected", [("/", 1), ("/{name:str}", 0), (["/", "/{name:str}"], 1)])
def test_bad_request(path: Any, expected: int) -> None:
    @get(path, sync_to_thread=False)
    def handler() -> None:
        raise ClientException

    findings = _check(Litestar([handler]))

    assert [finding.message[:20] for finding in findings] == ["can respond with 400"] * expected


def test_excluded_handler() -> None:
    @get("/", include_in_schema=False, sync_to_thread=False)
    def handler() -> None:
        raise NotFoundException

    @post("/", sync_to_thread=False)
    def included_handler() -> None: ...

    assert _check(Litestar([handler, included_handler])) == []


def test_schema_error_does_not_hide_undocumented() -> None:
    @get("/one", operation_id="dup", sync_to_thread=False)
    def one() -> None:
        raise NotFoundException

    @get("/two", operation_id="dup", sync_to_thread=False)
    def two() -> None: ...

    assert [finding.code for finding in _check(Litestar([one, two]))] == [
        "openapi.schema-error",
        "openapi.undocumented-response",
    ]
