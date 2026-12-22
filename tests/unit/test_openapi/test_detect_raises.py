# pyright: reportUnnecessaryTypeIgnoreComment=false

import functools
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import pytest

from litestar import Controller, Litestar, exceptions, get
from litestar.connection import ASGIConnection
from litestar.di import NamedDependency, Provider
from litestar.exceptions import (
    HTTPException,
    NotAuthorizedException,
    NotFoundException,
    PermissionDeniedException,
    ServiceUnavailableException,
)
from litestar.handlers import BaseRouteHandler
from litestar.openapi import OpenAPIConfig, ResponseSpec
from litestar.params import FromQuery
from litestar.security.guards import guard
from litestar.status_codes import HTTP_409_CONFLICT


class OutOfStockException(HTTPException):
    status_code = 410
    detail = "Out of stock"


shadowed_status_code = 418


class OwnMessageException(HTTPException):
    status_code = 410

    def __init__(self, item: str) -> None:
        super().__init__(f"{item} is gone")


class LazySettings:
    @property
    def status_code(self) -> int:
        raise RuntimeError("not loaded")


lazy_settings = LazySettings()


class CustomInitException(HTTPException):
    def __init__(self, status_code: int) -> None:
        super().__init__(status_code=status_code)


class RequiredKeywordException(HTTPException):
    def __init_subclass__(cls, *, code: str) -> None: ...


class NoHTTPException(Exception): ...


def get_error_responses(*route_handlers: Any, detect_raises: bool = True, **kwargs: Any) -> dict[str, Any]:
    config = OpenAPIConfig(title="t", version="1", detect_raises=detect_raises)
    app = Litestar(list(route_handlers), openapi_config=config, **kwargs)
    responses = app.openapi_schema.to_schema()["paths"]["/"]["get"]["responses"]
    return {status_code: response for status_code, response in responses.items() if status_code != "200"}


def get_schema(response: dict[str, Any]) -> dict[str, Any]:
    return response["content"]["application/json"]["schema"]  # type: ignore[no-any-return]


@get("/")
async def multiple_raises_handler(flag: FromQuery[bool] = True) -> None:
    if flag:
        raise NotFoundException("nope")
    try:
        raise OutOfStockException
    except ValueError as exc:
        raise exceptions.PermissionDeniedException(detail="no") from exc


def test_disabled_by_default() -> None:
    assert OpenAPIConfig(title="t", version="1").detect_raises is False
    assert get_error_responses(multiple_raises_handler, detect_raises=False).keys() == {"400"}


def test_handler() -> None:
    responses = get_error_responses(multiple_raises_handler)

    assert responses.keys() == {"400", "403", "404", "410"}
    assert get_schema(responses["404"])["description"] == "Not Found Exception"
    assert responses["410"]["description"] == "Out of stock"


def test_status_code_argument() -> None:
    @get("/")
    async def handler(name: FromQuery[str], shadowed_status_code: FromQuery[int]) -> None:
        if name == "literal":
            raise HTTPException("a", status_code=402)
        if name == "constant":
            raise HTTPException(status_code=HTTP_409_CONFLICT)
        if name == "enum":
            raise HTTPException(status_code=HTTPStatus.GONE)
        raise HTTPException(status_code=shadowed_status_code)

    responses = get_error_responses(handler)

    assert responses.keys() == {"400", "402", "409", "410"}
    assert get_schema(responses["402"])["description"] == "HTTP Exception"
    assert get_schema(responses["410"])["examples"] == [{"status_code": 410, "detail": "Gone", "extra": {}}]


def test_ignores_what_is_no_known_http_exception() -> None:
    error = NotFoundException()

    @get("/")
    async def handler(name: FromQuery[str]) -> None:
        class LocalException(HTTPException):
            status_code = 418

        if name == "no-http":
            raise NoHTTPException
        if name == "custom-init":
            raise CustomInitException(409)
        if name == "settings":
            raise HTTPException(status_code=lazy_settings.status_code)
        if name == "undefined":
            raise UndefinedException
        if name == "local":
            raise LocalException
        try:
            raise error
        except NotFoundException:
            raise

    responses = get_error_responses(handler)

    class UndefinedException(HTTPException): ...

    assert responses.keys() == {"400"}


def test_status_code_argument_of_exception_with_required_subclass_keyword() -> None:
    @get("/")
    async def handler() -> None:
        raise RequiredKeywordException(status_code=409)

    assert get_error_responses(handler).keys() == {"409"}


def test_exception_with_own_init_and_status_code() -> None:
    @get("/")
    async def handler() -> None:
        raise OwnMessageException("item")

    assert get_error_responses(handler).keys() == {"410"}


