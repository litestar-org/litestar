from litestar import Litestar, get
from litestar.params import HeaderParameter


@get("/")
async def handler() -> str:
    return "ok"


app = Litestar(
    route_handlers=[handler],
    parameters=[
        HeaderParameter(name="X-API-Version", annotation=str, pattern=r"^\d+\.\d+$", documentation_only=True),
    ],
)
