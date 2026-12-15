import pickle
from collections.abc import Generator
from copy import deepcopy
from dataclasses import dataclass
from typing import Annotated, Any, Optional

import pytest

from litestar import Controller, Litestar, MediaType, get, post
from litestar.di import NamedDependency, Provide
from litestar.di.exceptions import MissingProviderError
from litestar.enums import RequestEncodingType
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi.spec import Example
from litestar.params import (
    Body,
    CookieParameter,
    FromQuery,
    HeaderParameter,
    KwargDefinition,
    PathParameter,
    QueryParameter,
    SkipValidation,
)
from litestar.status_codes import HTTP_200_OK, HTTP_201_CREATED, HTTP_400_BAD_REQUEST
from litestar.testing import TestClient, create_test_client

pytestmark = pytest.mark.filterwarnings("ignore::litestar.exceptions.LitestarDeprecationWarning")


def test_parsing_of_parameter_as_annotated() -> None:
    @get(path="/")
    def handler(param: Annotated[str, QueryParameter(min_length=1)]) -> str:
        return param

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_400_BAD_REQUEST

        response = client.get("/?param=a")
        assert response.status_code == HTTP_200_OK


def test_parsing_of_body_as_annotated() -> None:
    @post(path="/")
    def handler(data: Annotated[list[str], Body(min_items=1)]) -> list[str]:
        return data

    with create_test_client(handler) as client:
        response = client.post("/", json=[])
        assert response.status_code == HTTP_400_BAD_REQUEST

        response = client.post("/", json=["a"])
        assert response.status_code == HTTP_201_CREATED


def test_parsing_of_dependency_as_annotated() -> None:
    @get(path="/", dependencies={"dep": Provide(lambda: None, sync_to_thread=False)})
    def handler(dep: NamedDependency[None]) -> None:
        return dep

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.text == "null"


@pytest.mark.parametrize("dependency_default", [None, 13])
def test_dependency_defaults(dependency_default: Any) -> None:
    @get("/")
    def handler(value: NamedDependency[Optional[int]] = dependency_default) -> dict[str, Optional[int]]:
        return {"value": value}

    with create_test_client(route_handlers=[handler]) as client:
        resp = client.get("/")
        assert resp.json() == {"value": dependency_default}


def test_dependency_non_optional_with_default() -> None:
    @get("/")
    def handler(value: NamedDependency[int] = 13) -> dict[str, int]:
        return {"value": value}

    with create_test_client(route_handlers=[handler]) as client:
        resp = client.get("/")
        assert resp.json() == {"value": 13}


def test_dependency_no_default() -> None:
    @get(dependencies={"value": Provide(lambda: 13, sync_to_thread=False)})
    def test(value: NamedDependency[int]) -> dict[str, int]:
        return {"value": value}

    with create_test_client(route_handlers=[test]) as client:
        resp = client.get("/")
    assert resp.json() == {"value": 13}


def test_dependency_not_provided_and_no_default() -> None:
    @get()
    def test(value: NamedDependency[int]) -> dict[str, int]:
        return {"value": value}

    with pytest.raises(MissingProviderError, match="has no provider for dependency 'value'"):
        Litestar(route_handlers=[test])


def test_dependency_provided_on_controller() -> None:
    """Ensures that we don't only consider the handler's dependencies when checking that an explicit non-optional
    dependency has been provided.
    """

    class C(Controller):
        path = ""
        dependencies = {"value": Provide(lambda: 13, sync_to_thread=False)}

        @get()
        def test(self, value: NamedDependency[int]) -> dict[str, int]:
            return {"value": value}

    with create_test_client(route_handlers=[C]) as client:
        resp = client.get("/")
    assert resp.json() == {"value": 13}


def test_dependency_skip_validation_with_default() -> None:
    @get("/skipped")
    def skipped(value: NamedDependency[SkipValidation[int]] = 1) -> dict[str, int]:
        return {"value": value}

    with create_test_client(route_handlers=[skipped]) as client:
        skipped_resp = client.get("/skipped")
        assert skipped_resp.status_code == HTTP_200_OK
        assert skipped_resp.json() == {"value": 1}


def test_skip_validation_alone_is_not_a_declaration() -> None:
    # 'SkipValidation' does not declare a parameter source, so a param annotated with
    # only it should raise the same error as one without any marker
    @get("/")
    def handler(value: SkipValidation[int]) -> dict[str, int]:
        return {"value": value}

    with pytest.raises(ImproperlyConfiguredException, match="Missing declaration for parameter 'value'"):
        Litestar(route_handlers=[handler])


