from collections.abc import Callable
from typing import Any

from litestar import Litestar, get
from litestar.di import NamedDependency
from litestar.testing import TestClient, create_test_client


class UserService:
    async def get_name(self) -> str:
        return "name from the database"


class FakeUserService(UserService):
    async def get_name(self) -> str:
        return "fake name"


async def provide_user_service() -> UserService:
    return UserService()


async def provide_fake_user_service() -> UserService:
    return FakeUserService()


@get("/user")
async def get_user(user_service: NamedDependency[UserService]) -> str:
    return await user_service.get_name()


def create_app(user_service_provider: Callable[..., Any] = provide_user_service) -> Litestar:
    return Litestar([get_user], dependencies={"user_service": user_service_provider})


def test_app() -> None:
    with TestClient(create_app(user_service_provider=provide_fake_user_service)) as client:
        assert client.get("/user").text == "fake name"


def test_single_handler() -> None:
    with create_test_client([get_user], dependencies={"user_service": provide_fake_user_service}) as client:
        assert client.get("/user").text == "fake name"
