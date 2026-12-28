from litestar import Litestar, post
from litestar.datastructures import UploadFile
from litestar.params import MultipartBody


@post("/upload/")
async def upload_file(data: MultipartBody[list[UploadFile]]) -> dict[str, list[str | None]]:
    return {"file_names": [file.filename for file in data]}


app = Litestar(route_handlers=[upload_file])
