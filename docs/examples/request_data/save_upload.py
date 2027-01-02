import shutil
from pathlib import Path
from uuid import uuid4

from litestar import Litestar, post
from litestar.datastructures import UploadFile
from litestar.params import MultipartBody

UPLOAD_DIR = Path("uploads")


@post(path="/", sync_to_thread=True)
def save_upload(data: MultipartBody[UploadFile]) -> dict[str, str]:
    UPLOAD_DIR.mkdir(exist_ok=True)
    name = uuid4().hex
    with (UPLOAD_DIR / name).open("wb") as target:
        shutil.copyfileobj(data.file, target)

    return {"name": name}


app = Litestar(route_handlers=[save_upload])
