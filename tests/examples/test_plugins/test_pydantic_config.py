from docs.examples.plugins.pydantic_config import app

from litestar.testing import TestClient


def test_pydantic_config() -> None:
    with TestClient(app) as client:
        assert client.get("/user").json() == {"first_name": "Ada", "nickname": None}
        assert client.get("/public/user").json() == {"firstName": "Ada"}
        schemas = client.get("/schema/openapi.json").json()["components"]["schemas"]

    assert list(schemas["User"]["properties"]) == ["first_name", "nickname"]
    assert list(schemas["User_2"]["properties"]) == ["firstName", "nickname"]
