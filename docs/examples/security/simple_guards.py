from litestar import Litestar, get
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException
from litestar.handlers import BaseRouteHandler


def secret_token_guard(
    connection: ASGIConnection,
    route_handler: BaseRouteHandler,
) -> None:
    if connection.headers.get("Secret-Header") != route_handler.opt["secret"]:
        raise NotAuthorizedException()


@get(
    "/secret",
    guards=[secret_token_guard],
    opt={"secret": "super-secret"},
)
async def secret_endpoint() -> str:
    return "secret"


app = Litestar([secret_endpoint])
