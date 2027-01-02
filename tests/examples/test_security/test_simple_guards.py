from docs.examples.security.simple_guards import app

from litestar.testing import TestClient


def test_simple_guards() -> None:
    with TestClient(app) as client:
        assert client.get("/admin", headers={"X-API-Token": "alice-token"}).text == "admin"
        assert client.get("/admin", headers={"X-API-Token": "bob-token"}).status_code == 403
        assert client.get("/admin", headers={"X-API-Token": "unknown"}).status_code == 401
        assert client.get("/admin").status_code == 401
