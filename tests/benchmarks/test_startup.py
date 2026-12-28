"""Application startup, OpenAPI generation and routing-trie benchmarks."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any

import pytest
from pytest_codspeed import BenchmarkFixture

from litestar import Controller, Litestar, Request, Response, Router, delete, get, patch, post
from litestar._asgi.utils import get_route_handlers
from litestar._openapi.plugin import OpenAPIPlugin
from litestar.connection import ASGIConnection
from litestar.datastructures import CacheControlHeader, Cookie, ETag, ResponseHeader
from litestar.di import NamedDependency
from litestar.di._route_handler import HandlerInjectionSetup, HandlerInjectionTargets
from litestar.dto import DataclassDTO
from litestar.dto._backend import DTOBackend
from litestar.exceptions import NotFoundException, ValidationException
from litestar.handlers import BaseRouteHandler, HTTPRouteHandler
from litestar.middleware import ASGIMiddleware
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.spec import Components, SecurityScheme
from litestar.params import FromPath, FromQuery, HeaderParameter, JSONBody, QueryParameter
from litestar.types import ASGIApp, Receive, Scope, Send
from litestar.typing import FieldDefinition

pytestmark = pytest.mark.benchmark


def make_handlers(count: int) -> list[HTTPRouteHandler]:
    handlers: list[HTTPRouteHandler] = []
    for index in range(count):

        @get(f"/resource{index}/{{item_id:int}}", name=f"resource_{index}")
        async def handler(item_id: FromPath[int], page: FromQuery[int] = 1) -> dict[str, int]:
            return {"item_id": item_id, "page": page}

        handlers.append(handler)
    return handlers


def openapi_config() -> OpenAPIConfig:
    return OpenAPIConfig(title="bench", version="1.0.0")


class NoopMiddleware(ASGIMiddleware):
    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        await next_app(scope, receive, send)


class CustomRequest(Request[Any, Any, Any]):
    pass


class CustomResponse(Response[Any]):
    pass


async def guard(connection: ASGIConnection, handler: BaseRouteHandler) -> None:
    return None


async def before_request(request: Request[Any, Any, Any]) -> None:
    return None


async def after_request(response: Response[Any]) -> Response[Any]:
    return response


async def after_response(request: Request[Any, Any, Any]) -> None:
    return None


def handle_exception(request: Request[Any, Any, Any], exc: Exception) -> Response[str]:
    return Response(str(exc), status_code=500)


async def provide_settings() -> str:
    return "settings"


async def provide_session(settings: NamedDependency[str]) -> str:
    return settings


async def provide_user(
    session: NamedDependency[str], api_key: Annotated[str, HeaderParameter(name="x-api-key")]
) -> str:
    return api_key


async def provide_service(session: NamedDependency[str], tenant: FromQuery[str]) -> str:
    return tenant


async def provide_repository(service: NamedDependency[str]) -> str:
    return service


def make_controller(name: str) -> type[Controller]:
    class ResourceController(Controller):
        path = f"/{name}"
        dependencies = {"repository": provide_repository}
        guards = [guard]
        opt = {"resource": name}
        tags = [name]

        @get("/")
        async def list_items(
            self, repository: NamedDependency[str], user: NamedDependency[str], page: FromQuery[int] = 1
        ) -> list[dict[str, int]]:
            return [{"page": page}]

        @post("/")
        async def create_item(self, data: JSONBody[dict[str, int]], repository: NamedDependency[str]) -> dict[str, int]:
            return data

        @get("/{item_id:int}")
        async def get_item(
            self, item_id: FromPath[int], repository: NamedDependency[str], user: NamedDependency[str]
        ) -> dict[str, int]:
            return {"item_id": item_id}

        @patch("/{item_id:int}")
        async def update_item(
            self, item_id: FromPath[int], data: JSONBody[dict[str, int]], repository: NamedDependency[str]
        ) -> dict[str, int]:
            return data

        @delete("/{item_id:int}")
        async def delete_item(self, item_id: FromPath[int], repository: NamedDependency[str]) -> None:
            return None

    return ResourceController


def make_api_router(routers: int, controllers: int) -> Router:
    return Router(
        "/api/v1",
        before_request=before_request,
        cache_control=CacheControlHeader(max_age=60),
        dependencies={"session": provide_session, "user": provide_user},
        guards=[guard],
        middleware=[NoopMiddleware()],
        opt={"version": 1},
        parameters=[HeaderParameter(name="x-api-key", annotation=str, min_length=8)],
        request_class=CustomRequest,
        request_max_body_size=1_000_000,
        response_class=CustomResponse,
        response_cookies=[Cookie(key="api-version", value="1")],
        security=[{"apiKey": []}],
        route_handlers=[
            Router(
                f"/domain{router_index}",
                after_request=after_request,
                dependencies={"service": provide_service},
                etag=ETag(value="domain"),
                exception_handlers={ValidationException: handle_exception},
                guards=[guard],
                include_in_schema=True,
                opt={"domain": router_index},
                parameters=[QueryParameter(name="tenant", annotation=str, max_length=32)],
                signature_types=[Decimal],
                tags=[f"domain{router_index}"],
                route_handlers=[
                    make_controller(f"resource{controller_index}") for controller_index in range(controllers)
                ],
            )
            for router_index in range(routers)
        ],
    )


def create_layered_app(api_router: Router) -> Litestar:
    api_key = SecurityScheme(type="apiKey", name="x-api-key", security_scheme_in="header")
    return Litestar(
        route_handlers=[api_router],
        after_response=after_response,
        dependencies={"settings": provide_settings},
        exception_handlers={NotFoundException: handle_exception},
        middleware=[NoopMiddleware()],
        openapi_config=OpenAPIConfig(
            title="bench", version="1.0.0", components=Components(security_schemes={"apiKey": api_key})
        ),
        opt={"app": "bench"},
        parameters=[HeaderParameter(name="x-request-id", annotation=str, required=False)],
        response_headers=[ResponseHeader(name="x-api-version", value="1")],
        type_decoders=[(lambda target_type: target_type is Decimal, lambda target_type, value: Decimal(value))],
        type_encoders={Decimal: str},
    )


def test_import_time(benchmark: BenchmarkFixture) -> None:
    command = [sys.executable, "-c", "from litestar import Litestar; Litestar()"]
    benchmark(lambda: subprocess.run(command, check=True))


def test_app_init_500_routes(benchmark: BenchmarkFixture) -> None:
    handlers = make_handlers(500)
    app = benchmark(lambda: Litestar(route_handlers=handlers, openapi_config=openapi_config()))
    assert len(app.routes) >= 500


def test_app_init_layered_500_handlers(benchmark: BenchmarkFixture) -> None:
    api_router = make_api_router(routers=10, controllers=10)
    app = benchmark(create_layered_app, api_router)
    handlers = [handler for route in app.routes for handler in get_route_handlers(route) if handler.guards]
    assert len(handlers) == 500
    assert all(len(handler.guards) == 3 and len(handler.dependencies) == 5 for handler in handlers)


def test_openapi_schema_500_routes(benchmark: BenchmarkFixture) -> None:
    app = Litestar(route_handlers=make_handlers(500), openapi_config=openapi_config())
    plugin = app.plugins.get(OpenAPIPlugin)

    def build() -> dict[str, Any]:
        plugin.invalidate_schema_cache()
        return plugin.provide_openapi_schema()

    schema = benchmark(build)
    assert len(schema["paths"]) == 500


def test_openapi_schema_layered_500_handlers(benchmark: BenchmarkFixture) -> None:
    app = create_layered_app(make_api_router(routers=10, controllers=10))
    plugin = app.plugins.get(OpenAPIPlugin)

    def build() -> dict[str, Any]:
        plugin.invalidate_schema_cache()
        return plugin.provide_openapi_schema()

    schema = benchmark(build)
    assert len(schema["paths"]) == 200
    operation = schema["paths"]["/api/v1/domain0/resource0"]["get"]
    assert operation["tags"] == ["domain0", "resource0"]
    assert sorted(p["name"] for p in operation["parameters"]) == ["page", "tenant", "x-api-key", "x-request-id"]


def test_handler_injection_setup_create(benchmark: BenchmarkFixture) -> None:
    @get("/")
    async def fn(
        a: FromQuery[int],
        b: FromQuery[str],
        c: FromQuery[float],
        d: FromQuery[bool],
        e: FromQuery[list[int]],
        f: FromQuery[int | None] = None,
        g: FromQuery[str] = "default",
        h: FromQuery[list[str] | None] = None,
    ) -> None:
        return None

    app = Litestar(route_handlers=[fn], openapi_config=None)
    route_handler = app.routes[0].route_handlers[0]  # type: ignore[union-attr]

    def create_setup() -> HandlerInjectionSetup:
        injection_targets = HandlerInjectionTargets(route_handler)
        injection_targets.instrument_function()
        return injection_targets.create_injection_setup(
            app, connection_class=route_handler.request_class, accepts_body=False
        )

    setup = benchmark(create_setup)
    assert isinstance(setup, HandlerInjectionSetup)
    assert len(setup.request_parameter_definitions) == 8


@dataclass
class Address:
    street: str
    city: str


@dataclass
class Person:
    name: str
    email: str
    age: int
    address: Address
    tags: list[str]


def test_dto_backend_create(benchmark: BenchmarkFixture, reset_dto_backends: None) -> None:
    class PersonDTO(DataclassDTO[Person]):
        pass

    field_definition = FieldDefinition.from_annotation(list[Person])

    def create() -> DTOBackend:
        DTOBackend._seen_model_names = set()
        return PersonDTO.create_for_field_definition(field_definition, handler_id="bench")

    backend = benchmark(create)
    assert type(backend) is DTOBackend


def test_routing_trie_lookup_500(benchmark: BenchmarkFixture) -> None:
    app = Litestar(route_handlers=make_handlers(500), openapi_config=None)
    router = app.asgi_router
    paths = ["/resource0/1", "/resource250/42", "/resource499/7"]

    def lookup() -> list[dict[str, Any]]:
        for _ in range(99):
            [router._handle_routing(path=path, method="GET")[3] for path in paths]
        return [router._handle_routing(path=path, method="GET")[3] for path in paths]

    params = benchmark(lookup)
    assert params == [{"item_id": 1}, {"item_id": 42}, {"item_id": 7}]
