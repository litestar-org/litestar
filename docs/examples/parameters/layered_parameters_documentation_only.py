from litestar import Litestar, Router, get
from litestar.params import HeaderParameter


@get("/")
async def handler() -> str:
    return "ok"


router = Router(
    path="/",
    route_handlers=[handler],
    parameters=[
        HeaderParameter(name="X-API-Version", annotation=str, pattern=r"^\d+\.\d+$", documentation_only=True),
    ],
)

app = Litestar(route_handlers=[router])
