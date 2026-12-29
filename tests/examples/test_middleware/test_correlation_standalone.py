from uuid import UUID

from docs.examples.middleware.correlation_standalone import app

from litestar.testing import TestClient


def test_correlation_standalone_example() -> None:
    """Verify the standalone correlation middleware example echoes and generates IDs."""
    with TestClient(app=app) as client:
        forwarded = client.get("/", headers={"x-request-id": "example-id"})
        assert forwarded.status_code == 200
        assert forwarded.json() == {"correlation_id": "example-id"}
        assert forwarded.headers["x-request-id"] == "example-id"

        generated = client.get("/")
        assert generated.status_code == 200
        correlation_id = generated.json()["correlation_id"]
        assert UUID(correlation_id)
        assert generated.headers["x-request-id"] == correlation_id
