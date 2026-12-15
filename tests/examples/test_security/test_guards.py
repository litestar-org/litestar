from docs.examples.security.guards import app

from litestar.testing import TestClient


def test_guards() -> None:
    with TestClient(app) as client:
        response = client.get("/users", headers={"X-API-Token": "alice-token"})
        assert response.status_code == 200
        assert response.json() == ["alice", "bob"]

        assert client.get("/users", headers={"X-API-Token": "bob-token"}).status_code == 403
        assert client.get("/users", headers={"X-API-Token": "unknown"}).status_code == 401
        assert client.get("/users").status_code == 401
