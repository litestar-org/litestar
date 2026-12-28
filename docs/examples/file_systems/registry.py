import fsspec

from litestar import Litestar, get
from litestar.file_system import FileSystemRegistry
from litestar.params import FromPath
from litestar.response import File


@get("/{file_name:str}")
async def file_handler(file_name: FromPath[str]) -> File:
    return File(file_name, file_system="assets")


def create_app(assets_fs: fsspec.AbstractFileSystem) -> Litestar:
    return Litestar(
        [file_handler],
        plugins=[FileSystemRegistry({"assets": assets_fs})],
    )
