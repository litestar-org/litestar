import dataclasses
from os import environ
from typing import Any

from litestar import Litestar, Request, get
from litestar.connection import ASGIConnection
from litestar.security.jwt import JWTAuth, Token


@dataclasses.dataclass
class User:
    id: str


async def retrieve_user_handler(token: Token, connection: ASGIConnection) -> User:
    return User(id=token.sub)


jwt_auth = JWTAuth[User](
    token_secret=environ["JWT_SECRET"],
    retrieve_user_handler=retrieve_user_handler,
    accepted_audiences=["https://api.testserver.local"],
    accepted_issuers=["https://auth.testserver.local"],
)


@get("/", sync_to_thread=False)
def handler(request: Request[User, Token, Any]) -> dict[str, Any]:
    return {"id": request.user.id}


app = Litestar([handler], on_app_init=[jwt_auth.on_app_init])
