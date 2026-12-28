from pydantic import BaseModel

from litestar import Litestar, post
from litestar.params import MultipartBody
from litestar.plugins.pydantic import PydanticUploadFile


class Document(BaseModel):
    title: str
    file: PydanticUploadFile


@post(path="/")
async def create_document(data: MultipartBody[Document]) -> str:
    return f"{data.title}: {(await data.file.read()).decode()}"


app = Litestar(route_handlers=[create_document])
