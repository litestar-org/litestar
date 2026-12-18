from litestar import Litestar, post
from litestar.datastructures import UploadFile
from litestar.params import MultipartBody


class TextFile(UploadFile):
    async def read_text(self) -> str:
        return (await self.read()).decode()


@post(path="/")
async def handle_file_upload(data: MultipartBody[TextFile]) -> str:
    return await data.read_text()


app = Litestar(route_handlers=[handle_file_upload], upload_file_class=TextFile)
