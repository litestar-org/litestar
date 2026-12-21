import re
from typing import Annotated, Any, Optional, Union

import pytest
from msgspec import UNSET, UnsetType

from litestar import Litestar, get
from litestar.di import NamedDependency, Provide
from litestar.exceptions import ImproperlyConfiguredException
from litestar.params import FromQuery, HeaderParameter, QueryParameter, SkipValidation
from litestar.status_codes import HTTP_200_OK, HTTP_400_BAD_REQUEST
from litestar.testing import create_test_client
from litestar.types import Empty, EmptyType


def test_params_default() -> None:
    test_path = "/test"

    @get(path=test_path)
    def test_method(
        page_size: Annotated[int, QueryParameter(name="pageSize", gt=0, le=100)] = 10,
    ) -> None:
        assert page_size

    with create_test_client(test_method) as client:
        response = client.get(f"{test_path}?pageSize=10")
        assert response.status_code == HTTP_200_OK

        response = client.get(f"{test_path}")
        assert response.status_code == HTTP_200_OK


@pytest.mark.parametrize("annotation", [Optional[int], Any])
def test_missing_parameter_without_default(annotation: Any) -> None:
    @get("/", sync_to_thread=False)
    def handler(value: Annotated[annotation, QueryParameter()]) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["detail"] == "Validation failed for GET /"
        assert response.json()["extra"] == [
            {"message": "Missing required query parameter", "key": "value", "source": "query"}
        ]


def test_optional_parameter_required_with_default() -> None:
    @get("/", sync_to_thread=False)
    def handler(value: Annotated[Optional[int], QueryParameter(required=True)] = 1) -> None:
        return None

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["detail"] == "Validation failed for GET /"
        assert response.json()["extra"] == [
            {"message": "Missing required query parameter", "key": "value", "source": "query"}
        ]


def test_parameter_not_required_receives_default() -> None:
    @get("/", sync_to_thread=False)
    def handler(value: Annotated[int, QueryParameter(required=False)] = 3) -> int:
        return value

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_200_OK
        assert response.json() == 3


def test_parameter_not_required_without_default_raises() -> None:
    @get("/", sync_to_thread=False)
    def handler(value: Annotated[int, QueryParameter(required=False)]) -> None:
        return None

    with pytest.raises(
        ImproperlyConfiguredException,
        match=re.escape(
            "[paths='/', handler='handler'] parameter 'value' of handler 'handler' declares the query parameter "
            "'value' not required but without a default"
        ),
    ):
        Litestar([handler])


def test_dependency_parameter_not_required_without_default_raises() -> None:
    def provide_value(value: Annotated[int, QueryParameter(required=False)]) -> int:
        return value

    @get("/", sync_to_thread=False, dependencies={"provided": Provide(provide_value, sync_to_thread=False)})
    def handler(provided: NamedDependency[int]) -> None:
        return None

    with pytest.raises(
        ImproperlyConfiguredException,
        match=re.escape(
            "[paths='/', handler='handler'] parameter 'value' of provider 'provided' declares the query parameter "
            "'value' not required but without a default"
        ),
    ):
        Litestar([handler])


@pytest.mark.parametrize(
    "annotation, default, sentinel",
    [
        (Union[int, EmptyType], Empty, "EmptyType"),
        (Union[int, UnsetType], UNSET, "UnsetType"),
        (EmptyType, Empty, "EmptyType"),
        (UnsetType, UNSET, "UnsetType"),
        (list[Union[int, EmptyType]], [], "EmptyType"),
        (Optional[list[Union[int, EmptyType]]], None, "EmptyType"),
    ],
)
def test_parameter_sentinel_type_raises(annotation: Any, default: Any, sentinel: str) -> None:
    @get("/", sync_to_thread=False)
    def handler(value: FromQuery[annotation] = default) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    with pytest.raises(
        ImproperlyConfiguredException,
        match=re.escape(
            "[paths='/', handler='handler'] parameter 'value' of handler 'handler' declares the query parameter "
            f"'value' with '{sentinel}' in its type, which is not supported"
        ),
    ):
        Litestar([handler])


def test_parameter_sentinel_type_with_skip_validation() -> None:
    @get("/", sync_to_thread=False)
    def handler(value: FromQuery[SkipValidation[Union[int, UnsetType, None]]] = None) -> str:
        return repr(value)

    with create_test_client(handler) as client:
        assert client.get("/").text == "None"
        assert client.get("/?value=1").text == "'1'"


def test_parameter_nested_unset_type() -> None:
    @get("/", sync_to_thread=False)
    def handler(value: FromQuery[list[Union[int, UnsetType]]] = []) -> list[Any]:
        return value

    with create_test_client(handler) as client:
        assert client.get("/?value=1").json() == [1]


@pytest.mark.parametrize("annotation", [Optional[int], SkipValidation[int]])
def test_parameter_unset_default_raises(annotation: Any) -> None:
    @get("/", sync_to_thread=False)
    def handler(value: FromQuery[annotation] = UNSET) -> None:  # pyright: ignore[reportInvalidTypeForm]
        return None

    with pytest.raises(
        ImproperlyConfiguredException,
        match=re.escape(
            "[paths='/', handler='handler'] parameter 'value' of handler 'handler' declares the query parameter "
            "'value' with the default 'UNSET', which is not supported"
        ),
    ):
        Litestar([handler])


def test_documentation_only_layer_parameter_unset_type() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> None:
        return None

    parameter = HeaderParameter(name="X-V", annotation=Union[int, UnsetType], documentation_only=True, required=False)
    with create_test_client(handler, parameters=[parameter]) as client:
        assert client.get("/").status_code == HTTP_200_OK
        assert client.get("/schema/openapi.json").status_code == HTTP_200_OK
