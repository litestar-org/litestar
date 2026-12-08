# pyright: reportUnnecessaryTypeIgnoreComment=false
import threading
from collections.abc import AsyncGenerator
from typing import Annotated, Any

import pytest

from litestar import Controller, Litestar, Request, Router, WebSocket, asgi, get, post, websocket
from litestar.connection import ASGIConnection
from litestar.datastructures import Headers
from litestar.di import NamedDependency, Provider
from litestar.di.exceptions import DIRegistrationError, MissingProviderError
from litestar.exceptions import (
    ImproperlyConfiguredException,
    LitestarDeprecationWarning,
    NotAuthorizedException,
    ValidationException,
    WebSocketDisconnect,
)
from litestar.handlers import BaseRouteHandler, HTTPRouteHandler, WebsocketRouteHandler
from litestar.params import (
    FromHeader,
    FromQuery,
    HeaderParameter,
    JSONBody,
    QueryParameter,
    QueryParams,
    RawBody,
    RequestCookies,
)
from litestar.security.guards import ComposableGuard, guard
from litestar.testing import TestClient
from litestar.types import Empty, Receive, Scope, Send
from litestar.types import Scope as ScopeType
from litestar.utils.scope.state import ScopeState


def test_guard_takes_request_parameter() -> None:
    received: list[str] = []

    @guard()
    async def check(key: FromHeader[str]) -> None:
        received.append(key)

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/", headers={"key": "secret"}).text == "ok"

    assert received == ["secret"]


def test_guard_takes_connection_by_type() -> None:
    received: list[object] = []

    @guard()
    async def check(connection: ASGIConnection) -> None:
        received.append(connection)

    @guard(sync_to_thread=False)
    def sync_check(request: Request) -> None:
        received.append(request)

    @get("/", guards=[check, sync_check])
    async def handler(request: Request) -> str:
        received.append(request)
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/").text == "ok"

    assert len(received) == 3
    assert received[0] is received[1] is received[2]


def test_guard_without_parameters() -> None:
    calls: list[str] = []

    @guard()
    async def check() -> None:
        calls.append("check")

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/").text == "ok"

    assert calls == ["check"]


async def test_decorated_guard_takes_dependencies_as_arguments() -> None:
    received: list[str] = []

    @guard()
    async def check(user: NamedDependency[str]) -> None:
        received.append(user)

    await check(user="alice")

    assert received == ["alice"]


@pytest.mark.parametrize("url", [pytest.param("/?limit=notanint", id="invalid"), pytest.param("/", id="missing")])
def test_guard_request_parameter_is_validated_before_guards_run(url: str) -> None:
    calls: list[str] = []

    async def first(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        calls.append("first")

    @guard()
    async def second(limit: FromQuery[int]) -> None:
        calls.append("second")

    @get("/", guards=[first, second])
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        response = client.get(url)

    assert response.status_code == 401
    assert response.json() == {"status_code": 401, "detail": "Unauthorized"}
    assert calls == []


def test_guard_request_parameter_error_is_caused_by_validation_error() -> None:
    causes: list[BaseException | None] = []

    async def record_cause(exc: Exception, scope: Scope) -> None:
        causes.append(exc.__cause__)

    @guard()
    async def check(limit: FromQuery[int]) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], after_exception=[record_cause], openapi_config=None)) as client:
        assert client.get("/?limit=notanint").status_code == 401

    [cause] = causes
    assert isinstance(cause, ValidationException)
    assert cause.detail == "Validation failed for GET /?limit=notanint"
    assert cause.extra == [{"message": "Expected `int`, got `str`", "key": "limit", "source": "query"}]


def test_invalid_request_parameter_of_guard_dependency_is_unauthorized() -> None:
    async def provide_user(token: FromHeader[int]) -> int:
        return token

    @guard()
    async def check(user: NamedDependency[int]) -> None:
        return None

    @get("/", guards=[check], dependencies={"user": provide_user})
    async def handler(user: NamedDependency[int], token: FromHeader[int]) -> int:
        return user

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/", headers={"token": "1"}).text == "1"
        response = client.get("/", headers={"token": "one"})

    assert response.status_code == 401
    assert response.json() == {"status_code": 401, "detail": "Unauthorized"}


