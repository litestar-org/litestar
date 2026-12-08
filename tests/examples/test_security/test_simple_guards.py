from docs.examples.security.simple_guards import app

from litestar.testing import TestClient


def test_simple_guards() -> None:
    with TestClient(app) as client:
        assert client.get("/secret", headers={"Secret-Header": "super-secret"}).text == "secret"
        assert client.get("/secret", headers={"Secret-Header": "wrong"}).status_code == 401
        assert client.get("/secret").status_code == 401
