import asyncio
from collections.abc import AsyncGenerator
from typing import Any

import pytest

from litestar import Controller, Litestar, Request, Router, get, post, route
from litestar.background_tasks import BackgroundTask
from litestar.di import NamedDependency, Provider
from litestar.exceptions import ClientDisconnect, ImproperlyConfiguredException
from litestar.middleware import ASGIMiddleware
from litestar.params import JSONBody
from litestar.response import Stream
from litestar.testing import create_test_client
from litestar.types import ASGIApp, Message, Receive, Scope, Send


@pytest.fixture(autouse=True)
def short_listen_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("litestar.handlers.http_handlers._disconnect.LISTEN_DELAY", 0.01)


class Client:
    """A server-like ``receive`` that records concurrent callers."""

    def __init__(self, *messages: dict[str, Any]) -> None:
        self.messages = list(messages)
        self.gone = asyncio.Event()
        self.receiving = False
        self.conflict = False
        self.sent: list[Any] = []

    @property
    def status(self) -> int:
        return int(self.sent[0]["status"])

    async def receive(self) -> Any:
        self.conflict |= self.receiving
        self.receiving = True
        try:
            if self.messages:
                return self.messages.pop(0)
            await self.gone.wait()
            return {"type": "http.disconnect"}
        finally:
            self.receiving = False

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body"):
            self.gone.set()

    async def request(self, app: Litestar, *args: Any, **kwargs: Any) -> None:
        async with app.lifespan():
            await self.call(app, *args, **kwargs)

    async def call(
        self,
        app: Litestar,
        method: str = "GET",
        http_version: str = "1.1",
        headers: Any = (),
        leave_after: Any = None,
        path: str = "/",
    ) -> None:
        scope: Any = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": http_version,
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": list(headers),
            "client": None,
            "server": None,
        }
        if leave_after is not None:
            asyncio.get_running_loop().call_later(leave_after, self.gone.set)
        async with asyncio.timeout(3):
            await app(scope, self.receive, self.send)
        assert not self.receiving
        assert not self.conflict


EMPTY = {"type": "http.request", "body": b"", "more_body": False}
BODY = {"type": "http.request", "body": b"{}", "more_body": False}
LENGTH = [(b"content-length", b"2"), (b"content-type", b"application/json")]
CHUNKED = [(b"transfer-encoding", b"chunked"), (b"content-type", b"application/json")]


@pytest.mark.parametrize(
    "method, version, headers",
    [
        ("GET", "1.1", ()),
        ("GET", "2", ()),
        ("HEAD", "2", ()),
        ("POST", "1.1", ()),
        ("POST", "1.1", [(b"content-length", b"0")]),
    ],
)
async def test_cancels_and_cleans_up(method: Any, version: str, headers: Any) -> None:
    events: list[str] = []

    async def dependency() -> AsyncGenerator[int, None]:
        try:
            yield 1
        finally:
            await asyncio.sleep(0.01)
            events.append("dependency closed")

    async def hook(request: Request) -> None:
        events.append("after_response")

    @route(
        "/",
        http_method=method,
        cancel_on_disconnect=True,
        after_response=hook,
        background=BackgroundTask(events.append, "background"),
    )
    async def handler(dep: NamedDependency[int]) -> None:
        try:
            await asyncio.sleep(10)
        finally:
            await asyncio.sleep(0.01)
            events.append("handler closed")

    client = Client(EMPTY)
    await client.request(
        Litestar([handler], dependencies={"dep": dependency}), method, version, headers, leave_after=0.1
    )
    assert events == ["handler closed", "dependency closed"]
    assert client.status == 499


async def test_cancels_dependency_and_cleans_up() -> None:
    events: list[str] = []

    async def session() -> AsyncGenerator[int, None]:
        try:
            yield 1
        finally:
            await asyncio.sleep(0.01)
            events.append("session closed")

    async def result(session: NamedDependency[int]) -> int:
        try:
            await asyncio.sleep(10)
        finally:
            events.append("query cancelled")
        return session

    @get("/", cancel_on_disconnect=True)
    async def handler(result: NamedDependency[int]) -> None:
        events.append("handler")

    client = Client(EMPTY)
    await client.request(Litestar([handler], dependencies={"session": session, "result": result}), leave_after=0.1)
    assert events == ["query cancelled", "session closed"]
    assert client.status == 499


