# pyright: reportUnnecessaryTypeIgnoreComment=false

import codecs
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from os import path
from os.path import dirname, join, realpath
from pathlib import Path
from typing import Annotated, Any, NewType, Optional

import msgspec
import pytest
from httpx import Response
from typing_extensions import TypeAliasType

from litestar import Controller, Request, Router, post
from litestar._multipart import get_charset_table
from litestar.config.app import AppConfig
from litestar.constants import DEFAULT_MULTIPART_FORM_ALLOWED_CHARSETS
from litestar.datastructures.upload_file import UploadFile
from litestar.enums import RequestEncodingType
from litestar.params import Body, MultipartBody
from litestar.status_codes import (
    HTTP_201_CREATED,
    HTTP_400_BAD_REQUEST,
    HTTP_413_REQUEST_ENTITY_TOO_LARGE,
)
from litestar.testing import TestClient, create_test_client

from . import Form


@dataclass
class FormData:
    name: UploadFile
    age: UploadFile
    programmer: UploadFile


@post("/form")
async def form_handler(request: Request) -> dict[str, Any]:
    data = await request.form()
    output = {}
    for key, value in data.items():
        if isinstance(value, UploadFile):
            content = await value.read()
            output[key] = {
                "filename": value.filename,
                "content": content.decode(),
                "content_type": value.content_type,
            }
        else:
            output[key] = value
    return output


@post("/form")
async def form_multi_item_handler(request: Request) -> defaultdict[str, list]:
    data = await request.form()
    output = defaultdict(list)
    for key, value in data.multi_items():
        if isinstance(value, UploadFile):
            content = await value.read()
            output[key].append(
                {
                    "filename": value.filename,
                    "content": content.decode(),
                    "content_type": value.content_type,
                }
            )
        else:
            output[key].append(value)
    return output


@post("/form")
async def form_with_headers_handler(request: Request) -> dict[str, Any]:
    data = await request.form()
    output = {}
    for key, value in data.items():
        if isinstance(value, UploadFile):
            content = await value.read()
            output[key] = {
                "filename": value.filename,
                "content": content.decode(),
                "content_type": value.content_type,
                "headers": [[name.lower(), value] for name, value in value.headers.items()],
            }
        else:
            output[key] = value
    return output


@pytest.mark.parametrize("t_type", [FormData, dict[str, UploadFile], list[UploadFile], UploadFile])
def test_request_body_multi_part(t_type: type) -> None:
    test_path = "/test"
    data = asdict(Form(name="Moishe Zuchmir", age=30, programmer=True, value="100"))

    @post(path=test_path, signature_namespace={"t_type": t_type})
    def test_method(data: Annotated[t_type, Body(media_type=RequestEncodingType.MULTI_PART)]) -> None:  # type: ignore[valid-type]
        assert data

    with create_test_client(test_method) as client:
        response = client.post(test_path, files={k: str(v).encode("utf-8") for k, v in data.items()})
        assert response.status_code == HTTP_201_CREATED


def test_request_body_multi_part_mixed_field_content_types() -> None:
    @dataclass()
    class MultiPartFormWithMixedFields:
        image: UploadFile
        tags: list[int]

    @post(path="/form", signature_types=[MultiPartFormWithMixedFields])
    async def test_method(data: MultipartBody[MultiPartFormWithMixedFields]) -> None:
        file_data = await data.image.read()
        assert file_data == b"data"
        assert data.tags == [1, 2, 3]

    with create_test_client(test_method) as client:
        response = client.post(
            "/form",
            files={"image": ("image.png", b"data")},
            data={
                "tags": ["1", "2", "3"],
            },
        )
        assert response.status_code == HTTP_201_CREATED


def test_multipart_request_files(tmpdir: Any) -> None:
    path1 = path.join(tmpdir, "test.txt")
    Path(path1).write_bytes(b"<file content>")

    with create_test_client(form_handler) as client, open(path1, "rb") as f:
        response = client.post("/form", files={"test": f})
        assert response.json() == {
            "test": {
                "filename": "test.txt",
                "content": "<file content>",
                "content_type": "text/plain",
            }
        }


def test_multipart_request_files_with_content_type(tmpdir: Any) -> None:
    path1 = path.join(tmpdir, "test.txt")
    Path(path1).write_bytes(b"<file content>")

    with create_test_client(form_handler) as client, open(path1, "rb") as f:
        response = client.post("/form", files={"test": ("test.txt", f, "text/plain")})
        assert response.json() == {
            "test": {
                "filename": "test.txt",
                "content": "<file content>",
                "content_type": "text/plain",
            }
        }


