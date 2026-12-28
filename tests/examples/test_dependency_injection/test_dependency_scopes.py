from docs.examples.dependency_injection import dependency_scopes

from litestar.testing import TestClient


def test_request_scope_dependency_is_open_while_streaming() -> None:
    with TestClient(app=dependency_scopes.app) as client:
        assert client.get("/rows").text == "row 0\nrow 1\nrow 2\n"