async def test_app_scoped_dependency_is_not_cancelled() -> None:
    events: list[str] = []

    async def shared() -> str:
        events.append("start")
        await asyncio.sleep(0.2)
        events.append("end")
        return "shared"

    @get("/", cancel_on_disconnect=True)
    async def handler(shared: NamedDependency[str]) -> None:
        await asyncio.sleep(10)

    app = Litestar([handler], dependencies=[Provider(shared, key="shared", scope="app")])
    async with app.lifespan():
        for _ in range(2):
            client = Client(EMPTY)
            await client.call(app, leave_after=0.05)
            assert client.status == 499
    assert events == ["start", "end"]


async def test_before_send_and_after_exception_run_on_disconnect() -> None:
    events: list[Any] = []

    async def before_send(message: Message, scope: Scope) -> None:
        events.append(message["type"])

    async def after_exception(exc: Exception, scope: Scope) -> None:
        events.append(type(exc))

    @get("/", cancel_on_disconnect=True)
    async def handler() -> None:
        await asyncio.sleep(10)

    app = Litestar([handler], before_send=[before_send], after_exception=[after_exception])
    await Client(EMPTY).request(app, leave_after=0.05)
    assert events == [ClientDisconnect, "http.response.start", "http.response.body"]


@pytest.mark.parametrize("duration", [0, 0.1])
async def test_completes(duration: float) -> None:
    events: list[str] = []

    async def background() -> None:
        await asyncio.sleep(0.01)
        events.append("background")

    async def hook(request: Request) -> None:
        await asyncio.sleep(0.01)
        events.append("after_response")

    @get("/", cancel_on_disconnect=True, after_response=hook, background=BackgroundTask(background))
    async def handler() -> str:
        await asyncio.sleep(duration)
        return "done"

    client = Client(EMPTY, EMPTY)
    await client.request(Litestar([handler]))
    assert client.sent[1]["body"] == b"done"
    assert events == ["background", "after_response"]


async def test_is_off_by_default() -> None:
    async def dependency() -> int:
        return 1

    @get("/without")
    async def without_dependency() -> None:
        await asyncio.sleep(0.1)

    @get("/with")
    async def with_dependency(dep: NamedDependency[int]) -> None:
        await asyncio.sleep(0.1)

    app = Litestar([without_dependency, with_dependency], dependencies={"dep": dependency})
    for path in ("/without", "/with"):
        client = Client(EMPTY)
        await client.request(app, leave_after=0.02, path=path)
        assert client.status == 200


async def test_cancels_after_data_was_read() -> None:
    @post("/", cancel_on_disconnect=True)
    async def handler(data: JSONBody[dict[str, Any]]) -> None:
        await asyncio.sleep(10)

    client = Client(BODY)
    await client.request(Litestar([handler]), "POST", headers=LENGTH, leave_after=0.1)
    assert client.status == 499


async def test_cancels_after_middleware_read_body() -> None:
    class BodyMiddleware(ASGIMiddleware):
        async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
            await Request[Any, Any, Any](scope, receive, send).body()
            await next_app(scope, receive, send)

    @post("/", cancel_on_disconnect=True, middleware=[BodyMiddleware()])
    async def handler() -> None:
        await asyncio.sleep(10)

    client = Client(BODY)
    await client.request(Litestar([handler]), "POST", headers=LENGTH, leave_after=0.1)
    assert client.status == 499


async def test_cancels_after_stream_was_read() -> None:
    @post("/", cancel_on_disconnect=True)
    async def handler(request: Request) -> None:
        async for _ in request.stream():
            pass
        await asyncio.sleep(10)

    client = Client(BODY)
    await client.request(Litestar([handler]), "POST", headers=LENGTH, leave_after=0.1)
    assert client.status == 499