def test_multipart_request_multiple_files(tmpdir: Any) -> None:
    path1 = path.join(tmpdir, "test1.txt")
    Path(path1).write_bytes(b"<file1 content>")

    path2 = path.join(tmpdir, "test2.txt")
    Path(path2).write_bytes(b"<file2 content>")

    with create_test_client(form_handler) as client, open(path1, "rb") as f1, open(path2, "rb") as f2:
        response = client.post("/form", files={"test1": f1, "test2": ("test2.txt", f2, "text/plain")})
        assert response.json() == {
            "test1": {"filename": "test1.txt", "content": "<file1 content>", "content_type": "text/plain"},
            "test2": {"filename": "test2.txt", "content": "<file2 content>", "content_type": "text/plain"},
        }


def test_multipart_request_multiple_files_with_headers(tmpdir: Any) -> None:
    path1 = path.join(tmpdir, "test1.txt")
    Path(path1).write_bytes(b"<file1 content>")

    path2 = path.join(tmpdir, "test2.txt")
    Path(path2).write_bytes(b"<file2 content>")

    with create_test_client(form_with_headers_handler) as client, open(path1, "rb") as f1, open(path2, "rb") as f2:
        response = client.post(
            "/form",
            files=[
                ("test1", (None, f1)),
                ("test2", ("test2.txt", f2, "text/plain", {"x-custom": "f2"})),
            ],
        )
        assert response.json() == {
            "test1": "<file1 content>",
            "test2": {
                "filename": "test2.txt",
                "content": "<file2 content>",
                "content_type": "text/plain",
                "headers": [
                    ["content-disposition", 'form-data; name="test2"; filename="test2.txt"'],
                    ["x-custom", "f2"],
                    ["content-type", "text/plain"],
                ],
            },
        }


def test_multi_items(tmpdir: Any) -> None:
    path1 = path.join(tmpdir, "test1.txt")
    Path(path1).write_bytes(b"<file1 content>")

    path2 = path.join(tmpdir, "test2.txt")
    Path(path2).write_bytes(b"<file2 content>")

    with create_test_client(form_multi_item_handler) as client, open(path1, "rb") as f1, open(path2, "rb") as f2:
        response = client.post(
            "/form",
            data={"test1": "abc"},
            files=[("test1", f1), ("test1", ("test2.txt", f2, "text/plain"))],
        )
        assert response.json() == {
            "test1": [
                "abc",
                {"filename": "test1.txt", "content": "<file1 content>", "content_type": "text/plain"},
                {"filename": "test2.txt", "content": "<file2 content>", "content_type": "text/plain"},
            ]
        }


def test_multipart_request_mixed_files_and_data() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                # data
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b'Content-Disposition: form-data; name="field0"\r\n\r\n'
                b"value0\r\n"
                # file
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b'Content-Disposition: form-data; name="file"; filename="file.txt"\r\n'
                b"Content-Type: text/plain\r\n\r\n"
                b"<file content>\r\n"
                # data
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b'Content-Disposition: form-data; name="field1"\r\n\r\n'
                b"value1\r\n"
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=a7f7ac8d4e2e437c877bb7b8d7cc549c"},
        )
        assert response.json() == {
            "file": {
                "filename": "file.txt",
                "content": "<file content>",
                "content_type": "text/plain",
            },
            "field0": "value0",
            "field1": "value1",
        }


def test_multipart_request_with_charset_for_filename() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                # file
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b'Content-Disposition: form-data; name="file"; filename="\xe6\x96\x87\xe6\x9b\xb8.txt"\r\n'
                b"Content-Type: text/plain\r\n\r\n"
                b"<file content>\r\n"
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; charset=utf-8; boundary=a7f7ac8d4e2e437c877bb7b8d7cc549c"},
        )
        assert response.json() == {
            "file": {
                "filename": "文書.txt",
                "content": "<file content>",
                "content_type": "text/plain",
            }
        }


def _post_text_field(
    client: TestClient[Any], charset: Optional[bytes], content: bytes, path: str = "/form"
) -> Response:
    content_type = b"text/plain" if charset is None else b"text/plain; charset=" + charset
    return client.post(
        path,
        content=(
            b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
            b'Content-Disposition: form-data; name="field"\r\n'
            b"Content-Type: " + content_type + b"\r\n\r\n" + content + b"\r\n"
            b"--a7f7ac8d4e2e437c877bb7b8d7cc549c--\r\n"
        ),
        headers={"Content-Type": "multipart/form-data; boundary=a7f7ac8d4e2e437c877bb7b8d7cc549c"},
    )


@post("/data")
async def form_data_handler(data: Annotated[dict[str, Any], Body(media_type=RequestEncodingType.MULTI_PART)]) -> Any:
    return data


