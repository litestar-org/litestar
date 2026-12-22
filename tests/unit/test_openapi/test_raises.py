import functools
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest

from litestar import Controller, Litestar, Request, Response, exceptions, get
from litestar._openapi.raises import DetectedRaise, detect_raises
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
from litestar.params import FromQuery
from litestar.routes import HTTPRoute
from litestar.security.guards import guard
from litestar.status_codes import HTTP_409_CONFLICT


class OutOfStockException(HTTPException):
    status_code = 410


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


class NoHTTPException(Exception): ...


def get_raises(route_handler: Any, **kwargs: Any) -> list[DetectedRaise]:
    route = Litestar([route_handler], openapi_config=None, **kwargs).routes[0]
    assert isinstance(route, HTTPRoute)
    return list(detect_raises(route.route_handler_map["GET"]))


def get_exceptions(route_handler: Any, **kwargs: Any) -> set[tuple[int, str]]:
    return {(raised.status_code, raised.name) for raised in get_raises(route_handler, **kwargs)}


@get("/")
async def multiple_raises_handler(flag: FromQuery[bool] = True) -> None:
    if flag:
        raise NotFoundException("nope")
    try:
        raise OwnMessageException("item")
    except ValueError as exc:
        raise exceptions.PermissionDeniedException(detail="no") from exc


def test_handler() -> None:
    assert get_exceptions(multiple_raises_handler) == {
        (403, "PermissionDeniedException"),
        (404, "NotFoundException"),
        (410, "OwnMessageException"),
    }


def test_status_code_argument() -> None:
    @get("/")
    async def handler(name: FromQuery[str], shadowed_status_code: FromQuery[int]) -> None:
        if name == "literal":
            raise HTTPException("a", status_code=402)
        if name == "constant":
            raise HTTPException(status_code=HTTP_409_CONFLICT)
        if name == "enum":
            raise HTTPException(status_code=HTTPStatus.GONE)
        if name == "default":
            raise HTTPException("a")
        raise HTTPException(status_code=shadowed_status_code)

    assert get_exceptions(handler) == {
        (402, "HTTPException"),
        (409, "HTTPException"),
        (410, "HTTPException"),
        (500, "HTTPException"),
    }


def test_ignores_what_is_no_known_http_exception() -> None:
    error = NotFoundException()
    unpacked: dict[str, Any] = {"status_code": 409}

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
        if name == "unpacked":
            raise NotFoundException(**unpacked)
        if name == "closure":
            shadowed_status_code = len(name)
            raise HTTPException(status_code=shadowed_status_code, extra=[lambda: shadowed_status_code])
        if name == "local":
            raise LocalException
        try:
            raise error
        except NotFoundException:
            raise

    exceptions_ = get_exceptions(handler)

    class UndefinedException(HTTPException): ...

    assert exceptions_ == set()


@get("/")
async def own_message_handler() -> None:
    raise OwnMessageException("item")


class UnindentedStringController(Controller):
    @get("/", sync_to_thread=False)
    def handler(self) -> None:
        query = """
SELECT 1
"""
        raise ServiceUnavailableException(query)


@pytest.mark.parametrize(
    "route_handler, name, source",
    [
        (own_message_handler, "OwnMessageException", 'raise OwnMessageException("item")'),
        (UnindentedStringController, "ServiceUnavailableException", "raise ServiceUnavailableException(query)"),
    ],
)
def test_place(route_handler: Any, name: str, source: str) -> None:
    (raised,) = get_raises(route_handler)

    assert raised.name == name
    assert raised.file == __file__
    assert Path(__file__).read_text().splitlines()[raised.line - 1].strip() == source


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

    assert get_exceptions(handler, guards=[guard_]) == {(401, "NotAuthorizedException")}


def test_guard_without_source() -> None:
    namespace: dict[str, Any] = {}
    exec("async def dynamic_guard(connection, handler): raise ValueError", namespace)

    @get("/", guards=[namespace["dynamic_guard"]])
    async def handler() -> None:
        raise NotFoundException

    assert get_exceptions(handler) == {(404, "NotFoundException")}


@pytest.mark.filterwarnings("error::SyntaxWarning")
@pytest.mark.parametrize("source", ["cdef int number", 'pattern = "\\d"'])
def test_source_that_does_not_compile_cleanly(tmp_path: Path, source: str) -> None:
    file = tmp_path / "source.pyx"
    file.write_text(source)
    namespace: dict[str, Any] = {}
    exec(compile("async def compiled_guard(connection, handler): ...", file, "exec"), namespace)

    @get("/", guards=[namespace["compiled_guard"]])
    async def handler() -> None:
        raise NotFoundException

    assert get_exceptions(handler) == {(404, "NotFoundException")}


def test_request_hooks() -> None:
    def before_request(request: Request) -> None:
        raise NotAuthorizedException

    async def after_request(response: Response) -> Response:
        raise ServiceUnavailableException

    @get("/")
    async def handler() -> None: ...

    assert get_exceptions(handler, before_request=before_request, after_request=after_request) == {
        (401, "NotAuthorizedException"),
        (503, "ServiceUnavailableException"),
    }


def test_ignores_nested_functions() -> None:
    @get("/")
    async def handler() -> None:
        def nested() -> None:
            raise NotFoundException

    assert get_exceptions(handler) == set()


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
        from_lambda: NamedDependency[int],
        not_provided: NamedDependency[int] = 1,
    ) -> None: ...

    exceptions_ = get_exceptions(
        handler,
        dependencies={
            "session": Provider(session, key="session"),
            "service": Provider(Service, key="service"),
            "without_init": Provider(WithoutInit, key="without_init"),
            "from_lambda": Provider(lambda: 1, key="from_lambda", sync_to_thread=False),
            "unused": Provider(unused, key="unused", scope="request"),
            "user": Provider(user, key="user"),
        },
    )

    assert exceptions_ == {
        (401, "NotAuthorizedException"),
        (403, "PermissionDeniedException"),
        (404, "NotFoundException"),
        (503, "ServiceUnavailableException"),
    }


def test_shared_dependency_is_scanned_once() -> None:
    async def user() -> str:
        raise PermissionDeniedException

    @guard()
    async def user_guard(user: NamedDependency[str]) -> None: ...

    @get("/", guards=[user_guard])
    async def handler(user: NamedDependency[str]) -> None: ...

    assert len(get_raises(handler, dependencies={"user": Provider(user, key="user")})) == 1
