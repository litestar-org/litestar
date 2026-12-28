from litestar import Litestar, get
from litestar.di import TypeDependency


class Settings:
    def __init__(self, greeting: str) -> None:
        self.greeting = greeting


class Greeter:
    def __init__(self, settings: TypeDependency[Settings]) -> None:
        self.settings = settings

    def greet(self, name: str) -> str:
        return f"{self.settings.greeting}, {name}!"


async def load_settings() -> Settings:
    return Settings(greeting="Hello")


@get("/")
async def index(greeter: TypeDependency[Greeter]) -> str:
    return greeter.greet("Litestar")


app = Litestar(
    route_handlers=[index],
    dependencies={Settings: load_settings, Greeter: Greeter},
)