@pytest.mark.parametrize(
    "charset, content, expected",
    [
        (b"UTF8", b"\xc3\xa9", "é"),
        (b'""', b"\xc3\xa9", "é"),
        (b"us-ascii", b"e", "e"),
        (b"ANSI_X3.4-1968", b"e", "e"),
        (b"latin1", b"\xe9", "é"),
        (b"ISO_8859-1:1987", b"\xe9", "é"),
    ],
)
def test_multipart_request_field_charset(charset: bytes, content: bytes, expected: str) -> None:
    with create_test_client(form_handler) as client:
        assert _post_text_field(client, charset, content).json() == {"field": expected}


@pytest.mark.parametrize(
    "charset, content",
    [
        (b"punycode", b"a"),
        (b"idna", b"a"),
        (b"utf-7", b"a"),
        (b"windows-1252", b"a"),
        (b"unknown", b"a"),
        (b"utf-8", b"\xff"),
        (None, b"\xff"),
    ],
)
def test_multipart_request_field_invalid_charset(charset: Optional[bytes], content: bytes) -> None:
    with create_test_client(form_handler) as client:
        assert _post_text_field(client, charset, content).status_code == HTTP_400_BAD_REQUEST


def test_multipart_request_field_charset_does_not_reach_codec_registry() -> None:
    seen: list[str] = []
    search = seen.append
    with create_test_client(form_handler) as client:
        codecs.register(search)
        try:
            assert _post_text_field(client, b"unknown-charset", b"a").status_code == HTTP_400_BAD_REQUEST
        finally:
            codecs.unregister(search)
    assert seen == []


@pytest.mark.parametrize("path", ["/form", "/data"])
def test_multipart_form_allowed_charsets(path: str) -> None:
    with create_test_client(
        [form_handler, form_data_handler], multipart_form_allowed_charsets=["utf-7", "shift_jis"]
    ) as client:
        assert _post_text_field(client, b"UTF-7", b"+AOk-", path).json() == {"field": "é"}
        assert _post_text_field(client, b"sjis", b"\x82\xa0", path).json() == {"field": "\u3042"}
        assert _post_text_field(client, None, b"\xc3\xa9", path).json() == {"field": "é"}
        assert _post_text_field(client, b"utf-8", b"a", path).status_code == HTTP_400_BAD_REQUEST


def test_multipart_form_allowed_charsets_from_on_app_init() -> None:
    def on_app_init(config: AppConfig) -> AppConfig:
        config.multipart_form_allowed_charsets = ["utf-7"]
        return config

    with create_test_client(form_handler, on_app_init=[on_app_init]) as client:
        assert _post_text_field(client, b"utf-7", b"+AOk-").json() == {"field": "é"}


def test_default_multipart_form_allowed_charsets() -> None:
    table = get_charset_table(DEFAULT_MULTIPART_FORM_ALLOWED_CHARSETS)
    assert set(table.values()) == set(DEFAULT_MULTIPART_FORM_ALLOWED_CHARSETS)
    for label, charset in table.items():
        assert codecs.lookup(label).name == codecs.lookup(charset).name


def test_multipart_request_without_charset_for_filename() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                # file
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b'Content-Disposition: form-data; name="file"; filename="\xe7\x94\xbb\xe5\x83\x8f.jpg"\r\n'
                b"Content-Type: image/jpeg\r\n\r\n"
                b"<file content>\r\n"
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=a7f7ac8d4e2e437c877bb7b8d7cc549c"},
        )
        assert response.json() == {
            "file": {
                "filename": "画像.jpg",
                "content": "<file content>",
                "content_type": "image/jpeg",
            }
        }


@pytest.mark.xfail(reason="filename* is deprecated and should not be used according to RFC-7578")
def test_multipart_request_with_asterisks_filename() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                # file
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c\r\n"
                b"Content-Disposition: form-data; name='file'; filename*=utf-8''Na%C3%AFve%20file.jpg\r\n"
                b"Content-Type: image/jpeg\r\n\r\n"
                b"<file content>\r\n"
                b"--a7f7ac8d4e2e437c877bb7b8d7cc549c--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=a7f7ac8d4e2e437c877bb7b8d7cc549c"},
        )
        assert response.json() == {
            "'file'": {"filename": "Naïve file.jpg", "content": "<file content>", "content_type": "image/jpeg"}
        }


def test_multipart_request_with_encoded_value() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                b"--20b303e711c4ab8c443184ac833ab00f\r\n"
                b"Content-Disposition: form-data; "
                b'name="value"\r\n\r\n'
                b"Transf\xc3\xa9rer\r\n"
                b"--20b303e711c4ab8c443184ac833ab00f--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; charset=utf-8; boundary=20b303e711c4ab8c443184ac833ab00f"},
        )
        assert response.json() == {"value": "Transférer"}


