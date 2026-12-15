from dataclasses import asdict
from typing import Optional

from litestar import Request, post
from litestar.params import URLEncodedBody
from litestar.status_codes import HTTP_201_CREATED
from litestar.testing import create_test_client

from . import Form


def test_request_body_url_encoded() -> None:
    @post(path="/test")
    def test_method(data: URLEncodedBody[Form]) -> None:
        assert isinstance(data, Form)

    with create_test_client(test_method) as client:
        response = client.post("/test", data=asdict(Form(name="Moishe Zuchmir", age=30, programmer=True, value="100")))
        assert response.status_code == HTTP_201_CREATED


def test_optional_request_body_url_encoded() -> None:
    @post(path="/test")
    def test_method(data: URLEncodedBody[Optional[Form]]) -> None:
        assert data is None

    with create_test_client(test_method) as client:
        response = client.post("/test", data={})
        assert response.status_code == HTTP_201_CREATED


def test_url_encoded_form_with_repeated_keys() -> None:
    @post(path="/test")
    async def test_method(request: Request) -> dict[str, list[str]]:
        form = await request.form()
        return {key: form.getall(key) for key in form}

    with create_test_client(test_method) as client:
        response = client.post("/test", data={"a": ["1", "2"], "b": "3", "c": ""})
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == {"a": ["1", "2"], "b": ["3"], "c": [""]}