def test_dependency_default_is_not_treated_as_query_parameter() -> None:
    @get("/")
    def handler(value: NamedDependency[int] = 42) -> dict[str, int]:
        return {"value": value}

    with create_test_client(route_handlers=[handler]) as client:
        schema_resp = client.get("/schema/openapi.json")
        assert schema_resp.status_code == HTTP_200_OK
        operation = schema_resp.json()["paths"]["/"]["get"]
        # the dependency must not appear as any kind of HTTP parameter
        assert "parameters" not in operation


def test_dependency_default_does_not_collide_with_query_param_of_same_name() -> None:
    """A query parameter on a handler can share a name with a dependency-with-default
    declared on a downstream provider, without the dependency's default leaking into
    the handler's query parameter.
    """

    def provide_value(value: NamedDependency[int] = 7) -> int:
        return value * 10

    @get("/", dependencies={"computed": Provide(provide_value, sync_to_thread=False)})
    def handler(computed: NamedDependency[int]) -> dict[str, int]:
        return {"computed": computed}

    with create_test_client(route_handlers=[handler]) as client:
        resp = client.get("/")
        assert resp.status_code == HTTP_200_OK
        assert resp.json() == {"computed": 70}


def test_dependency_nested_sequence() -> None:
    class Obj:
        def __init__(self, seq: list[str]) -> None:
            self.seq = seq

    async def provides_obj(seq: FromQuery[list[str]]) -> Obj:
        return Obj(seq)

    @get("/obj")
    def get_obj(obj: NamedDependency[Obj]) -> list[str]:
        return obj.seq

    @get("/seq")
    def get_seq(seq: FromQuery[list[str]]) -> list[str]:
        return seq

    with create_test_client(
        route_handlers=[get_obj, get_seq],
        dependencies={"obj": Provide(provides_obj)},
    ) as client:
        seq = ["a", "b", "c"]
        resp = client.get("/seq", params={"seq": seq})
        assert resp.json() == ["a", "b", "c"]
        resp = client.get("/obj", params={"seq": seq})
        assert resp.json() == ["a", "b", "c"]


def test_regex_validation() -> None:
    # https://github.com/litestar-org/litestar/issues/1860
    @get(path="/val_regex", media_type=MediaType.TEXT)
    async def regex_val(text: Annotated[str, QueryParameter(title="a or b", pattern="[a|b]")]) -> str:
        return f"str: {text}"

    with create_test_client(route_handlers=[regex_val]) as client:
        for letter in ("a", "b"):
            response = client.get(f"/val_regex?text={letter}")
            assert response.status_code == HTTP_200_OK
            assert response.text == f"str: {letter}"

        response = client.get("/val_regex?text=c")
        assert response.status_code == HTTP_400_BAD_REQUEST


@pytest.fixture(name="optional_no_default_client")
def optional_no_default_client_fixture() -> Generator[TestClient, None, None]:
    @get("/optional-no-default")
    def handle_optional(key: FromQuery[Optional[str]]) -> dict[str, Optional[str]]:
        return {"key": key}

    @get("/optional-annotated-no-default")
    def handle_optional_annotated(
        param: Annotated[Optional[str], QueryParameter(name="key")],
    ) -> dict[str, Optional[str]]:
        return {"key": param}

    with create_test_client(route_handlers=[handle_optional, handle_optional_annotated], openapi_config=None) as client:
        yield client


def test_optional_query_parameter_consistency_no_default_queried_without_param(
    optional_no_default_client: TestClient,
) -> None:
    assert optional_no_default_client.get("/optional-no-default", params={}).status_code == HTTP_400_BAD_REQUEST
    assert (
        optional_no_default_client.get("/optional-annotated-no-default", params={}).status_code == HTTP_400_BAD_REQUEST
    )


def test_optional_query_parameter_consistency_no_default_queried_with_expected_param(
    optional_no_default_client: TestClient,
) -> None:
    assert optional_no_default_client.get("/optional-no-default", params={"key": "a"}).json() == {"key": "a"}
    assert optional_no_default_client.get("/optional-annotated-no-default", params={"key": "a"}).json() == {"key": "a"}


def test_optional_query_parameter_consistency_no_default_queried_with_other_param(
    optional_no_default_client: TestClient,
) -> None:
    assert (
        optional_no_default_client.get("/optional-no-default", params={"param": "a"}).status_code
        == HTTP_400_BAD_REQUEST
    )
    assert (
        optional_no_default_client.get("/optional-annotated-no-default", params={"param": "a"}).status_code
        == HTTP_400_BAD_REQUEST
    )


