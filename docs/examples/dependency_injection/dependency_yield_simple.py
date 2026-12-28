from collections.abc import Generator

from litestar import Litestar, get
from litestar.di import NamedDependency

CONNECTION = {"open": False}


def generator_function() -> Generator[dict[str, bool], None, None]:
    """Set connection to open and close it after the handler returns."""
    CONNECTION["open"] = True
    yield CONNECTION
    CONNECTION["open"] = False


@get("/", dependencies={"conn": generator_function})
async def index(conn: NamedDependency[dict[str, bool]]) -> dict[str, bool]:
    """Return the current connection state."""
    return conn


app = Litestar(route_handlers=[index])