def test_urlencoded_request_data() -> None:
    with create_test_client(form_handler) as client:
        response = client.post("/form", data={"some": "data"})
        assert response.json() == {"some": "data"}


def test_no_request_data() -> None:
    with create_test_client(form_handler) as client:
        response = client.post("/form")
        assert response.json() == {}


def test_urlencoded_percent_encoding() -> None:
    with create_test_client(form_handler) as client:
        response = client.post("/form", data={"some": "da ta"})
        assert response.json() == {"some": "da ta"}


def test_urlencoded_percent_encoding_keys() -> None:
    with create_test_client(form_handler) as client:
        response = client.post("/form", data={"so me": "data"})
        assert response.json() == {"so me": "data"}


def test_postman_multipart_form_data() -> None:
    postman_body = b'----------------------------850116600781883365617864\r\nContent-Disposition: form-data; name="attributes"; filename="test-attribute_5.tsv"\r\nContent-Type: text/tab-separated-values\r\n\r\n"Campaign ID"\t"Plate Set ID"\t"No"\n\r\n----------------------------850116600781883365617864\r\nContent-Disposition: form-data; name="fasta"; filename="test-sequence_correct_5.fasta"\r\nContent-Type: application/octet-stream\r\n\r\n>P23G01_IgG1-1411:H:Q10C3:1/1:NID18\r\nCAGGTATTGAA\r\n\r\n----------------------------850116600781883365617864--\r\n'
    postman_headers = {
        "Content-Type": "multipart/form-data; boundary=--------------------------850116600781883365617864",
        "user-agent": "PostmanRuntime/7.26.0",
        "accept": "*/*",
        "cache-control": "no-cache",
        "host": "10.0.5.13:80",
        "accept-encoding": "gzip, deflate, br, zstd",
        "connection": "keep-alive",
        "content-length": "2455",
    }

    with create_test_client(form_handler) as client:
        response = client.post("/form", content=postman_body, headers=postman_headers)
        assert response.json() == {
            "attributes": {
                "filename": "test-attribute_5.tsv",
                "content": '"Campaign ID"\t"Plate Set ID"\t"No"\n',
                "content_type": "text/tab-separated-values",
            },
            "fasta": {
                "filename": "test-sequence_correct_5.fasta",
                "content": ">P23G01_IgG1-1411:H:Q10C3:1/1:NID18\r\nCAGGTATTGAA\r\n",
                "content_type": "application/octet-stream",
            },
        }


def test_image_upload() -> None:
    @post("/", signature_types=[UploadFile])
    async def hello_world(data: MultipartBody[UploadFile]) -> None:
        await data.read()

    with (
        open(join(dirname(realpath(__file__)), "flower.jpeg"), "rb") as f,
        create_test_client(route_handlers=[hello_world]) as client,
    ):
        data = f.read()
        response = client.post("/", files={"data": data})
        assert response.status_code == HTTP_201_CREATED


