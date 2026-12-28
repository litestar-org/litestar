from pathlib import Path

from litestar import Litestar
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.plugins import SwaggerRenderPlugin
from litestar.static_files import create_static_files_router

# contains the files of https://www.npmjs.com/package/swagger-ui-dist
SWAGGER_UI_DIRECTORY = Path("swagger-ui-dist")

app = Litestar(
    route_handlers=[
        create_static_files_router(path="/swagger-ui", directories=[SWAGGER_UI_DIRECTORY], include_in_schema=False)
    ],
    openapi_config=OpenAPIConfig(
        title="Litestar Example",
        version="0.0.1",
        render_plugins=[
            SwaggerRenderPlugin(
                js_url="/swagger-ui/swagger-ui-bundle.js",
                css_url="/swagger-ui/swagger-ui.css",
                standalone_preset_js_url="/swagger-ui/swagger-ui-standalone-preset.js",
                favicon='<link rel="icon" href="/swagger-ui/favicon-32x32.png">',
            )
        ],
    ),
)
