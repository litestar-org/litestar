from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pytest

from litestar import Litestar, Request, Response, Router
from litestar.connection import ASGIConnection
from litestar.datastructures import CacheControlHeader
from litestar.exceptions import ValidationException
from litestar.handlers import BaseRouteHandler
from litestar.plugins import ConfigurablePlugin, InitPlugin, PluginConfig
from litestar.routes import HTTPRoute
from litestar.static_files import create_static_files_router
from litestar.status_codes import HTTP_200_OK
from litestar.testing.helpers import create_test_client


class StaticConfigurablePlugin(InitPlugin, ConfigurablePlugin["StaticPluginConfig"]):
    pass


@dataclass(frozen=True)
class StaticPluginConfig(PluginConfig):
    plugin_class = StaticConfigurablePlugin

    value: str


def test_route_reverse() -> None:
    app = Litestar(
        route_handlers=[create_static_files_router(path="/static", directories=["something"], name="static")]
    )

    assert app.route_reverse("static", file_path="foo.py") == "/static/foo.py"


def test_pass_options() -> None:
    def guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
        pass

    def handle(request: Request, exception: Any) -> Response:
        return Response(b"")

    async def after_request(response: Response) -> Response:
        return Response(b"")

    async def after_response(request: Request) -> None:
        pass

    async def before_request(request: Request) -> Any:
        pass

    exception_handlers = {ValidationException: handle}
    opts = {"foo": "bar"}
    cache_control = CacheControlHeader()
    security = [{"foo": ["bar"]}]
    tags = ["static", "random"]
    plugin_config = StaticPluginConfig("static")

    router = create_static_files_router(
        path="/",
        directories=["something"],
        guards=[guard],
        exception_handlers=exception_handlers,  # type: ignore[arg-type]
        opt=opts,
        after_request=after_request,
        after_response=after_response,
        before_request=before_request,
        cache_control=cache_control,
        include_in_schema=False,
        security=security,
        tags=tags,
        plugin_configs=[plugin_config],
    )

    assert router.guards == (guard,)
    assert router.exception_handlers == exception_handlers
    assert router.opt == opts
    assert router.after_request is after_request
    assert router.after_response is after_response
    assert router.before_request is before_request
    assert router.cache_control is cache_control
    assert router.include_in_schema is False
    assert router.security == security
    assert router.tags == tags
    assert router.plugin_configs == (plugin_config,)


def test_custom_router_class() -> None:
    class MyRouter(Router):
        pass

    router = create_static_files_router("/", directories=["some"], router_class=MyRouter)
    assert isinstance(router, MyRouter)


@pytest.mark.parametrize("cache_control", (None, CacheControlHeader(max_age=3600)))
def test_cache_control(tmp_path: Path, cache_control: Optional[CacheControlHeader]) -> None:
    static_dir = tmp_path / "foo"
    static_dir.mkdir()
    static_dir.joinpath("test.txt").write_text("hello")

    router = create_static_files_router("/static", [static_dir], name="static", cache_control=cache_control)

    with create_test_client([router]) as client:
        response = client.get("static/test.txt")

        assert response.status_code == HTTP_200_OK
        if cache_control is not None:
            assert response.headers["cache-control"] == cache_control.to_header()
        else:
            assert "cache-control" not in response.headers


@pytest.mark.parametrize("html_mode", (False, True))
def test_plugin_configs_merged_on_handlers(tmp_path: Path, html_mode: bool) -> None:
    router = create_static_files_router(
        "/static",
        [tmp_path],
        html_mode=html_mode,
        plugin_configs=[StaticPluginConfig("static")],
    )
    app = Litestar(
        [router],
        openapi_config=None,
        plugins=[StaticConfigurablePlugin()],
        plugin_configs=[StaticPluginConfig("app")],
    )

    handlers = {
        handler.name: handler.plugin_configs
        for route in app.routes
        if isinstance(route, HTTPRoute)
        for handler in route.route_handlers
        if handler.name is not None
    }
    expected_names = ("static", "static/head", "static/index") if html_mode else ("static", "static/head")
    assert handlers == {name: (StaticPluginConfig("static"),) for name in expected_names}