def test_guard_raises_before_request_parameters_of_handler_are_validated() -> None:
    @guard()
    async def check(key: FromHeader[str]) -> None:
        raise NotAuthorizedException("wrong key")

    @post("/", guards=[check])
    async def handler(limit: FromQuery[int], data: JSONBody[dict[str, int]]) -> int:
        return limit

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        response = client.post(
            "/?limit=notanint", headers={"key": "wrong", "content-type": "application/json"}, content=b"{not json"
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "wrong key"


def test_guard_and_handler_take_same_provider_value() -> None:
    produced: list[object] = []
    received: list[object] = []

    async def provide_user() -> object:
        produced.append(user := object())
        return user

    @guard()
    async def check(user: NamedDependency[object]) -> None:
        received.append(user)

    @get("/", guards=[check], dependencies={"user": provide_user})
    async def handler(user: NamedDependency[object]) -> str:
        received.append(user)
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/").text == "ok"

    assert len(produced) == 1
    assert received == [produced[0], produced[0]]


def test_provider_takes_request_parameter_validated_after_guards() -> None:
    events: list[str] = []

    async def provide_page(limit: FromQuery[int]) -> int:
        events.append("page")
        return limit

    @guard()
    async def check() -> None:
        events.append("guard")

    async def before_request(request: Request) -> None:
        events.append("before_request")

    @get("/", guards=[check], dependencies={"page": provide_page}, before_request=before_request)
    async def handler(page: NamedDependency[int]) -> str:
        return str(page)

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/?limit=5").text == "5"
        assert events == ["guard", "before_request", "page"]

        events.clear()
        response = client.get("/?limit=notanint")

    assert response.status_code == 400
    assert response.json()["extra"] == [{"message": "Expected `int`, got `str`", "key": "limit", "source": "query"}]
    assert events == ["guard", "before_request"]


@pytest.mark.parametrize("layer", ["app", "router", "controller", "handler"])
def test_guard_of_layer_takes_provider_value(layer: str) -> None:
    received: list[str] = []

    async def provide_user() -> str:
        return "alice"

    @guard()
    async def check(user: NamedDependency[str]) -> None:
        received.append(user)

    class MyController(Controller):
        guards = [check] if layer == "controller" else []

        @get("/", guards=[check] if layer == "handler" else [])
        async def handler(self) -> str:
            return "ok"

    router = Router("/", route_handlers=[MyController], guards=[check] if layer == "router" else [])
    app = Litestar(
        [router], guards=[check] if layer == "app" else [], dependencies={"user": provide_user}, openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/").text == "ok"

    assert received == ["alice"]


def test_guard_of_app_takes_provider_value_on_generated_options_handler() -> None:
    received: list[str] = []

    async def provide_user() -> str:
        return "alice"

    @guard()
    async def check(user: NamedDependency[str]) -> None:
        received.append(user)

    @get("/")
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], guards=[check], dependencies={"user": provide_user})) as client:
        assert client.options("/").status_code == 204

    assert received == ["alice"]


def test_guard_dependency_is_cleaned_up_with_exception_of_guard() -> None:
    events: list[str] = []

    async def provide_session() -> AsyncGenerator[str, None]:
        try:
            yield "session"
        except NotAuthorizedException:
            events.append("exception")
            raise
        finally:
            events.append("cleanup")

    @guard()
    async def check(session: NamedDependency[str]) -> None:
        raise NotAuthorizedException

    @get("/", guards=[check], dependencies={"session": provide_session})
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/").status_code == 401

    assert events == ["exception", "cleanup"]


def test_sync_guard_with_sync_to_thread_false_runs_on_event_loop() -> None:
    threads: list[threading.Thread] = []

    async def provide_user() -> str:
        threads.append(threading.current_thread())
        return "alice"

    @guard(sync_to_thread=False)
    def check(user: NamedDependency[str]) -> None:
        threads.append(threading.current_thread())

    @get("/", guards=[check], dependencies={"user": provide_user})
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/").text == "ok"

    assert threads[0] is threads[1]


def test_sync_guard_without_sync_to_thread_raises() -> None:
    def check(connection: ASGIConnection) -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException, match="Missing 'sync_to_thread' on synchronous callable"):
        guard()(check)


