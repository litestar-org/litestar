import pytest

from litestar import Litestar, Response, Router, get, post
from litestar.connection import ASGIConnection
from litestar.handlers import BaseRouteHandler, HTTPRouteHandler
from litestar.middleware import ASGIMiddleware
from litestar.status_codes import HTTP_204_NO_CONTENT
from litestar.testing import TestClient, create_test_client
from litestar.types import ASGIApp, Message, Receive, Scope, Send


@pytest.mark.xfail(reason="broken behaviour that never really worked")
def test_option_handler_inherits_layer_config() -> None:
    # Currently broken. The reason this cannot work reliably is that when auto-creating
    # OPTIONS handlers, we *assume* that it should inherit the configuration of
    # path-adjacent route handlers, e.g. if a route handler is defined on '/', and
    # registered on a router with the path '/one', it would receive the configuration
    # from that router. However, since it is possible to have multiple handlers per
    # path, which can also be registered with different routers, we would still only
    # create one 'OPTIONS' handler for each path, even if multiple routers exist with
    # handlers for that path. In this case, it is unclear which configuration the
    # 'OPTIONS' handler should receive
    @get("/")
    def handler() -> None:
        return None

    router = Router(path="/router", route_handlers=[handler], response_headers={"router": "router"})

    with create_test_client(route_handlers=[handler, router], response_headers={"app": "app"}) as client:
        res = client.options("/")
        assert res.headers.get("app") == "app"
        assert res.headers.get("router") == "router"


def test_option_handler_has_path_of_its_route_under_app_path() -> None:
    @get("/members")
    def handler() -> None:
        return None

    app = Litestar([Router(path="/orgs", route_handlers=[handler])], path="/api")

    assert app.route_handler_method_map["/api/orgs/members"]["OPTIONS"].paths == {"/api/orgs/members"}


def test_option_handler_merges_app_config_per_path() -> None:
    guard_calls: list[str] = []

    def app_guard(connection: ASGIConnection, _: BaseRouteHandler) -> None:
        guard_calls.append(connection.url.path)

    class AppMiddleware(ASGIMiddleware):
        async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
            async def send_wrapper(message: Message) -> None:
                if message["type"] == "http.response.start":
                    message["headers"] = [*message["headers"], (b"x-app-middleware", b"1")]
                await send(message)

            await next_app(scope, receive, send_wrapper)

    @get("/one")
    def one() -> None:
        return None

    @post("/two")
    def two() -> None:
        return None

    app = Litestar(
        [Router(path="/router", route_handlers=[one, two])],
        guards=[app_guard],
        middleware=[AppMiddleware()],
        opt={"app": True},
    )

    one_options = app.route_handler_method_map["/router/one"]["OPTIONS"]
    two_options = app.route_handler_method_map["/router/two"]["OPTIONS"]
    assert isinstance(one_options, HTTPRouteHandler)
    assert isinstance(two_options, HTTPRouteHandler)
    assert one_options is not two_options
    assert one_options.paths == {"/router/one"}
    assert two_options.paths == {"/router/two"}
    assert one_options.http_methods == two_options.http_methods == {"OPTIONS"}
    assert one_options.opt["app"] is True

    with TestClient(app) as client:
        res = client.options("/router/one")
        assert res.status_code == HTTP_204_NO_CONTENT
        assert res.headers["allow"] == "GET, OPTIONS"
        assert res.headers["x-app-middleware"] == "1"

        res = client.options("/router/two")
        assert res.status_code == HTTP_204_NO_CONTENT
        assert res.headers["allow"] == "OPTIONS, POST"

    assert guard_calls == ["/router/one", "/router/two"]


def test_option_handler_signature_ignores_app_signature_namespace() -> None:
    @get("/")
    def handler() -> None:
        return None

    app = Litestar([handler], signature_namespace={"Response": dict})
    options_handler = app.route_handler_method_map["/"]["OPTIONS"]

    assert options_handler.parsed_fn_signature.return_type.annotation is Response

    with TestClient(app) as client:
        assert client.options("/").status_code == HTTP_204_NO_CONTENT
