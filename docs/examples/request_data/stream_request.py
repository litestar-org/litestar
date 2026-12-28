import hashlib

from litestar import Litestar, Request, post


@post(path="/")
async def checksum(request: Request) -> dict[str, str]:
    digest = hashlib.sha256()
    async for chunk in request.stream():
        digest.update(chunk)

    return {"sha256": digest.hexdigest()}


app = Litestar(route_handlers=[checksum])
