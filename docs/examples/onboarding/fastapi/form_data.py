from litestar import Litestar, post
from litestar.params import URLEncodedBody


@post("/login")
async def login(data: URLEncodedBody[dict[str, str]]) -> dict[str, str]:
    return {"user": data["username"]}


app = Litestar(route_handlers=[login])
