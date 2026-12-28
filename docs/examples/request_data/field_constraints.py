from typing import Annotated

import msgspec

from litestar import Litestar, post
from litestar.params import JSONBody


class User(msgspec.Struct):
    name: Annotated[str, msgspec.Meta(min_length=3)]
    age: Annotated[int, msgspec.Meta(ge=18)]


@post(path="/")
async def create_user(data: JSONBody[User]) -> User:
    return data


app = Litestar(route_handlers=[create_user])