def test_same_exception_is_documented_once() -> None:
    @get("/", raises=[NotFoundException, PermissionDeniedException])
    async def handler(name: FromQuery[str]) -> None:
        if name == "a":
            raise NotFoundException("a")
        if name == "b":
            raise HTTPException(status_code=409)
        raise HTTPException("b", status_code=409)

    responses = get_error_responses(handler)

    assert responses.keys() == {"400", "403", "404", "409"}
    assert "oneOf" not in get_schema(responses["404"])
    assert "oneOf" not in get_schema(responses["409"])


def test_responses_take_precedence() -> None:
    @get("/", responses={404: ResponseSpec(None, description="Custom")})
    async def handler() -> None:
        raise NotFoundException

    assert get_error_responses(handler)["404"]["description"] == "Custom"


def test_controller_with_unindented_string() -> None:
    class MyController(Controller):
        @get("/", sync_to_thread=False)
        def handler(self) -> None:
            query = """
SELECT 1
"""
            raise NotFoundException(query)

    assert get_error_responses(MyController).keys() == {"404"}


def sync_guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
    raise NotAuthorizedException


class CallableGuard:
    async def __call__(self, connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        raise NotAuthorizedException


def create_guard(exception: type[HTTPException]) -> Callable[[ASGIConnection, BaseRouteHandler], None]:
    def closure_guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        raise exception

    return closure_guard


def parametrized_guard(connection: ASGIConnection, handler: BaseRouteHandler, *, role: str) -> None:
    raise NotAuthorizedException(role)


@functools.wraps(sync_guard)
def wrapping_guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
    sync_guard(connection, handler)


async def noop_guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None: ...


@functools.wraps(noop_guard)
async def raising_wrapper_guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
    raise NotAuthorizedException


class GuardDecorator:
    def __init__(self, fn: Any) -> None:
        functools.update_wrapper(self, fn)

    async def __call__(self, connection: ASGIConnection, handler: BaseRouteHandler) -> None: ...


def wrap(fn: Any) -> Any:
    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> None:
        await fn(*args, **kwargs)

    return wrapper


class DecoratedCallGuard:
    @wrap
    async def __call__(self, connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        raise NotAuthorizedException


@pytest.mark.parametrize(
    "guard_",
    [
        sync_guard,
        CallableGuard(),
        create_guard(NotAuthorizedException),
        functools.partial(parametrized_guard, role="admin"),
        wrapping_guard,
        raising_wrapper_guard,
        GuardDecorator(sync_guard),
        DecoratedCallGuard(),
    ],
)
def test_guards(guard_: Any) -> None:
    @get("/")
    async def handler() -> None: ...

    assert get_error_responses(handler, guards=[guard_]).keys() == {"401"}


def test_guard_without_source() -> None:
    namespace: dict[str, Any] = {}
    exec("async def dynamic_guard(connection, handler): raise ValueError", namespace)

    @get("/", guards=[namespace["dynamic_guard"]])
    async def handler() -> None:
        raise NotFoundException

    assert get_error_responses(handler).keys() == {"404"}


def test_guard_with_source_that_does_not_tokenize() -> None:
    def named(name: str, guard: Any) -> Any:
        return guard

    # fmt: off
    dynamic_guard = named("""
    Allows everyone""", lambda connection, handler: None)
    # fmt: on

    @get("/", guards=[dynamic_guard])
    async def handler() -> None:
        raise NotFoundException

    assert get_error_responses(handler).keys() == {"404"}


def test_dependencies() -> None:
    class WithoutInit: ...

    async def session() -> int:
        raise ServiceUnavailableException

    class Service:
        def __init__(self, session: NamedDependency[int]) -> None:
            raise NotFoundException

    async def unused() -> int:
        raise OutOfStockException

    async def user() -> str:
        raise PermissionDeniedException

    @guard()
    async def user_guard(user: NamedDependency[str]) -> None:
        raise NotAuthorizedException

    @get("/", guards=[user_guard])
    async def handler(
        service: NamedDependency[Service],
        without_init: NamedDependency[WithoutInit],
        not_provided: NamedDependency[int] = 1,
    ) -> None: ...

    responses = get_error_responses(
        handler,
        dependencies={
            "session": Provider(session, key="session"),
            "service": Provider(Service, key="service"),
            "without_init": Provider(WithoutInit, key="without_init"),
            "unused": Provider(unused, key="unused", scope="request"),
            "user": Provider(user, key="user"),
        },
    )

    assert responses.keys() == {"401", "403", "404", "503"}