def test_async_guard_with_sync_to_thread_raises() -> None:
    async def check(connection: ASGIConnection) -> None:
        return None

    with pytest.raises(
        ImproperlyConfiguredException, match="sync_to_thread=True has no effect on .* not a synchronous callable$"
    ):
        guard(sync_to_thread=True)(check)


async def check_with_default(connection: ASGIConnection, role: str = "admin") -> None:
    return None


async def check_with_any(connection: ASGIConnection, role: Any) -> None:
    return None


async def check_with_variadic(connection: ASGIConnection, *role: Any) -> None:
    return None


@pytest.mark.parametrize("fn", [check_with_default, check_with_any, check_with_variadic])
def test_guard_parameter_without_declaration_raises(fn: Any) -> None:
    @get("/", guards=[ComposableGuard(fn)])
    async def handler() -> str:
        return "ok"

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([handler], openapi_config=None)

    assert exc_info.value.detail == (
        f"[paths='/', handler='handler', guard='{fn.__name__}'] Missing declaration for parameter 'role'"
    )


async def check_without_annotation(connection, handler) -> None:  # type: ignore[no-untyped-def]
    return None


async def check_with_undefined_name(connection: "NotDefined") -> None:  # type: ignore[name-defined]  # noqa: F821
    return None


@pytest.mark.parametrize(
    ("fn", "reason"),
    [
        pytest.param(check_without_annotation, "'connection' does not have a type annotation", id="no annotation"),
        pytest.param(check_with_undefined_name, "NameError", id="undefined name"),
    ],
)
def test_guard_signature_that_cannot_be_read_raises(fn: Any, reason: str) -> None:
    @get("/", guards=[ComposableGuard(fn)])
    async def handler() -> str:
        return "ok"

    with pytest.raises(
        DIRegistrationError,
        match=rf"^\[paths='/', handler='handler'\] Cannot inspect the signature of {fn.__name__} .*{reason}",
    ):
        Litestar([handler], openapi_config=None)


def test_guard_of_layer_is_read_once() -> None:
    # tests a performance optimisation: a guard's callable is read once, not once per handler the guard runs for
    @guard()
    async def check(connection: ASGIConnection) -> None:
        return None

    @get("/one")
    async def one() -> str:
        return "ok"

    @get("/two")
    async def two() -> str:
        return "ok"

    handlers = Litestar([one, two], guards=[check], openapi_config=None).route_handler_method_map

    one_target = handlers["/one"]["GET"]._guard_injection_targets[check]
    two_target = handlers["/two"]["GET"]._guard_injection_targets[check]
    assert one_target is two_target is check.injection_target


def test_guard_binds_layer_parameter_of_one_of_two_routers() -> None:
    @guard()
    async def check(key: Annotated[str, HeaderParameter(name="X-API-Key")]) -> None:
        return None

    @get("/")
    async def handler() -> str:
        return "ok"

    constrained = Router(
        "/constrained",
        route_handlers=[handler],
        parameters=[HeaderParameter(name="X-API-Key", annotation=str, min_length=8)],
    )
    app = Litestar([constrained, Router("/plain", route_handlers=[handler])], guards=[check], openapi_config=None)
    with TestClient(app) as client:
        assert client.get("/plain", headers={"X-API-Key": "short"}).text == "ok"
        assert client.get("/constrained", headers={"X-API-Key": "short"}).status_code == 401
        assert client.get("/constrained", headers={"X-API-Key": "long-enough"}).text == "ok"


def test_guards_named_alike_declaring_different_request_parameters() -> None:
    received: list[str] = []

    def require_header(name: str) -> ComposableGuard:
        @guard()
        async def check(value: Annotated[str, HeaderParameter(name=name)]) -> None:
            received.append(value)

        return check

    @get("/", guards=[require_header("X-One"), require_header("X-Two")])
    async def handler() -> str:
        return "ok"

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        assert client.get("/", headers={"X-One": "1", "X-Two": "2"}).text == "ok"
        assert client.get("/", headers={"X-One": "1"}).status_code == 401

    assert received == ["1", "2"]


