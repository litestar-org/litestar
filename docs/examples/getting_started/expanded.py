from dataclasses import dataclass, field
from uuid import UUID, uuid4

from litestar import Controller, Litestar, delete, get, post
from litestar.exceptions import NotFoundException
from litestar.params import FromPath, JSONBody


@dataclass
class User:
    first_name: str
    last_name: str
    id: UUID = field(default_factory=uuid4)


USERS: dict[UUID, User] = {}


class UserController(Controller):
    path = "/users"

    @post()
    async def create_user(self, data: JSONBody[User]) -> User:
        USERS[data.id] = data
        return data

    @get()
    async def list_users(self) -> list[User]:
        return list(USERS.values())

    @get("/{user_id:uuid}")
    async def get_user(self, user_id: FromPath[UUID]) -> User:
        if user_id not in USERS:
            raise NotFoundException(f"User {user_id} not found")
        return USERS[user_id]

    @delete("/{user_id:uuid}")
    async def delete_user(self, user_id: FromPath[UUID]) -> None:
        USERS.pop(user_id, None)


app = Litestar([UserController])
