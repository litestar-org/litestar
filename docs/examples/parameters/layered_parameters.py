from typing import Annotated, Union

from litestar import Controller, Litestar, Router, get
from litestar.params import (
    CookieParameter,
    FromPath,
    FromQuery,
    HeaderParameter,
    QueryParameter,
)


class MyController(Controller):
    path = "/controller"
    parameters = [
        QueryParameter(name="controller_param", annotation=int, lt=100),
    ]

    @get("/{path_param:int}", sync_to_thread=False)
    def my_handler(
        self,
        path_param: FromPath[int],
        local_param: FromQuery[str],
        router_param: Annotated[str, HeaderParameter(name="MyHeader")],
        controller_param: Annotated[int, QueryParameter(lt=50)],
    ) -> dict[str, Union[str, int]]:
        return {
            "path_param": path_param,
            "local_param": local_param,
            "router_param": router_param,
            "controller_param": controller_param,
        }


router = Router(
    path="/router",
    route_handlers=[MyController],
    parameters=[
        HeaderParameter(name="MyHeader", annotation=str, pattern="^[a-zA-Z]+$"),
    ],
)

app = Litestar(
    route_handlers=[router],
    parameters=[
        CookieParameter(name="special-cookie", annotation=str, required=False),
    ],
)