async def test_cancels_after_empty_form_was_read() -> None:
    @get("/", cancel_on_disconnect=True)
    async def handler(request: Request) -> None:
        await request.form()
        await asyncio.sleep(10)

    client = Client(EMPTY)
    await client.request(Litestar([handler]), leave_after=0.1)
    assert client.status == 499


@pytest.mark.parametrize("version, headers", [("1.1", LENGTH), ("1.1", CHUNKED), ("2", ())])
async def test_does_not_take_body_from_handler(version: str, headers: Any) -> None:
    bodies: list[bytes] = []

    @post("/", cancel_on_disconnect=True)
    async def handler(request: Request) -> None:
        await asyncio.sleep(0.1)
        assert client.messages
        bodies.append(await request.body())
        await asyncio.sleep(10)

    client = Client(BODY)
    await client.request(Litestar([handler]), "POST", version, headers, leave_after=0.2)
    assert bodies == [b"{}"]
    assert client.status == 499


async def test_read_body_is_kept() -> None:
    bodies: list[bytes] = []

    @post("/", cancel_on_disconnect=True)
    async def handler(request: Request, data: JSONBody[dict[str, Any]]) -> None:
        await asyncio.sleep(0.1)
        bodies.append(await request.body())

    await Client(BODY).request(Litestar([handler]), "POST", headers=LENGTH)
    assert bodies == [b"{}"]


async def test_unannounced_body_is_kept() -> None:
    bodies: list[bytes] = []

    @get("/", cancel_on_disconnect=True)
    async def handler(request: Request) -> None:
        await asyncio.sleep(0.1)
        bodies.append(await request.body())
        await asyncio.sleep(10)

    client = Client({**BODY, "body": b"{", "more_body": True}, {**BODY, "body": b"}"})
    await client.request(Litestar([handler]), http_version="2", leave_after=0.2)
    assert bodies == [b"{}"]
    assert client.status == 499


async def test_disconnect_before_empty_body_was_received() -> None:
    @get("/", cancel_on_disconnect=True)
    async def handler() -> None:
        await asyncio.sleep(10)

    client = Client()
    await client.request(Litestar([handler]), leave_after=0)
    assert client.status == 499


@pytest.mark.parametrize("duration", [0, 0.1])
async def test_stream_response_is_the_only_receiver(duration: float) -> None:
    async def stream() -> AsyncGenerator[bytes, None]:
        await asyncio.sleep(0.05)
        yield b"done"

    @get("/", cancel_on_disconnect=True)
    async def handler() -> Stream:
        await asyncio.sleep(duration)
        return Stream(stream())

    client = Client(EMPTY)
    await client.request(Litestar([handler]))
    assert b"done" in [message.get("body") for message in client.sent]


async def test_empty_body_can_be_read_by_another_request_instance() -> None:
    bodies: list[bytes] = []

    async def before_send(message: Message, scope: Scope) -> None:
        bodies.append(await Request[Any, Any, Any](scope, client.receive).body())

    @get("/", cancel_on_disconnect=True)
    async def handler() -> None:
        await asyncio.sleep(0.1)

    client = Client(EMPTY)
    await client.request(Litestar([handler], before_send=[before_send]))
    assert bodies == [b"", b""]


async def test_empty_body_can_be_read_while_listening() -> None:
    @get("/", cancel_on_disconnect=True)
    async def handler(request: Request) -> bytes:
        await asyncio.sleep(0.1)
        return await request.body() + b"done"

    client = Client(EMPTY)
    await client.request(Litestar([handler]))
    assert b"done" in client.sent[1]["body"]


async def test_outer_cancellation_wins_over_disconnect() -> None:
    @get("/", cancel_on_disconnect=True)
    async def handler() -> None:
        try:
            await asyncio.sleep(1)
        except asyncio.CancelledError:
            task.cancel()
            raise

    client = Client(EMPTY)
    task = asyncio.create_task(client.request(Litestar([handler]), leave_after=0.1))
    with pytest.raises(asyncio.CancelledError):
        await task


