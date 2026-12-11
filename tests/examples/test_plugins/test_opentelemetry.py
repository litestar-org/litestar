from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from litestar.status_codes import HTTP_200_OK
from litestar.testing import TestClient


def test_using_console_exporter_example() -> None:
    from docs.examples.plugins.opentelemetry.using_console_exporter import app, tracer_provider

    exporter = InMemorySpanExporter()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == HTTP_200_OK
    assert response.json() == {"hello": "world"}

    server_spans = [span for span in exporter.get_finished_spans() if span.kind is SpanKind.SERVER]
    assert len(server_spans) == 1
    assert server_spans[0].resource.attributes["service.name"] == "litestar-example"
