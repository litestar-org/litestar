from litestar import Litestar, WebSocket, websocket_listener


@websocket_listener("/")
async def handler(data: str, socket: WebSocket) -> str | None:
    if data == "goodbye":
        await socket.close()
        return None

    return data


app = Litestar([handler])
