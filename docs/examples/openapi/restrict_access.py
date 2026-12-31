from typing import Any

from litestar import Litestar, Router
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException
from litestar.handlers import BaseRouteHandler
from litestar.openapi.config import OpenAPIConfig


def docs_guard(connection: ASGIConnection[Any, Any, Any, Any], _: BaseRouteHandler) -> None:
    if connection.cookies.get("docs-token") != "super-secret":
        raise NotAuthorizedException()


app = Litestar(
    openapi_config=OpenAPIConfig(
        title="My API",
        version="0.1.0",
        openapi_router=Router(path="/schema", route_handlers=[], guards=[docs_guard], include_in_schema=False),
    ),
)
