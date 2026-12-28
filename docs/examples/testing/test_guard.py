import pytest

from litestar import get
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException
from litestar.handlers import BaseRouteHandler
from litestar.testing import RequestFactory


def secret_token_guard(connection: ASGIConnection, route_handler: BaseRouteHandler) -> None:
    if connection.headers.get("Secret-Header") != route_handler.opt["secret"]:
        raise NotAuthorizedException()


@get("/secret", guards=[secret_token_guard], opt={"secret": "super-secret"})
async def secret_endpoint() -> None: ...


def test_secret_token_guard_failure_scenario() -> None:
    request = RequestFactory().get("/")
    with pytest.raises(NotAuthorizedException):
        secret_token_guard(request, secret_endpoint)


def test_secret_token_guard_success_scenario() -> None:
    request = RequestFactory().get("/", headers={"Secret-Header": "super-secret"})
    secret_token_guard(request, secret_endpoint)
