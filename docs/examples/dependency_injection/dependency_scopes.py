from collections.abc import AsyncGenerator

from litestar import Litestar, get
from litestar.di import NamedDependency, provide
from litestar.response import Stream


class Connection:
    def __init__(self) -> None:
        self.is_open = True

    async def fetch_rows(self) -> AsyncGenerator[str, None]:
        for number in range(3):
            if not self.is_open:
                raise RuntimeError("The connection is closed")
            yield f"row {number}\n"

    async def close(self) -> None:
        self.is_open = False


@provide(scope="request")
async def connection() -> AsyncGenerator[Connection, None]:
    """Close the connection after the response has been sent."""
    conn = Connection()
    try:
        yield conn
    finally:
        await conn.close()


@get("/rows", dependencies=[connection])
async def stream_rows(connection: NamedDependency[Connection]) -> Stream:
    return Stream(connection.fetch_rows())


app = Litestar(route_handlers=[stream_rows])
