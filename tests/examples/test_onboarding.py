from typing import Any

import pytest
from docs.examples.onboarding.fastapi import form_data, streaming, uploads
from docs.examples.onboarding.flask import cookies_and_headers, file_uploads, status_codes

from litestar.testing import TestClient


@pytest.mark.parametrize(
    ("module", "path"),
    [(cookies_and_headers, "/dynamic"), (status_codes, "/dynamic"), (streaming, "/numbers")],
)
def test_text_responses(module: Any, path: str) -> None:
    with TestClient(module.app) as client:
        assert client.get(path).headers["content-type"].startswith("text/plain")


def test_form_data() -> None:
    with TestClient(form_data.app) as client:
        assert client.post("/login", data={"username": "ada", "password": "x"}).json() == {"user": "ada"}


def test_uploads() -> None:
    with TestClient(uploads.app) as client:
        files = [("files", ("a.txt", b"a")), ("files", ("b.txt", b"b"))]
        assert client.post("/upload/", files=files).json() == {"file_names": ["a.txt", "b.txt"]}

    with TestClient(file_uploads.app) as client:
        assert client.post("/upload", files={"data": ("a.txt", b"a")}).json() == {"filename": "a.txt"}
