from typing import Annotated

from litestar import Litestar, Router, get
from litestar.params import FromQuery, QueryParameter


@get("/items")
async def list_items(limit: FromQuery[int]) -> int:
    return limit


@get("/users")
async def list_users(page_size: Annotated[int, QueryParameter(name="limit")]) -> int:
    return page_size


@get("/reports")
async def list_reports(limit: Annotated[int, QueryParameter(le=10)]) -> int:
    return limit


router = Router(
    path="/",
    route_handlers=[list_items, list_users, list_reports],
    parameters=[
        QueryParameter(name="limit", annotation=int, ge=1, le=100),
    ],
)

app = Litestar(route_handlers=[router])
