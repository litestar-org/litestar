import dataclasses
from typing import Annotated

from litestar import Litestar, get
from litestar.di import TypeDependency
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.params import HeaderParameter
from litestar.security.guards import guard


@dataclasses.dataclass
class User:
    name: str
    is_admin: bool


class UserRepository:
    def __init__(self) -> None:
        self._users = {
            "alice-token": User(name="alice", is_admin=True),
            "bob-token": User(name="bob", is_admin=False),
        }

    def get_by_token(self, token: str) -> User | None:
        return self._users.get(token)

    def list_names(self) -> list[str]:
        return sorted(user.name for user in self._users.values())


@guard()
async def admin_guard(
    token: Annotated[str, HeaderParameter(name="X-API-Token")],
    users: TypeDependency[UserRepository],
) -> None:
    user = users.get_by_token(token)
    if user is None:
        raise NotAuthorizedException()
    if not user.is_admin:
        raise PermissionDeniedException()


@get("/users", guards=[admin_guard])
async def list_users(users: TypeDependency[UserRepository]) -> list[str]:
    return users.list_names()


app = Litestar([list_users], dependencies={UserRepository: UserRepository})
