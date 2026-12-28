from litestar import Litestar, get
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.handlers import BaseRouteHandler

# stands in for the authentication of your application, e.g. a lookup of the user in a database
USER_ROLES = {"alice-token": "admin", "bob-token": "user"}


def role_guard(
    connection: ASGIConnection,
    route_handler: BaseRouteHandler,
) -> None:
    role = USER_ROLES.get(connection.headers.get("X-API-Token", ""))
    if role is None:
        raise NotAuthorizedException()
    if role != route_handler.opt["required_role"]:
        raise PermissionDeniedException()


@get(
    "/admin",
    guards=[role_guard],
    opt={"required_role": "admin"},
)
async def admin_endpoint() -> str:
    return "admin"


app = Litestar([admin_endpoint])
