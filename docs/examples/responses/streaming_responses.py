from asyncio import sleep
from collections.abc import AsyncGenerator
from datetime import datetime

from litestar import Litestar, get
from litestar.response import Stream
from litestar.serialization import encode_json


async def my_generator() -> AsyncGenerator[bytes, None]:
    while True:
        await sleep(0.01)
        yield encode_json({"current_time": datetime.now()}) + b"\n"


@get(path="/time", sync_to_thread=False)
def stream_time() -> Stream:
    return Stream(my_generator(), media_type="application/x-ndjson")


app = Litestar(route_handlers=[stream_time])