def test_guard_request_parameter_is_documented() -> None:
    @guard()
    async def check(key: Annotated[str, HeaderParameter(name="X-API-Key", description="The key")]) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    app = Litestar([handler])

    assert app.openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"] == [
        {
            "name": "X-API-Key",
            "in": "header",
            "schema": {"type": "string", "description": "The key"},
            "description": "The key",
            "required": True,
            "deprecated": False,
        }
    ]


def test_guard_parameter_binds_layer_parameter() -> None:
    @guard()
    async def check(key: Annotated[str, HeaderParameter(name="X-API-Key")]) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    app = Litestar(
        [handler], parameters=[HeaderParameter(name="X-API-Key", annotation=str, min_length=8)], openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/", headers={"X-API-Key": "long-enough"}).text == "ok"
        assert client.get("/", headers={"X-API-Key": "short"}).status_code == 401


def test_guard_parameter_binds_layer_parameter_given_in_mapping() -> None:
    received: list[str] = []

    @guard()
    async def check(key: FromHeader[str]) -> None:
        received.append(key)

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    app = Litestar(
        [handler], parameters={"key": HeaderParameter(name="X-API-Key", annotation=str)}, openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/", headers={"X-API-Key": "secret"}).text == "ok"
        assert client.get("/", headers={"key": "secret"}).status_code == 401

    assert received == ["secret"]


def test_guard_parameter_with_marker_of_its_own_replaces_layer_parameter() -> None:
    @guard()
    async def check(key: Annotated[str, HeaderParameter(name="X-API-Key", max_length=3)]) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    app = Litestar(
        [handler], parameters=[HeaderParameter(name="X-API-Key", annotation=str, min_length=8)], openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/", headers={"X-API-Key": "abc"}).text == "ok"
        assert client.get("/", headers={"X-API-Key": "long-enough"}).status_code == 401


def test_guard_and_handler_declaring_request_parameter_differently_raises() -> None:
    @guard()
    async def check(limit: FromQuery[int]) -> None:
        return None

    @get("/", guards=[check])
    async def handler(limit: FromQuery[str]) -> str:
        return limit

    with pytest.raises(
        ImproperlyConfiguredException,
        match=(
            "parameter 'limit' of handler 'handler' and parameter 'limit' of guard 'check' declare the query "
            "parameter 'limit' differently: type 'str' and type 'int'"
        ),
    ):
        Litestar([handler], openapi_config=None)


def test_guard_dependency_without_provider_raises() -> None:
    @guard()
    async def check(user: NamedDependency[str]) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    with pytest.raises(MissingProviderError, match="has no provider for dependency 'user'"):
        Litestar([handler], openapi_config=None)


async def check_with_body(data: JSONBody[dict[str, int]]) -> None:
    return None


async def check_with_raw_body(body: RawBody) -> None:
    return None


@pytest.mark.parametrize(
    ("fn", "declared"),
    [
        pytest.param(
            check_with_body, "Parameter 'data' of guard 'check_with_body' declares the request body", id="body"
        ),
        pytest.param(
            check_with_raw_body,
            "Parameter 'body' of guard 'check_with_raw_body' declares the raw request body",
            id="raw body",
        ),
    ],
)
def test_guard_declaring_body_raises(fn: Any, declared: str) -> None:
    @post("/", guards=[ComposableGuard(fn)])
    async def handler(data: JSONBody[dict[str, int]]) -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([handler], openapi_config=None)

    assert exc_info.value.detail == f"[paths='/', handler='handler'] {declared}, which a guard does not take"


def test_dependency_of_guard_declaring_body_raises() -> None:
    async def provide_user(data: JSONBody[dict[str, int]]) -> int:
        return data["user"]

    @guard()
    async def check(user: NamedDependency[int]) -> None:
        return None

    @post("/", guards=[check], dependencies={"user": provide_user})
    async def handler(user: NamedDependency[int]) -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([handler], openapi_config=None)

    assert exc_info.value.detail == (
        "[paths='/', handler='handler'] Parameter 'data' of provider 'user' declares the request body, which a "
        "dependency of a guard does not take"
    )


def test_guard_deprecated_request_value_warns() -> None:
    @guard()
    async def check(headers: Headers) -> None:
        return None

    @get("/", guards=[check])
    async def handler() -> str:
        return "ok"

    with pytest.warns(
        LitestarDeprecationWarning,
        match=(
            r"\[paths='/', handler='handler', guard='check'\] Parameter 'headers' declares 'Headers', which is "
            "deprecated. Use 'connection.headers' with 'connection: ASGIConnection' instead"
        ),
    ):
        Litestar([handler], openapi_config=None)


def test_guard_request_parameter_keys_are_those_of_guards_and_their_providers() -> None:
    async def provide_user(token: FromHeader[str]) -> str:
        return token

    @guard()
    async def check(key: FromHeader[str], user: NamedDependency[str]) -> None:
        return None

    @get("/", guards=[check], dependencies={"user": provide_user})
    async def handler(user: NamedDependency[str], offset: FromQuery[int]) -> str:
        return user

    setup = Litestar([handler], openapi_config=None).route_handler_method_map["/"]["GET"]._injection_setup

    assert {definition.key for definition in setup.guard_request_parameters} == {"header:key", "header:token"}
    assert {definition.key for definition in setup.handler_request_parameters} == {"query:offset"}


def test_handlers_clear_handler_context_of_scope_state() -> None:
    # tests a performance optimisation: a handler context kept in the scope state is a reference cycle with
    # its connection
    scopes: list[Scope] = []

    @guard()
    async def check(connection: ASGIConnection) -> None:
        return None

    @get("/", guards=[check])
    async def handler(request: Request) -> str:
        scopes.append(request.scope)
        return "ok"

    @websocket("/ws")
    async def websocket_handler(socket: WebSocket) -> None:
        scopes.append(socket.scope)
        await socket.accept()
        await socket.send_text("ok")
        await socket.close()

    @asgi("/mounted", is_mount=True, guards=[check])
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None:
        scopes.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"mounted", "more_body": False})

    with TestClient(Litestar([handler, websocket_handler, mounted], openapi_config=None)) as client:
        assert client.get("/").text == "ok"
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_text() == "ok"
        assert client.get("/mounted").text == "mounted"

    assert [ScopeState.from_scope(scope).handler_dependency_context for scope in scopes] == [Empty, Empty, Empty]


def test_websocket_guard_takes_dependencies() -> None:
    events: list[str] = []

    async def provide_user(token: FromHeader[str]) -> str:
        events.append("user")
        return token

    @guard()
    async def check(socket: WebSocket, user: NamedDependency[str]) -> None:
        events.append("guard")
        if user != "alice":
            raise NotAuthorizedException

    @websocket("/", guards=[check], dependencies={"user": provide_user})
    async def handler(socket: WebSocket, user: NamedDependency[str]) -> None:
        await socket.accept()
        await socket.send_text(user)
        await socket.close()

    with TestClient(Litestar([handler], openapi_config=None)) as client:
        with client.websocket_connect("/", headers={"token": "alice"}) as ws:
            assert ws.receive_text() == "alice"
        assert events == ["user", "guard"]

        events.clear()
        with (
            pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect)),
            client.websocket_connect("/", headers={"token": "bob"}) as ws,
        ):
            ws.receive_text()

    assert events == ["user", "guard"]


