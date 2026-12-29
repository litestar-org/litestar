from litestar import Litestar, get
from litestar.handlers import HTTPRouteHandler
from litestar.openapi import OpenAPIConfig
from litestar.openapi.spec import Components, Operation, SecurityScheme
from litestar.plugins import OpenAPIDocumentPlugin


class BearerJWTDocumentPlugin(OpenAPIDocumentPlugin):
    """Contribute a ``BearerJWT`` security scheme and require it on every operation."""

    def get_openapi_components(self) -> Components:
        return Components(
            security_schemes={
                "BearerJWT": SecurityScheme(type="http", scheme="bearer", bearer_format="JWT"),
            },
        )

    def get_openapi_operation(self, route_handler: HTTPRouteHandler, http_method: str, path: str) -> Operation:
        return Operation(security=[{"BearerJWT": []}])


@get("/items", sync_to_thread=False)
def list_items() -> list[str]:
    return []


app = Litestar(
    route_handlers=[list_items],
    plugins=[BearerJWTDocumentPlugin()],
    openapi_config=OpenAPIConfig(title="My API", version="1.0.0"),
)
