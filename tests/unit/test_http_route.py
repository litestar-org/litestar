from litestar import delete, route
from litestar.routes import HTTPRoute


def test_route_handlers_lists_multi_method_handler_once() -> None:
    @route("/", http_method=["GET", "POST", "PUT"])
    async def multi() -> None:
        pass

    @delete("/")
    async def remove() -> None:
        pass

    http_route = HTTPRoute(path="/", route_handlers=[multi, remove])

    assert http_route.route_handlers == (multi, remove)
