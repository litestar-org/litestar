from enum import Enum, StrEnum
from typing import Any, AnyStr, Literal

import pytest
from typing_extensions import TypeAliasType

from litestar import Litestar, MediaType, get
from litestar.testing import create_test_client
from tests.models import DataclassPerson


class MyEnum(Enum):
    first = 1


class MyBytes(bytes): ...


class CustomStrEnum(StrEnum):
    foo = "FOO"


StrAlias = TypeAliasType("StrAlias", str)
DictAlias = TypeAliasType("DictAlias", dict)


@pytest.mark.parametrize(
    "annotation, expected_media_type",
    (
        (str, MediaType.TEXT),
        (bytes, MediaType.TEXT),
        (AnyStr, MediaType.TEXT),
        (MyBytes, MediaType.TEXT),
        (CustomStrEnum, MediaType.TEXT),
        (Literal["a"], MediaType.TEXT),
        (Literal["a", "b"], MediaType.TEXT),
        (Literal["a", 1], MediaType.JSON),
        (Literal[1, 2], MediaType.JSON),
        (MyEnum, MediaType.JSON),
        (dict, MediaType.JSON),
        (DataclassPerson, MediaType.JSON),
        (StrAlias, MediaType.TEXT),
        (DictAlias, MediaType.JSON),
    ),
)
def test_media_type_inference(annotation: Any, expected_media_type: MediaType) -> None:
    @get("/")
    def handler() -> annotation:  # pyright: ignore[reportInvalidTypeForm]
        return None

    app = Litestar(route_handlers=[handler])
    resolved_handler = app.route_handler_method_map["/"]["GET"]
    assert resolved_handler.media_type == expected_media_type  # type: ignore[attr-defined]


def test_str_literal_return_is_sent_as_text() -> None:
    @get("/")
    def handler() -> Literal["enabled", "disabled"]:
        return "enabled"

    with create_test_client([handler]) as client:
        response = client.get("/")
        assert response.headers["content-type"] == "text/plain; charset=utf-8"
        assert response.content == b"enabled"

        responses = client.app.openapi_schema.paths["/"].get.responses  # type: ignore[index, union-attr]
        assert list(responses["200"].content) == ["text/plain"]  # type: ignore[index, union-attr, arg-type]
