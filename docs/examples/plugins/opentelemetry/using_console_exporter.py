from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

from litestar import Litestar, get
from litestar.plugins.opentelemetry import OpenTelemetryConfig, OpenTelemetryPlugin

tracer_provider = TracerProvider(resource=Resource.create({"service.name": "litestar-example"}))
tracer_provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))


@get("/")
async def index() -> dict[str, str]:
    return {"hello": "world"}


app = Litestar(
    route_handlers=[index],
    plugins=[OpenTelemetryPlugin(OpenTelemetryConfig(tracer_provider=tracer_provider))],
)
