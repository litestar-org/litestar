from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import pytest

from litestar.channels.backends.psycopg import PsycoPgChannelsBackend


class _ConcurrentConnection:
    def __init__(self) -> None:
        self.active_operations = 0
        self.max_active_operations = 0

    async def execute(self, *args: Any, **kwargs: Any) -> None:
        self.active_operations += 1
        self.max_active_operations = max(self.max_active_operations, self.active_operations)
        await asyncio.sleep(0)
        self.active_operations -= 1

    async def commit(self) -> None:
        return None


class _FailingConnection(_ConcurrentConnection):
    def notifies(self, *, timeout: float | None = None, stop_after: int | None = None) -> _FailingNotifications:
        return _FailingNotifications()


class _FailingNotifications:
    def __aiter__(self) -> _FailingNotifications:
        return self

    async def __anext__(self) -> Any:
        raise RuntimeError("listener failed")


class _PollingConnection(_ConcurrentConnection):
    def __init__(self, fail_after_passes: int | None = None) -> None:
        super().__init__()
        self.passes = 0
        self.fail_after_passes = fail_after_passes

    async def notifies(self, *, timeout: float | None = None, stop_after: int | None = None) -> Any:
        self.passes += 1
        await asyncio.sleep(0.05)
        if self.passes == self.fail_after_passes:
            raise RuntimeError("listener failed")
        for notification in list[Any]():
            yield notification


@dataclass
class _Notification:
    channel: str
    payload: str


async def test_subscription_mutations_are_serialized() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _ConcurrentConnection()
    backend._listener_conn = connection  # type: ignore[assignment]

    await asyncio.gather(backend.subscribe(["one"]), backend.subscribe(["two"]))

    assert connection.max_active_operations == 1


async def test_stream_events_propagates_listener_failures() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    backend._listener_conn = _FailingConnection()  # type: ignore[assignment]
    backend._start_listener()

    with pytest.raises(RuntimeError, match="listener failed"):
        await anext(backend.stream_events())


async def test_stream_events_filters_queued_events_after_unsubscribe() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    backend._subscribed_channels.add("retained")
    backend._event_queue.put_nowait(("removed", b"old"))
    backend._event_queue.put_nowait(("retained", b"new"))

    assert await anext(backend.stream_events()) == ("retained", b"new")


async def test_listener_applies_concurrent_subscription_changes_together() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()

    await asyncio.gather(*(backend.subscribe([f"channel_{i}"]) for i in range(20)))
    passes_to_subscribe = connection.passes
    await asyncio.gather(*(backend.unsubscribe([f"channel_{i}"]) for i in range(10)))
    await backend._stop_listener()

    assert passes_to_subscribe <= 2
    assert connection.passes <= 4
    assert connection.max_active_operations == 1
    assert backend._subscribed_channels == {f"channel_{i}" for i in range(10, 20)}


async def test_listener_failure_is_raised_by_pending_subscription_changes() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    backend._listener_conn = _PollingConnection(fail_after_passes=1)  # type: ignore[assignment]
    backend._start_listener()

    with pytest.raises(RuntimeError, match="listener failed"):
        await backend.subscribe(["one"])

    assert backend._subscribed_channels == set()


async def test_listener_survives_subscription_change_cancelled_while_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    execute_started = asyncio.Event()
    finish_execute = asyncio.Event()

    async def execute(*args: Any, **kwargs: Any) -> None:
        execute_started.set()
        await finish_execute.wait()

    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    monkeypatch.setattr(connection, "execute", execute)

    cancelled = asyncio.create_task(backend.subscribe(["cancelled"]))
    kept = asyncio.create_task(backend.subscribe(["kept"]))
    await execute_started.wait()
    cancelled.cancel()
    finish_execute.set()
    await kept
    await backend._stop_listener()

    assert "kept" in backend._subscribed_channels
    assert backend._event_queue.empty()


async def test_cancelled_listener_fails_pending_subscription_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("litestar.channels.backends.psycopg._STOP_LISTENER_TIMEOUT", 0.01)
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    execute_started = asyncio.Event()

    async def execute(*args: Any, **kwargs: Any) -> None:
        execute_started.set()
        await asyncio.Event().wait()

    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    monkeypatch.setattr(connection, "execute", execute)

    applying = asyncio.create_task(backend.subscribe(["one"]))
    queued = asyncio.create_task(backend.subscribe(["two"]))
    await execute_started.wait()
    await backend._stop_listener()

    for change in (applying, queued):
        with pytest.raises(RuntimeError, match="The listener stopped"):
            await asyncio.wait_for(change, timeout=1)


