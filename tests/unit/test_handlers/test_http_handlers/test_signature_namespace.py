from __future__ import annotations

from typing import Any

import pytest

from litestar import Controller, Router, delete, get, patch, post, put
from litestar.params import FromQuery
from litestar.testing import create_test_client
from litestar.types import HTTPHandlerDecorator


@pytest.mark.parametrize(
    ("method", "decorator"),
    [
        ("GET", get),
        ("PUT", put),
        ("POST", post),
        ("PATCH", patch),
        ("DELETE", delete),
    ],
)
def test_websocket_signature_namespace(method: str, decorator: HTTPHandlerDecorator) -> None:
    class MyController(Controller):
        path = "/"
        signature_namespace = {"c": float}

        @decorator(path="/", signature_namespace={"d": list[str], "dict": dict}, status_code=200)
        async def simple_handler(
            self,
            a: FromQuery[a],  # type:ignore[name-defined]  # noqa: F821
            b: FromQuery[b],  # type:ignore[name-defined]  # noqa: F821
            c: FromQuery[c],  # type:ignore[name-defined]  # noqa: F821
            d: FromQuery[d],  # type:ignore[name-defined]  # noqa: F821
        ) -> dict[str, Any]:
            return {"a": a, "b": b, "c": c, "d": d}

    router = Router("/", route_handlers=[MyController], signature_namespace={"b": str})

    with create_test_client(route_handlers=[router], signature_namespace={"a": int}) as client:
        response = client.request(method=method, url="/?a=1&b=two&c=3.0&d=d")
        assert response.json() == {"a": 1, "b": "two", "c": 3.0, "d": ["d"]}


def test_signature_namespace_merge_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITESTAR_WARN_SIGNATURE_NAMESPACE_OVERRIDE", "0")

    class MyController(Controller):
        path = "/controller"
        signature_namespace = {"Alias": bool}

        @get("/handler", signature_namespace={"Alias": int})
        async def handler_with_namespace(self, value: FromQuery[Alias]) -> str:  # type:ignore[name-defined]  # noqa: F821
            return type(value).__name__

        @get("/")
        async def handler(self, value: FromQuery[Alias]) -> str:  # type:ignore[name-defined]  # noqa: F821
            return type(value).__name__

    @get("/")
    async def router_handler(value: FromQuery[Alias]) -> str:  # type:ignore[name-defined]  # noqa: F821
        return type(value).__name__

    router = Router("/router", route_handlers=[MyController, router_handler], signature_namespace={"Alias": float})

    with create_test_client([router], signature_namespace={"Alias": str}) as client:
        assert client.get("/router/controller/handler?value=1").text == "int"
        assert client.get("/router/controller?value=1").text == "bool"
        assert client.get("/router?value=1").text == "float"