def test_websocket_guard_raises_before_request_parameters_of_handler_are_validated() -> None:
    @guard()
    async def check(socket: WebSocket) -> None:
        raise NotAuthorizedException("wrong key")

    @websocket("/", guards=[check])
    async def handler(socket: WebSocket, limit: FromQuery[int]) -> None:
        await socket.accept()
        await socket.close()

    with (
        TestClient(Litestar([handler], openapi_config=None)) as client,
        pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect, check=lambda exc: exc.detail == "wrong key")),
        client.websocket_connect("/?limit=notanint") as ws,
    ):
        ws.receive_text()


def test_websocket_invalid_guard_request_parameter_is_unauthorized() -> None:
    @guard()
    async def check(limit: FromQuery[int]) -> None:
        return None

    @websocket("/", guards=[check])
    async def handler(socket: WebSocket) -> None:
        await socket.accept()
        await socket.close()

    with (
        TestClient(Litestar([handler], openapi_config=None)) as client,
        pytest.RaisesGroup(pytest.RaisesExc(WebSocketDisconnect, check=lambda exc: exc.detail == "Unauthorized")),
        client.websocket_connect("/?limit=notanint") as ws,
    ):
        ws.receive_text()


def test_asgi_handler_guard_takes_dependencies() -> None:
    events: list[str] = []

    async def provide_user(token: FromHeader[str]) -> AsyncGenerator[str, None]:
        events.append("user")
        try:
            yield token
        finally:
            events.append("cleanup")

    @guard()
    async def check(connection: ASGIConnection, user: NamedDependency[str]) -> None:
        events.append(f"guard {user} {type(connection.route_handler).__name__}")
        if user != "alice":
            raise NotAuthorizedException

    @asgi("/mounted", is_mount=True, guards=[check])
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None:
        events.append("app")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"mounted", "more_body": False})

    with TestClient(Litestar([mounted], dependencies={"user": provide_user}, openapi_config=None)) as client:
        assert client.get("/mounted/sub", headers={"token": "alice"}).text == "mounted"
        assert events == ["user", "guard alice ASGIRouteHandler", "cleanup", "app"]

        events.clear()
        assert client.get("/mounted/sub", headers={"token": "bob"}).status_code == 401
        assert events == ["user", "guard bob ASGIRouteHandler", "cleanup"]

        events.clear()
        response = client.get("/mounted/sub")

    assert response.status_code == 401
    assert response.json() == {"status_code": 401, "detail": "Unauthorized"}
    assert events == []