async def test_subscription_change_restarts_failed_listener() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection(fail_after_passes=1)
    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    with pytest.raises(RuntimeError, match="listener failed"):
        await anext(backend.stream_events())

    await backend.subscribe(["one"])
    await backend.subscribe(["two"])
    await backend._stop_listener()

    assert backend._subscribed_channels == {"one", "two"}
    assert connection.passes > 1


async def test_subscription_change_without_effect_does_not_restart_failed_listener() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection(fail_after_passes=1)
    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    with pytest.raises(RuntimeError, match="listener failed"):
        await anext(backend.stream_events())

    await backend.unsubscribe(["one"])

    assert connection.passes == 1
    assert backend._event_queue.empty()


async def test_stopping_listener_applies_subscription_change_requested_during_last_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    execute_started = asyncio.Event()
    finish_execute = asyncio.Event()

    async def execute(*args: Any, **kwargs: Any) -> None:
        execute_started.set()
        await finish_execute.wait()

    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    monkeypatch.setattr(connection, "execute", execute)

    first = asyncio.create_task(backend.subscribe(["one"]))
    await execute_started.wait()
    second = asyncio.create_task(backend.subscribe(["two"]))
    await asyncio.sleep(0)
    stop = asyncio.create_task(backend._stop_listener())
    await asyncio.sleep(0)
    finish_execute.set()
    await asyncio.gather(first, second, stop)

    assert backend._subscribed_channels == {"one", "two"}


async def test_subscription_change_without_effect_does_not_wait_for_listener() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    await backend.subscribe(["one"])
    passes = connection.passes

    await backend.subscribe(["one"])
    await backend.unsubscribe(["two"])

    assert connection.passes == passes
    await backend._stop_listener()


async def test_listener_survives_failed_subscription_change(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    execute = connection.execute

    async def failing_execute(query: Any, *args: Any, **kwargs: Any) -> None:
        if "bad" in query.as_string():
            raise ValueError("cannot listen")
        await execute(query, *args, **kwargs)

    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    monkeypatch.setattr(connection, "execute", failing_execute)

    results = await asyncio.gather(backend.subscribe(["bad"]), backend.subscribe(["good"]), return_exceptions=True)
    await backend._stop_listener()
    await backend._stop_listener()

    assert isinstance(results[0], ValueError)
    assert results[1] is None
    assert backend._subscribed_channels == {"good"}
    assert backend._event_queue.empty()


async def test_listener_survives_failed_subscription_change_cancelled_while_applied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    connection = _PollingConnection()
    execute_started = asyncio.Event()
    fail_execute = asyncio.Event()

    async def execute(*args: Any, **kwargs: Any) -> None:
        execute_started.set()
        await fail_execute.wait()
        raise ValueError("cannot listen")

    backend._listener_conn = connection  # type: ignore[assignment]
    backend._start_listener()
    monkeypatch.setattr(connection, "execute", execute)

    cancelled = asyncio.create_task(backend.subscribe(["cancelled"]))
    await execute_started.wait()
    cancelled.cancel()
    fail_execute.set()
    await backend._stop_listener()

    assert cancelled.cancelled()
    assert backend._subscribed_channels == set()
    assert backend._event_queue.empty()


async def test_listener_failure_ignores_cancelled_subscription_changes() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    backend._listener_conn = _PollingConnection(fail_after_passes=1)  # type: ignore[assignment]
    backend._start_listener()

    cancelled = asyncio.create_task(backend.subscribe(["cancelled"]))
    failed = asyncio.create_task(backend.subscribe(["failed"]))
    await asyncio.sleep(0)
    cancelled.cancel()

    with pytest.raises(RuntimeError, match="listener failed"):
        await failed
    assert cancelled.cancelled()
    assert backend._subscribed_channels == set()


async def test_listener_skips_cancelled_subscription_changes() -> None:
    backend = PsycoPgChannelsBackend("postgresql://unused")
    backend._listener_conn = _PollingConnection()  # type: ignore[assignment]
    backend._start_listener()

    cancelled = asyncio.create_task(backend.subscribe(["cancelled"]))
    await asyncio.sleep(0)
    cancelled.cancel()
    await backend.subscribe(["kept"])
    await backend._stop_listener()

    assert backend._subscribed_channels == {"kept"}
