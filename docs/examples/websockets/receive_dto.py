from dataclasses import dataclass

from litestar import Litestar, websocket_listener
from litestar.dto import DataclassDTO


@dataclass
class Message:
    text: str


@websocket_listener("/", dto=DataclassDTO[Message])
async def handler(data: Message) -> str:
    return data.text


app = Litestar([handler])
