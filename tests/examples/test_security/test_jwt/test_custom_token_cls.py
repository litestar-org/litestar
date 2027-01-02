from docs.examples.security.jwt.custom_token_cls import app, jwt_auth

from litestar.testing import TestClient


def test_custom_token_cls() -> None:
    token = jwt_auth.create_token("foo", token_flag=True)

    with TestClient(app) as client:
        assert client.get("/").status_code == 401
        response = client.get("/", headers={"Authorization": jwt_auth.format_auth_header(token)})
        assert response.json() == {"id": "foo", "token_flag": True}
