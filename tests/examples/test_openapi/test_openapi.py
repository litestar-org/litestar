from docs.examples.openapi import (
    customize_model_name,
    customize_msgspec_model_schema,
    customize_openapi_types,
    customize_operation_class,
)

from litestar.testing import TestClient


def test_customize_operation_class() -> None:
    schema = customize_operation_class.app.openapi_schema.to_schema()
    assert [sample["lang"] for sample in schema["paths"]["/"]["post"]["x-codeSamples"]] == ["Python", "cURL"]


def test_restrict_access() -> None:
    from docs.examples.openapi.restrict_access import app

    with TestClient(app=app) as client:
        for path in ("/schema", "/schema/scalar", "/schema/openapi.json"):
            assert client.get(path).status_code == 401
        client.cookies.set("docs-token", "super-secret")
        assert client.get("/schema").status_code == 200


def test_customize_path() -> None:
    from docs.examples.openapi.customize_path import app

    with TestClient(app=app) as client:
        resp = client.get("/docs/openapi.json")
        assert resp.status_code == 200


def test_schema_types_sorted() -> None:
    """
    Handles an edge case where types are not `oneOf`; instead a bare list of types considered as an enum.

    The following is what the OpenAPI 3.0 spec provides as a consistent way of describing types.
    These types appear to be sorted consistently for other models.

    `{'oneOf': [{'type': 'string', 'const': '1'}, {'type': 'null'}]}`

    The following is what a `Literal | None` type is converted to in the spec. The type field is not sorted
    deterministically, which can result in CI failures due to changed spec generation.

    `{'type': ['null', 'string'], 'enum': ['1', None]}`

    Without this change, the 'type' key above may display `['string', 'null']` depending on the system.
    """
    with TestClient(app=customize_openapi_types.app) as client:
        schema = client.app.openapi_schema.to_schema()

        nested_query_type = schema["paths"]["/"]["post"]["parameters"][0]["schema"]["type"]

        # Types should be sorted alphabetically.
        assert nested_query_type == ["null", "string"]


def test_customize_model_name() -> None:
    schema = customize_model_name.app.openapi_schema.to_schema()

    assert schema["paths"]["/id"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/IdContainer"
    }
    assert schema["components"]["schemas"] == {
        "IdContainer": {
            "properties": {"id": {"type": "string", "format": "uuid"}},
            "type": "object",
            "required": ["id"],
            "title": "IdContainer",
        }
    }


def test_customize_msgspec_model_schema() -> None:
    schema = customize_msgspec_model_schema.app.openapi_schema.to_schema()

    assert schema["paths"]["/stock"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/Stock"
    }
    assert schema["components"]["schemas"] == {
        "Stock": {
            "properties": {
                "sku": {"type": "string", "pattern": "^[A-Z]{3}-[0-9]{4}$", "examples": ["CHR-0001"]},
                "quantity": {"type": "integer", "minimum": 0, "description": "Units in the warehouse"},
                "warehouse": {"anyOf": [{"type": "string"}, {"type": "null"}], "deprecated": True},
            },
            "type": "object",
            "required": ["sku", "quantity"],
            "title": "Stock",
            "description": "Stock level of a product.",
        }
    }
