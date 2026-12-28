from datetime import UTC, datetime, timedelta

from litestar import Litestar, Request
from litestar.stores.memory import MemoryStore

memory_store = MemoryStore()


async def after_response(request: Request) -> None:
    now = datetime.now(tz=UTC)
    last_cleared = request.app.state.setdefault("store_last_cleared", now)
    if now - last_cleared > timedelta(seconds=30):
        request.app.state["store_last_cleared"] = now
        await memory_store.delete_expired()


app = Litestar(after_response=after_response)