@pytest.mark.parametrize(
    "request_kwargs",
    [
        pytest.param({}, id="no-body"),
        pytest.param(
            {
                # a file input without a selected file
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="file"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-without-filename",
        ),
        pytest.param(
            {
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="_csrf_token"\r\n\r\n'
                    b"abc\r\n"
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="file"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-and-other-field",
        ),
    ],
)
def test_required_upload_file_without_file_submitted(request_kwargs: dict[str, Any]) -> None:
    @post("/", signature_types=[UploadFile])
    async def handler(data: MultipartBody[UploadFile]) -> None: ...

    with create_test_client([handler]) as client:
        response = client.post("/", **request_kwargs)
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["extra"] == [
            {"message": "Missing required request body", "key": "data", "source": "body"}
        ]


@pytest.mark.parametrize("optional", [True, False])
@pytest.mark.parametrize("file_count", (1, 2))
def test_upload_multiple_files(file_count: int, optional: bool) -> None:
    annotation = list[UploadFile]
    if optional:
        annotation = Optional[annotation]  # type: ignore[misc, assignment]

    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        assert len(data) == file_count

        for file in data:
            assert await file.read() == b"1"

    with create_test_client([handler]) as client:
        files_to_upload = [("file", b"1") for _ in range(file_count)]
        response = client.post("/", files=files_to_upload)

        assert response.status_code == HTTP_201_CREATED


@pytest.mark.parametrize(
    "request_kwargs",
    [
        pytest.param({}, id="no-body"),
        pytest.param(
            {
                "content": b"--testboundary--\r\n",
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-form",
        ),
        pytest.param(
            {
                # a file input without a selected file
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="files"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-without-filename",
        ),
        pytest.param(
            {
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="_csrf_token"\r\n\r\n'
                    b"abc\r\n"
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="files"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-and-other-field",
        ),
    ],
)
def test_required_upload_files_without_file_submitted(request_kwargs: dict[str, Any]) -> None:
    @post("/")
    async def handler(data: MultipartBody[list[UploadFile]]) -> None: ...

    with create_test_client([handler]) as client:
        response = client.post("/", **request_kwargs)
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["extra"] == [
            {"message": "Missing required request body", "key": "data", "source": "body"}
        ]


@pytest.mark.parametrize(
    "request_kwargs",
    [
        pytest.param({}, id="no-body"),
        pytest.param(
            {
                "content": b"--testboundary--\r\n",
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-form",
        ),
        pytest.param(
            {
                # a file input without a selected file
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="files"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-without-filename",
        ),
        pytest.param(
            {
                "content": (
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="_csrf_token"\r\n\r\n'
                    b"abc\r\n"
                    b"--testboundary\r\n"
                    b'Content-Disposition: form-data; name="files"; filename=""\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"\r\n"
                    b"--testboundary--\r\n"
                ),
                "headers": {"Content-Type": "multipart/form-data; boundary=testboundary"},
            },
            id="empty-file-part-and-other-field",
        ),
    ],
)
def test_optional_upload_files_without_file_submitted(request_kwargs: dict[str, Any]) -> None:
    @post("/")
    async def handler(data: MultipartBody[Optional[list[UploadFile]]] = None) -> str:
        return "none" if data is None else "files"

    with create_test_client([handler]) as client:
        response = client.post("/", **request_kwargs)
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "none"


@pytest.mark.parametrize(
    "annotation",
    [
        list[UploadFile],
        Optional[list[UploadFile]],
        TypeAliasType("Files", list[UploadFile]),  # pyright: ignore[reportGeneralTypeIssues]
        Optional[TypeAliasType("Files", list[UploadFile])],  # pyright: ignore[reportGeneralTypeIssues]
        NewType("Files", list[UploadFile]),
        list[NewType("File", UploadFile)],  # type: ignore[misc]
    ],
)
@pytest.mark.parametrize("file_count", (1, 2))
def test_upload_files_with_other_field(file_count: int, annotation: Any) -> None:
    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> list[str]:  # pyright: ignore[reportInvalidTypeForm]
        return [(await file.read()).decode() for file in data]

    with create_test_client([handler]) as client:
        response = client.post(
            "/", data={"_csrf_token": "abc"}, files=[("files", str(i).encode()) for i in range(file_count)]
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == [str(i) for i in range(file_count)]


@pytest.mark.parametrize("annotation", [list[UploadFile], Optional[list[UploadFile]]])
def test_upload_files_without_file_input(annotation: Any) -> None:
    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> None: ...  # pyright: ignore[reportInvalidTypeForm]

    with create_test_client([handler]) as client:
        response = client.post(
            "/",
            content=b'--testboundary\r\nContent-Disposition: form-data; name="a"\r\n\r\nabc\r\n--testboundary--\r\n',
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["extra"] == [
            {"message": "Unsupported type: <class 'str'>", "key": "[0]", "source": "body"}
        ]


@pytest.mark.parametrize("annotation", [list[UploadFile], Optional[list[UploadFile]]])
def test_upload_files_with_one_input_left_empty(annotation: Any) -> None:
    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> list[str]:  # pyright: ignore[reportInvalidTypeForm]
        return [file.filename for file in data]

    with create_test_client([handler]) as client:
        response = client.post(
            "/",
            content=(
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="first"; filename="a.txt"\r\n'
                b"Content-Type: text/plain\r\n\r\n"
                b"abc\r\n"
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="second"; filename=""\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"\r\n"
                b"--testboundary--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == ["a.txt"]


@dataclass
class Files:
    file_list: list[UploadFile]


# https://github.com/litestar-org/litestar/issues/3407
@dataclass
class OptionalFiles:
    file_list: Optional[list[UploadFile]]


@pytest.mark.parametrize("file_model", (Files, OptionalFiles))
@pytest.mark.parametrize("file_count", (1, 2))
def test_upload_multiple_files_in_model(file_count: int, file_model: type[Files | OptionalFiles]) -> None:
    @post("/", signature_namespace={"file_model": file_model})
    async def handler(data: MultipartBody[file_model]) -> None:  # type: ignore[valid-type]
        assert len(data.file_list) == file_count  # type: ignore[attr-defined]

        for file in data.file_list:  # type: ignore[attr-defined]
            assert await file.read() == b"1"

    with create_test_client([handler]) as client:
        files_to_upload = [("file_list", b"1") for _ in range(file_count)]
        response = client.post("/", files=files_to_upload)

        assert response.status_code == HTTP_201_CREATED


def test_optional_upload_files_in_model_without_file_submitted() -> None:
    @post("/")
    async def handler(data: MultipartBody[OptionalFiles]) -> str:
        return "none" if data.file_list is None else "files"

    with create_test_client([handler]) as client:
        response = client.post(
            "/",
            content=(
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="file_list"; filename=""\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"\r\n"
                b"--testboundary--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "none"


@pytest.mark.skipif(sys.version_info < (3, 12), reason="typing.TypeAliasType not available before 3.12")
def test_optional_model_of_type_alias() -> None:
    import typing

    # with an alias of 'typing', '|' makes a 'types.UnionType', which before Python 3.14 is not a 'typing.Union'
    annotation = typing.TypeAliasType("FormAlias", Form) | None  # type: ignore[attr-defined]

    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> str:  # type: ignore[valid-type]
        return "none" if data is None else data.name

    with create_test_client([handler]) as client:
        sent = client.post(
            "/", files={"name": (None, "a"), "age": (None, "1"), "programmer": (None, "1"), "value": (None, "v")}
        )
        not_sent = client.post("/")

    assert sent.text == "a"
    assert not_sent.text == "none"


def test_optional_formdata() -> None:
    @post("/", signature_types=[UploadFile])
    async def hello_world(data: MultipartBody[Optional[UploadFile]]) -> None:
        if data is not None:
            await data.read()

    with create_test_client(route_handlers=[hello_world]) as client:
        response = client.post("/")
        assert response.status_code == HTTP_201_CREATED


def test_optional_upload_file_body_with_file_submitted() -> None:
    @post("/", signature_types=[UploadFile])
    async def handler(data: MultipartBody[Optional[UploadFile]] = None) -> str:
        assert data is not None
        return (await data.read()).decode()

    with create_test_client([handler]) as client:
        response = client.post("/", files={"file": ("a.txt", b"abc")})
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "abc"


@pytest.mark.parametrize(
    "other_fields",
    [
        pytest.param(b"", id="no-other-field"),
        pytest.param(
            b'--testboundary\r\nContent-Disposition: form-data; name="_csrf_token"\r\n\r\nabc\r\n',
            id="other-field",
        ),
    ],
)
def test_optional_upload_file_body_without_file_submitted(other_fields: bytes) -> None:
    @post("/", signature_types=[UploadFile])
    async def handler(data: MultipartBody[Optional[UploadFile]] = None) -> str:
        return "none" if data is None else "file"

    with create_test_client([handler]) as client:
        # what a browser sends for a file input without a selected file
        response = client.post(
            "/",
            content=(
                other_fields + b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="file"; filename=""\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"\r\n"
                b"--testboundary--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "none"


@pytest.mark.parametrize("annotation", [UploadFile, Optional[UploadFile]])
@pytest.mark.parametrize(
    "disposition",
    [
        pytest.param(b'form-data; name="file"', id="text-field"),
        pytest.param(b'form-data; name="file"; filename=""', id="file-part-without-filename"),
    ],
)
def test_upload_file_body_with_content_that_is_no_file(annotation: Any, disposition: bytes) -> None:
    @post("/", signature_namespace={"annotation": annotation})
    async def handler(data: MultipartBody[annotation]) -> None: ...  # pyright: ignore[reportInvalidTypeForm]

    with create_test_client([handler]) as client:
        response = client.post(
            "/",
            content=b"--testboundary\r\nContent-Disposition: " + disposition + b"\r\n\r\nabc\r\n--testboundary--\r\n",
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["extra"] == [
            {"message": "Unsupported type: <class 'str'>", "key": "data", "source": "body"}
        ]


@pytest.mark.parametrize("limit", (1000, 100, 10))
def test_multipart_form_part_limit(limit: int) -> None:
    @post("/", signature_types=[UploadFile])
    async def hello_world(data: MultipartBody[list[UploadFile]]) -> dict:
        return {"limit": len(data)}

    with create_test_client(route_handlers=[hello_world], multipart_form_part_limit=limit) as client:
        data = {str(i): "a" for i in range(limit)}
        response = client.post("/", files=data)
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == {"limit": limit}

        data = {str(i): "a" for i in range(limit)}
        data[str(limit + 1)] = "b"
        response = client.post("/", files=data)
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE


def test_multipart_form_part_limit_body_param_precedence() -> None:
    app_limit = 100
    route_limit = 10

    @post("/", signature_types=[UploadFile])
    async def hello_world(
        data: Annotated[
            list[UploadFile], Body(media_type=RequestEncodingType.MULTI_PART, multipart_form_part_limit=route_limit)
        ],
    ) -> None:
        assert len(data) == route_limit

    with create_test_client(route_handlers=[hello_world], multipart_form_part_limit=app_limit) as client:
        data = {str(i): "a" for i in range(route_limit)}
        response = client.post("/", files=data)
        assert response.status_code == HTTP_201_CREATED

        data = {str(i): "a" for i in range(route_limit + 1)}
        response = client.post("/", files=data)
        assert response.status_code == HTTP_413_REQUEST_ENTITY_TOO_LARGE


@dataclass
class ProductForm:
    name: str
    int_field: int
    options: str
    optional_without_default: Optional[float]
    optional_with_default: Optional[int] = None


def test_multipart_handling_of_optional_values() -> None:
    # https://github.com/litestar-org/litestar/issues/4204
    """Test that multipart forms handle optional fields correctly.

    This test verifies that optional fields work properly with valid values,
    and demonstrates the correct behavior after fixing issue #4204.
    """

    @post("/", signature_types=[ProductForm])
    def handler(
        data: Annotated[ProductForm, Body(media_type=RequestEncodingType.MULTI_PART)],
    ) -> dict[str, Any]:
        return {
            "name": data.name,
            "int_field": data.int_field,
            "options": data.options,
            "optional_without_default": data.optional_without_default,
            "optional_with_default": data.optional_with_default,
        }

    with create_test_client(route_handlers=[handler]) as client:
        # Test with valid values for all fields
        response = client.post(
            "/",
            content=(
                b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                b'Content-Disposition: form-data; name="name"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"moishe zuchmir\r\n"
                b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                b'Content-Disposition: form-data; name="int_field"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"1\r\n"
                b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                b'Content-Disposition: form-data; name="options"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"[1,2,3,4]\r\n"
                b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                b'Content-Disposition: form-data; name="optional_without_default"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"3.14\r\n"
                b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                b'Content-Disposition: form-data; name="optional_with_default"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"42\r\n"
                b"--1f35df74046888ceaa62d8a534a076dd--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=1f35df74046888ceaa62d8a534a076dd"},
        )
        assert response.status_code == HTTP_201_CREATED
        result = response.json()
        assert result["name"] == "moishe zuchmir"
        assert result["int_field"] == 1
        assert result["options"] == "[1,2,3,4]"
        assert result["optional_without_default"] == 3.14
        assert result["optional_with_default"] == 42


class AddProductFormMsgspec(msgspec.Struct):
    name: str
    amount: Annotated[int, msgspec.Meta(lt=10, ge=1)]


@pytest.mark.parametrize("form_type", [RequestEncodingType.URL_ENCODED, RequestEncodingType.MULTI_PART])
def test_multipart_and_url_encoded_behave_the_same(form_type) -> None:  # type: ignore[no-untyped-def]
    @post(path="/form", signature_namespace={"form_object": AddProductFormMsgspec, "form_type": form_type})
    async def form_(request: Request, data: Annotated[AddProductFormMsgspec, Body(media_type=form_type)]) -> int:
        assert isinstance(data.name, str)
        return data.amount

    with create_test_client(
        route_handlers=[
            form_,
        ]
    ) as client:
        if form_type == RequestEncodingType.URL_ENCODED:
            response = client.post(
                "/form",
                data={
                    "name": 1,
                    "amount": 1,
                },
            )
        else:
            response = client.post(
                "/form",
                content=(
                    b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                    b'Content-Disposition: form-data; name="name"\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"1\r\n"
                    b"--1f35df74046888ceaa62d8a534a076dd\r\n"
                    b'Content-Disposition: form-data; name="amount"\r\n'
                    b"Content-Type: application/octet-stream\r\n\r\n"
                    b"1\r\n"
                    b"--1f35df74046888ceaa62d8a534a076dd--\r\n"
                ),
                headers={"Content-Type": "multipart/form-data; boundary=1f35df74046888ceaa62d8a534a076dd"},
            )
        assert response.status_code == HTTP_201_CREATED


def test_invalid_multipart_raises_client_error() -> None:
    with create_test_client(form_handler) as client:
        response = client.post(
            "/form",
            content=(
                b"--20b303e711c4ab8c443184ac833ab00f\r\n"
                b"Content-Disposition: form-data; "
                b'name="value"\r\n\r\n'
                b"--20b303e711c4ab8c44318833ab00f--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; charset=utf-8; boundary=20b303e711c4ab8c443184ac833ab00f"},
        )
        assert response.status_code == HTTP_400_BAD_REQUEST


# https://github.com/litestar-org/litestar/issues/4204
def test_empty_strings_preserved_in_multipart_forms() -> None:
    """Test that empty strings are preserved in multipart forms."""

    @post("/test-form")
    async def form_handler(request: Request) -> None:
        data = await request.form()
        assert data.get("value") == ""

    with create_test_client([form_handler]) as client:
        client.post("/test-form", data={"value": ""}, files={"dummy": ""})


def test_form_value_of_empty_file_input() -> None:
    @post("/")
    async def handler(request: Request) -> dict[str, Any]:
        return dict(await request.form())

    with create_test_client([handler]) as client:
        response = client.post(
            "/",
            content=(
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="text"\r\n\r\n'
                b"\r\n"
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="file"; filename=""\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"\r\n"
                b"--testboundary--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.json() == {"text": "", "file": None}


def test_empty_strings_consistency_between_encodings() -> None:
    """Test that empty strings behave consistently between URL-encoded and multipart forms."""

    @post("/consistency-test")
    async def consistency_handler(request: Request) -> str:
        data = await request.form()
        assert isinstance(data["value"], str)
        return data["value"]

    with create_test_client([consistency_handler]) as client:
        # Test URL-encoded form
        response_url = client.post("/consistency-test", data={"value": ""})

        # Test multipart form
        response_multipart = client.post("/consistency-test", data={"value": ""}, files={"dummy": ""})

        # Results should be identical
        assert response_url.text == response_multipart.text


# https://github.com/litestar-org/litestar/issues/4647
def test_optional_upload_file_without_file_submitted() -> None:
    """Optional[UploadFile] in a dataclass should be None when no file is submitted via multipart."""

    @dataclass
    class UploadForm:
        file: Optional[UploadFile] = None

    @post("/", signature_namespace={"UploadForm": UploadForm, "UploadFile": UploadFile})
    async def handler(
        data: Annotated[UploadForm, Body(media_type=RequestEncodingType.MULTI_PART)],
    ) -> str:
        return "none" if data.file is None else "file"

    with create_test_client([handler]) as client:
        # Simulate browser submitting form without selecting a file (sends filename="" with empty body)
        response = client.post(
            "/",
            content=(
                b"--testboundary\r\n"
                b'Content-Disposition: form-data; name="file"; filename=""\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                b"\r\n"
                b"--testboundary--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=testboundary"},
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "none"

        # Submitting with an actual file should still work
        response = client.post("/", files={"file": ("test.txt", b"hello", "text/plain")})
        assert response.status_code == HTTP_201_CREATED
        assert response.text == "file"


# https://github.com/litestar-org/litestar/issues/4638
def test_missing_or_empty_boundary_parameter_returns_400() -> None:
    with create_test_client(form_handler) as client:
        response_1 = client.post("/form", content=b"", headers={"Content-Type": "multipart/form-data"})
        assert response_1.status_code == HTTP_400_BAD_REQUEST

        response_2 = client.post("/form", content=b"", headers={"Content-Type": "multipart/form-data; boundary="})
        assert response_2.status_code == HTTP_400_BAD_REQUEST


class AppUploadFile(UploadFile): ...


class RouterUploadFile(UploadFile): ...


class ControllerUploadFile(UploadFile): ...


class HandlerUploadFile(UploadFile): ...


def test_upload_file_class_of_closest_layer() -> None:
    async def handler(data: MultipartBody[UploadFile]) -> str:
        return type(data).__name__

    class FileController(Controller):
        path = "/controller"
        upload_file_class = ControllerUploadFile

        @post("/")
        async def upload(self, data: MultipartBody[UploadFile]) -> str:
            return type(data).__name__

    router = Router(
        "/router",
        route_handlers=[post("/")(handler), post("/handler", upload_file_class=HandlerUploadFile)(handler)],
        upload_file_class=RouterUploadFile,
    )

    with create_test_client([post("/")(handler), FileController, router], upload_file_class=AppUploadFile) as client:
        names = {
            path: client.post(path, files={"file": b"content"}).text
            for path in ("/", "/controller", "/router", "/router/handler")
        }

    assert names == {
        "/": "AppUploadFile",
        "/controller": "ControllerUploadFile",
        "/router": "RouterUploadFile",
        "/router/handler": "HandlerUploadFile",
    }


def test_upload_file_class_in_request_form() -> None:
    @post("/", upload_file_class=HandlerUploadFile)
    async def handler(request: Request[Any, Any, Any]) -> str:
        form = await request.form()
        return type(form["file"]).__name__

    with create_test_client(handler) as client:
        assert client.post("/", files={"file": b"content"}).text == "HandlerUploadFile"
