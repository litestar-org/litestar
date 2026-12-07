from __future__ import annotations

import asyncio
from collections.abc import Callable

from litestar.channels import Subscriber


async def get_from_stream(subscriber: Subscriber, count: int) -> list[bytes]:
    async def getter() -> list[bytes]:
        items = []
        async for item in subscriber.iter_events():
            items.append(item)
            if len(items) == count:
                break
        return items

    return await asyncio.wait_for(getter(), timeout=1)


async def wait_until(condition: Callable[[], bool], timeout: float = 5) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition() and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.001)
