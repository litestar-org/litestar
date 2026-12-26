from pydantic import BaseModel, Field

from litestar import Litestar, get
from litestar.plugins.pydantic import PydanticConfig


class User(BaseModel):
    first_name: str = Field(alias="firstName")
    nickname: str | None = None


@get("/user")
async def get_user() -> User:
    return User(firstName="Ada")


@get("/public/user", plugin_configs=[PydanticConfig(by_alias=True, exclude_none=True)])
async def get_public_user() -> User:
    return User(firstName="Ada")


app = Litestar(route_handlers=[get_user, get_public_user])
