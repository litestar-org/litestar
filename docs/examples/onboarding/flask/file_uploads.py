from litestar import Litestar, post
from litestar.datastructures import UploadFile
from litestar.params import MultipartBody


@post("/upload")
async def upload(data: MultipartBody[UploadFile]) -> dict[str, str | None]:
    return {"filename": data.filename}


app = Litestar(route_handlers=[upload])
