from docs.examples.plugins.pydantic_upload_file import app

from litestar.testing import TestClient


def test_pydantic_upload_file_example() -> None:
    with TestClient(app) as client:
        response = client.post("/", data={"title": "Notes"}, files={"file": ("notes.txt", b"hello")})

        assert response.status_code == 201
        assert response.text == "Notes: hello"