def test_asgi_handler_guard_takes_provider_value_of_handler() -> None:
    received: list[str] = []

    async def provide_user() -> str:
        return "alice"

    @guard()
    async def check(user: NamedDependency[str]) -> None:
        received.append(user)

    @asgi("/mounted", is_mount=True, guards=[check], dependencies={"user": provide_user})
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"mounted", "more_body": False})

    with TestClient(Litestar([mounted], openapi_config=None)) as client:
        assert client.get("/mounted").text == "mounted"

    assert received == ["alice"]


def test_asgi_handler_guard_validation_error_names_path_inside_mount() -> None:
    causes: list[BaseException | None] = []

    async def record_cause(exc: Exception, scope: Scope) -> None:
        causes.append(exc.__cause__)

    @guard()
    async def check(limit: FromQuery[int]) -> None:
        return None

    @asgi("/mounted", is_mount=True, guards=[check])
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None: ...

    with TestClient(Litestar([mounted], after_exception=[record_cause], openapi_config=None)) as client:
        assert client.get("/mounted/sub?limit=notanint").status_code == 401

    [cause] = causes
    assert isinstance(cause, ValidationException)
    assert cause.detail == "Validation failed for GET /sub/?limit=notanint"


def test_asgi_handler_registry_holds_no_provider_guards_do_not_reach() -> None:
    async def provide_limit(limit: FromQuery[int]) -> int:
        return limit

    async def engine_one() -> str:
        return "one"

    async def engine_two() -> str:
        return "two"

    async def create_session(engine: NamedDependency[str]) -> str:
        return engine

    @asgi("/mounted", is_mount=True)
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"mounted", "more_body": False})

    @get("/one")
    async def one(session: NamedDependency[str]) -> str:
        return session

    router = Router(
        "/sub",
        route_handlers=[mounted],
        dependencies=[
            Provider(engine_two, key="engine", scope="app"),
            # cannot be registered: a request-scoped provider declaring a request parameter
            Provider(provide_limit, key="limit", scope="request"),
        ],
    )
    app = Litestar(
        [one, router],
        dependencies=[
            Provider(create_session, key="session", scope="app"),
            Provider(engine_one, key="engine", scope="app"),
        ],
        di_check_graph_divergence="raise",
        openapi_config=None,
    )

    assert app.route_handler_method_map["/sub/mounted"]["asgi"]._injection_setup.registry.providers.keys() == {
        Litestar,
        ASGIConnection,
        Headers,
        QueryParams,
        RequestCookies,
        ScopeType,
    }


def test_asgi_handler_layer_parameter_is_not_validated() -> None:
    @asgi("/mounted", is_mount=True)
    async def mounted(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"mounted", "more_body": False})

    app = Litestar(
        [mounted],
        parameters=[HeaderParameter(name="X-API-Key", annotation=str), QueryParameter(name="limit")],
        openapi_config=None,
    )
    with TestClient(app) as client:
        assert client.get("/mounted/sub").text == "mounted"
