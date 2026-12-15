import asyncio
import types
from collections.abc import Callable, Generator
from typing import Any

import pytest

from litestar import get
from litestar.testing import create_test_client


class CustomAwaitable:
    def __await__(self) -> Generator[Any, None, dict[str, str]]:
        return self._result().__await__()

    async def _result(self) -> dict[str, str]:
        return {"kind": "custom"}


class AwaitableDict(dict):
    def __await__(self) -> Generator[Any, None, dict[str, str]]:
        return _coroutine().__await__()


class KeyErrorOnMissingAttribute(dict):
    __getattr__ = dict.__getitem__


async def _coroutine() -> dict[str, str]:
    return {"kind": "coroutine"}


@types.coroutine
def _generator_based_coroutine() -> Generator[Any, None, dict[str, str]]:
    yield
    return {"kind": "generator-based"}


def _future() -> asyncio.Future[dict[str, str]]:
    future: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()
    future.set_result({"kind": "future"})
    return future


@pytest.mark.parametrize(
    "factory, expected",
    [
        (CustomAwaitable, {"kind": "custom"}),
        (_coroutine, {"kind": "coroutine"}),
        (_generator_based_coroutine, {"kind": "generator-based"}),
        (_future, {"kind": "future"}),
        (AwaitableDict, {"kind": "coroutine"}),
        (lambda: KeyErrorOnMissingAttribute(key="value"), {"key": "value"}),
        (lambda: {"key": "value"}, {"key": "value"}),
        (lambda: [1, 2], [1, 2]),
        (lambda: None, None),
    ],
)
def test_return_value_awaited_only_when_awaitable(factory: Callable[[], Any], expected: Any) -> None:
    @get("/", sync_to_thread=False)
    def handler() -> Any:
        return factory()

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.json() == expected