@pytest.fixture(name="optional_default_client")
def optional_default_client_fixture() -> Generator[TestClient, None, None]:
    @get("/optional-default")
    def handle_default(key: FromQuery[Optional[str]] = None) -> dict[str, Optional[str]]:
        return {"key": key}

    @get("/optional-annotated-default")
    def handle_default_annotated(
        param: Annotated[Optional[str], QueryParameter(name="key")] = None,
    ) -> dict[str, Optional[str]]:
        return {"key": param}

    with create_test_client(route_handlers=[handle_default, handle_default_annotated], openapi_config=None) as client:
        yield client


def test_optional_query_parameter_consistency_with_default_queried_without_param(
    optional_default_client: TestClient,
) -> None:
    assert optional_default_client.get("/optional-default", params={}).json() == {"key": None}
    assert optional_default_client.get("/optional-annotated-default", params={}).json() == {"key": None}


def test_optional_query_parameter_consistency_with_default_queried_with_expected_param(
    optional_default_client: TestClient,
) -> None:
    assert optional_default_client.get("/optional-default", params={"key": "a"}).json() == {"key": "a"}
    assert optional_default_client.get("/optional-annotated-default", params={"key": "a"}).json() == {"key": "a"}


def test_optional_query_parameter_consistency_with_default_queried_with_other_param(
    optional_default_client: TestClient,
) -> None:
    assert optional_default_client.get("/optional-default", params={"param": "a"}).json() == {"key": None}
    assert optional_default_client.get("/optional-annotated-default", params={"abc": "xyz"}).json() == {"key": None}
    assert optional_default_client.get("/optional-annotated-default", params={"param": "a"}).json() == {"key": None}


def test_not_included_in_schema_param_as_annotated() -> None:
    @get(path="/")
    def handler(param: Annotated[str, QueryParameter(include_in_schema=True)]) -> str:
        return param

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_400_BAD_REQUEST

        response = client.get("/?param=a")
        assert response.status_code == HTTP_200_OK
        assert response.text == "a"


def test_not_included_in_schema_param_as_default() -> None:
    @get(path="/")
    def handler(param: Annotated[str, QueryParameter(include_in_schema=True)]) -> str:
        return param

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_400_BAD_REQUEST

        response = client.get("/?param=a")
        assert response.status_code == HTTP_200_OK
        assert response.text == "a"


def test_not_included_in_schema_param_with_default_value() -> None:
    @get(path="/")
    def handler(param: Annotated[str, QueryParameter(include_in_schema=True)] = "b") -> str:
        return param

    with create_test_client(handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_200_OK
        assert response.text == "b"


def test_marker_deep_copied_and_pickled_after_use() -> None:
    marker = QueryParameter(min_length=1)

    @get(path="/")
    def handler(param: Annotated[str, marker]) -> str:
        return param

    with create_test_client(handler) as client:
        assert client.get("/?param=a").status_code == HTTP_200_OK

    assert deepcopy(marker) == marker
    assert pickle.loads(pickle.dumps(marker)) == marker


@pytest.mark.parametrize(
    "marker",
    [
        QueryParameter(),
        QueryParameter(name="x", gt=3),
        HeaderParameter(name="y", examples=[Example(value=1)]),
        CookieParameter(name="z"),
        PathParameter(min_length=1),
        Body(title="foo", media_type=RequestEncodingType.URL_ENCODED),
    ],
)
def test_marker_hash(marker: Any) -> None:
    assert hash(marker) == hash(deepcopy(marker))
    assert marker == deepcopy(marker)


def test_kwarg_definition_repr_omits_defaults() -> None:
    assert repr(KwargDefinition()) == "KwargDefinition()"
    assert repr(QueryParameter(ge=3, name="foo")) == "QueryParameter(ge=3, name='foo')"
    assert repr(Body(title="foo")) == "BodyKwarg(title='foo')"


def test_kwarg_definition_subclass_repr() -> None:
    @dataclass(frozen=True)
    class Custom(QueryParameter):
        scope: str = "foo"

    class WithRepr(QueryParameter):
        def __repr__(self) -> str:
            return "custom"

    class Child(WithRepr):
        pass

    assert repr(Custom(ge=1)) == f"{Custom.__qualname__}(ge=1)"
    assert repr(Child()) == "custom"
