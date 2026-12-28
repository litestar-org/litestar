from docs.examples.websockets.custom_websocket import app as custom_websocket_class_app
from docs.examples.websockets.stream_and_receive_listener import app as app_stream_and_receive_listener
from docs.examples.websockets.stream_and_receive_raw import app as app_stream_and_receive_raw

from litestar.testing import AsyncTestClient
from litestar.testing.client.sync_client import TestClient


def test_custom_websocket_class():
    with TestClient(app=custom_websocket_class_app) as client, client.websocket_connect("/") as ws:
        ws.send({"data": "I should not be in response"})
        data = ws.receive()
        assert data["text"] == "Fixed response"


async def test_websocket_listener() -> None:
    """Test the websocket listener."""
    async with AsyncTestClient(app_stream_and_receive_listener) as client:
        async with await client.websocket_connect("/") as ws:
            await ws.send_text("Hello")
            data_1 = await ws.receive_text()
            data_2 = await ws.receive_text()
            assert sorted([data_1, data_2]) == sorted(["Hello", "ping"])


async def test_websocket_handler():
    async with AsyncTestClient(app_stream_and_receive_raw) as client:
        async with await client.websocket_connect("/") as ws:
            echo_data = {"data": "I should be in response"}
            await ws.send_json(echo_data)
            assert await ws.receive_json(timeout=0.5) == {"handle_receive": "start"}
            assert await ws.receive_json(timeout=0.5) == echo_data
            assert await ws.receive_text(timeout=0.5) == "ping"


def test_receive_dto() -> None:
    from docs.examples.websockets.receive_dto import app

    with TestClient(app=app) as client, client.websocket_connect("/") as ws:
        ws.send_json({"text": "Hello"})
        assert ws.receive_text() == "Hello"