def test_handler_timeout_error_is_not_a_disconnect() -> None:
    @get("/", cancel_on_disconnect=True)
    async def handler() -> None:
        raise TimeoutError("own")

    with create_test_client(handler, debug=True) as client:
        assert "own" in client.get("/").text


@pytest.mark.parametrize("sync_to_thread", [True, False])
def test_sync_handler_raises(sync_to_thread: bool) -> None:
    def handler() -> None: ...

    with pytest.raises(ImproperlyConfiguredException, match="cancel_on_disconnect"):
        get("/", cancel_on_disconnect=True, sync_to_thread=sync_to_thread)(handler)


def test_layers() -> None:
    @get("/inherit")
    async def inherit() -> None: ...

    @get("/override", cancel_on_disconnect=False)
    async def override() -> None: ...

    @get("/sync", sync_to_thread=False)
    def sync() -> None: ...

    @get("/thread", sync_to_thread=True)
    def thread() -> None: ...

    class On(Controller):
        path = "/on"
        cancel_on_disconnect = True

        @get("/")
        async def handler(self) -> None: ...

    def resolve(app: Litestar) -> dict[str, bool]:
        return {
            route.path: handler.cancel_on_disconnect
            for route in app.routes
            for handler in route.route_handlers  # type: ignore[union-attr]
            if "GET" in handler.http_methods
        }

    handlers: Any = [inherit, override, sync, thread]
    expected = {"/inherit": True, "/override": False, "/sync": False, "/thread": False}
    assert resolve(Litestar(handlers, cancel_on_disconnect=True, openapi_config=None)) == expected
    router = Router("/", route_handlers=handlers, cancel_on_disconnect=True)
    assert resolve(Litestar([router], openapi_config=None)) == expected
    router = Router("/", route_handlers=handlers)
    assert resolve(Litestar([router], cancel_on_disconnect=True, openapi_config=None)) == expected
    router = Router("/", route_handlers=[inherit, On], cancel_on_disconnect=False)
    assert resolve(Litestar([router], cancel_on_disconnect=True, openapi_config=None)) == {
        "/inherit": False,
        "/on": True,
    }
    assert resolve(Litestar([inherit], openapi_config=None)) == {"/inherit": False}


async def test_cancels_after_middleware_parsed_form() -> None:
    class FormMiddleware(ASGIMiddleware):
        async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
            assert await Request[Any, Any, Any](scope, receive, send).form()
            await next_app(scope, receive, send)

    @post("/", cancel_on_disconnect=True, middleware=[FormMiddleware()])
    async def handler() -> None:
        await asyncio.sleep(10)

    body = b'--x\r\nContent-Disposition: form-data; name="a"\r\n\r\n1\r\n--x--\r\n'
    client = Client({"type": "http.request", "body": body, "more_body": False})
    headers = [(b"content-type", b"multipart/form-data; boundary=x"), (b"content-length", str(len(body)).encode())]
    await client.request(Litestar([handler]), "POST", headers=headers, leave_after=0.1)
    assert client.status == 499


@pytest.mark.parametrize("cancel_on_disconnect", [True, False])
async def test_disconnect_while_reading_body(cancel_on_disconnect: bool) -> None:
    class BodyMiddleware(ASGIMiddleware):
        async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
            await Request[Any, Any, Any](scope, receive, send).body()

    @post("/data", cancel_on_disconnect=cancel_on_disconnect)
    async def with_data(data: JSONBody[dict[str, Any]]) -> None: ...

    @post("/request", cancel_on_disconnect=cancel_on_disconnect)
    async def with_request(request: Request) -> None:
        await request.body()

    @post("/middleware", cancel_on_disconnect=cancel_on_disconnect, middleware=[BodyMiddleware()])
    async def with_middleware() -> None: ...

    app = Litestar([with_data, with_request, with_middleware])
    for path in ("/data", "/request", "/middleware"):
        client = Client({**BODY, "more_body": True})
        await client.request(app, "POST", headers=LENGTH, leave_after=0.05, path=path)
        assert client.status == 499
