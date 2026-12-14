from typing import Any

import pytest
from docs.examples.parameters.layered_parameters import app

from litestar.testing import TestClient


@pytest.mark.parametrize(
    "params,status_code,expected",
    [
        (
            {
                "headers": {"MyHeader": "foo"},
                "cookies": {"special-cookie": "bar"},
                "params": {"controller_param": "11", "local_param": "foo"},
            },
            200,
            {"controller_param": 11, "local_param": "foo", "path_param": 11, "router_param": "foo"},
        ),
        (
            {
                "cookies": {"special-cookie": "bar"},
                "params": {"controller_param": "11", "local_param": "foo"},
            },
            400,
            None,
        ),
        (
            {
                "headers": {"MyHeader": "123"},
                "cookies": {"special-cookie": "bar"},
                "params": {"controller_param": "11", "local_param": "foo"},
            },
            400,
            None,
        ),
        (
            {
                "headers": {"MyHeader": "foo"},
                "cookies": {"special-cookie": "bar"},
                "params": {"controller_param": "11"},
            },
            400,
            None,
        ),
        (
            {
                "headers": {"MyHeader": "foo"},
                "cookies": {"special-cookie": "bar"},
                "params": {"local_param": "foo"},
            },
            400,
            None,
        ),
        (
            {
                "headers": {"MyHeader": "foo"},
                "cookies": {"special-cookie": "bar"},
                "params": {"controller_param": "50", "local_param": "foo"},
            },
            400,
            None,
        ),
    ],
)
def test_layered_parameters(params: dict[str, Any], status_code: int, expected: dict[str, Any]) -> None:
    with TestClient(app=app) as client:
        client.cookies = params.pop("cookies")
        response = client.get("/router/controller/11", **params)
        assert response.status_code == status_code, response.json()
        if expected:
            assert response.json() == expected


def test_layered_parameters_documentation_only() -> None:
    from docs.examples.parameters.layered_parameters_documentation_only import app

    with TestClient(app=app) as client:
        assert client.get("/", headers={"X-API-Version": "latest"}).status_code == 200
        assert client.get("/").status_code == 400

    (parameter,) = app.openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]
    assert parameter["schema"] == {"type": "string", "pattern": r"^\d+\.\d+$"}


def test_layered_parameters_override() -> None:
    from docs.examples.parameters.layered_parameters_override import app

    with TestClient(app=app) as client:
        assert client.get("/items", params={"limit": 100}).json() == 100
        assert client.get("/items", params={"limit": 0}).status_code == 400

        assert client.get("/users", params={"limit": 100}).json() == 100
        assert client.get("/users", params={"limit": 0}).status_code == 400
        assert client.get("/users", params={"page_size": 5}).status_code == 400

        assert client.get("/reports", params={"limit": 0}).json() == 0
        assert client.get("/reports", params={"limit": 11}).status_code == 400

    paths = app.openapi_schema.to_schema()["paths"]
    (items_parameter,) = paths["/items"]["get"]["parameters"]
    (users_parameter,) = paths["/users"]["get"]["parameters"]
    (reports_parameter,) = paths["/reports"]["get"]["parameters"]
    assert items_parameter["name"] == users_parameter["name"] == reports_parameter["name"] == "limit"
    assert items_parameter["schema"] == {"type": "integer", "minimum": 1.0, "maximum": 100.0}
    assert users_parameter["schema"] == {"type": "integer", "minimum": 1.0, "maximum": 100.0}
    assert reports_parameter["schema"] == {"type": "integer", "maximum": 10.0}
