from pathlib import Path

import pytest
from docs.examples.request_data.field_constraints import app as field_constraints_app
from docs.examples.request_data.save_upload import app as save_upload_app

from litestar.testing import TestClient


def test_field_constraints_app() -> None:
    with TestClient(app=field_constraints_app) as client:
        assert client.post("/", json={"name": "John", "age": 18}).status_code == 201
        response = client.post("/", json={"name": "a", "age": 18})
        assert response.status_code == 400
        assert response.json() == {
            "status_code": 400,
            "detail": "Validation failed for POST /",
            "extra": [{"message": "Expected `str` of length >= 3", "key": "name", "source": "body"}],
        }


def test_save_upload_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    with TestClient(app=save_upload_app) as client:
        response = client.post("/", files={"upload": ("../../escape.txt", b"hello")})
        assert response.status_code == 201

    (saved,) = (tmp_path / "uploads").iterdir()
    assert saved.name == response.json()["name"]
    assert saved.read_bytes() == b"hello"
