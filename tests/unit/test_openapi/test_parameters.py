import dataclasses
from typing import TYPE_CHECKING, Annotated, Any, NewType, Optional, cast
from uuid import UUID

import pytest

from litestar import Controller, Litestar, Router, get
from litestar._openapi.datastructures import OpenAPIContext
from litestar._openapi.parameters import create_parameters_for_handler
from litestar._openapi.schema_generation.examples import ExampleFactory
from litestar._openapi.typescript_converter.schema_parsing import is_schema_value
from litestar.datastructures import Headers
from litestar.di import NamedDependency, Provide
from litestar.enums import ParamType
from litestar.exceptions import LitestarDeprecationWarning
from litestar.openapi import OpenAPIConfig
from litestar.openapi.spec import Example, OpenAPI, Reference, Schema
from litestar.openapi.spec.enums import OpenAPIType
from litestar.params import (
    CookieParameter,
    FromCookie,
    FromHeader,
    FromPath,
    FromQuery,
    HeaderParameter,
    PathParameter,
    QueryParameter,
    QueryParams,
    RequestCookies,
)
from litestar.testing import create_test_client
from litestar.types import Scope
from litestar.utils import find_index
from tests.unit.test_openapi.utils import Gender, LuckyNumber

if TYPE_CHECKING:
    from litestar.openapi.spec.parameter import Parameter as OpenAPIParameter


def _create_parameters(app: Litestar, path: str) -> list["OpenAPIParameter"]:
    index = find_index(app.routes, lambda x: x.path_format == path)
    route = app.routes[index]
    route_handler = route.route_handler_map["GET"]  # type: ignore[union-attr]
    return create_parameters_for_handler(
        OpenAPIContext(
            openapi_config=OpenAPIConfig(title="Test API", version="1.0.0", create_examples=True), plugins=[]
        ),
        route_handler,
        route.path_parameters,
    )


def test_create_parameters(person_controller: type[Controller]) -> None:
    ExampleFactory.seed_random(10)

    parameters = _create_parameters(app=Litestar(route_handlers=[person_controller]), path="/{service_id}/person")
    assert len(parameters) == 10
    service_id, page, name, secret_header, cookie_value, page_size, lucky_number, gender, from_date, to_date = tuple(
        parameters
    )

    assert service_id.name == "service_id"
    assert service_id.param_in == ParamType.PATH
    assert is_schema_value(service_id.schema)
    assert service_id.schema.type == OpenAPIType.INTEGER
    assert service_id.required
    assert service_id.schema.examples

    assert page.param_in == ParamType.QUERY
    assert page.name == "page"
    assert is_schema_value(page.schema)
    assert page.schema.type == OpenAPIType.INTEGER
    assert page.required
    assert page.schema.examples

    assert page_size.param_in == ParamType.QUERY
    assert page_size.name == "pageSize"
    assert is_schema_value(page_size.schema)
    assert page_size.schema.type == OpenAPIType.INTEGER
    assert page_size.required
    assert page_size.description == "Page Size Description"
    assert page_size.examples
    assert page_size.schema.examples == [1]

    assert name.param_in == ParamType.QUERY
    assert name.name == "name"
    assert is_schema_value(name.schema)
    assert name.schema.one_of
    assert len(name.schema.one_of) == 3
    assert name.required
    assert name.schema.examples

    assert from_date.param_in == ParamType.QUERY
    assert from_date.name == "from_date"
    assert is_schema_value(from_date.schema)
    assert from_date.schema.one_of
    assert len(from_date.schema.one_of) == 4
    assert not from_date.required
    assert from_date.schema.examples

    assert to_date.param_in == ParamType.QUERY
    assert to_date.name == "to_date"
    assert is_schema_value(to_date.schema)
    assert to_date.schema.one_of
    assert len(to_date.schema.one_of) == 4
    assert not to_date.required
    assert to_date.schema.examples

    assert gender.param_in == ParamType.QUERY
    assert gender.name == "gender"
    assert is_schema_value(gender.schema)
    assert gender.schema == Schema(
        one_of=[
            Schema(
                all_of=[Reference(ref="#/components/schemas/tests_unit_test_openapi_utils_Gender")],
                examples=[Gender.ANY],
            ),
            Schema(
                type=OpenAPIType.ARRAY,
                items=Schema(
                    all_of=[Reference(ref="#/components/schemas/tests_unit_test_openapi_utils_Gender")],
                    examples=[Gender.MALE],
                ),
                examples=[[Gender.FEMALE]],
            ),
            Schema(type=OpenAPIType.NULL),
        ],
        examples=[Gender.MALE, [Gender.MALE, Gender.OTHER]],
    )
    assert not gender.required

    assert secret_header.param_in == ParamType.HEADER
    assert is_schema_value(secret_header.schema)
    assert secret_header.schema.type == OpenAPIType.STRING
    assert secret_header.required
    assert secret_header.schema.examples

    assert cookie_value.param_in == ParamType.COOKIE
    assert is_schema_value(cookie_value.schema)
    assert cookie_value.schema.type == OpenAPIType.INTEGER
    assert cookie_value.required
    assert cookie_value.schema.examples

    assert lucky_number.param_in == ParamType.QUERY
    assert lucky_number.name == "lucky_number"
    assert is_schema_value(lucky_number.schema)
    assert lucky_number.schema == Schema(
        one_of=[
            Reference(ref="#/components/schemas/tests_unit_test_openapi_utils_LuckyNumber"),
            Schema(type=OpenAPIType.NULL),
        ],
        examples=[LuckyNumber.SEVEN],
    )
    assert not lucky_number.required


def test_deduplication_for_param_where_key_and_type_are_equal() -> None:
    class BaseDep:
        def __init__(self, query_param: FromQuery[str]) -> None: ...

    class ADep(BaseDep): ...

    class BDep(BaseDep): ...

    async def c_dep(other_param: FromQuery[float]) -> float:
        return other_param

    async def d_dep(other_param: FromQuery[float]) -> float:
        return other_param

    @get(
        "/test",
        dependencies={
            "a": Provide(ADep, sync_to_thread=False),
            "b": Provide(BDep, sync_to_thread=False),
            "c": Provide(c_dep),
            "d": Provide(d_dep),
        },
    )
    def handler(
        a: NamedDependency[ADep],
        b: NamedDependency[BDep],
        c: NamedDependency[float],
        d: NamedDependency[float],
    ) -> str:
        return "OK"

    app = Litestar(route_handlers=[handler])
    assert isinstance(app.openapi_schema, OpenAPI)
    open_api_path_item = app.openapi_schema.paths["/test"]  # type: ignore[index]
    open_api_parameters = open_api_path_item.get.parameters  # type: ignore[union-attr]
    assert len(open_api_parameters) == 2  # type: ignore[arg-type]
    assert {p.name for p in open_api_parameters} == {"query_param", "other_param"}  # type: ignore[union-attr]


def test_dependency_params_in_docs_if_dependency_provided() -> None:
    async def produce_dep(param: FromQuery[str]) -> int:
        return 13

    @get(dependencies={"dep": Provide(produce_dep)})
    def handler(dep: NamedDependency[Optional[int]]) -> None:
        return None

    app = Litestar(route_handlers=[handler])
    param_name_set = {p.name for p in cast("OpenAPI", app.openapi_schema).paths["/"].get.parameters}  # type: ignore[index, redundant-cast, union-attr]
    assert "dep" not in param_name_set
    assert "param" in param_name_set


def test_dependency_not_in_doc_params_if_not_provided() -> None:
    @get()
    def handler(dep: NamedDependency[Optional[int]] = None) -> None:
        return None

    app = Litestar(route_handlers=[handler])
    assert cast("OpenAPI", app.openapi_schema).paths["/"].get.parameters is None  # type: ignore[index, redundant-cast, union-attr]


def test_non_dependency_in_doc_params_if_not_provided() -> None:
    @get()
    def handler(param: FromQuery[Optional[int]]) -> None:
        return None

    app = Litestar(route_handlers=[handler])
    param_name_set = {p.name for p in cast("OpenAPI", app.openapi_schema).paths["/"].get.parameters}  # type: ignore[index, redundant-cast, union-attr]
    assert "param" in param_name_set


def test_deprecated_request_values_are_not_documented() -> None:
    @get("/")
    async def handler(
        headers: Headers, query: QueryParams, cookies: RequestCookies, scope: Scope, page: FromQuery[int]
    ) -> None: ...

    with pytest.warns(LitestarDeprecationWarning, match="which are deprecated"):
        app = Litestar([handler])

    assert [parameter.name for parameter in _create_parameters(app=app, path="/")] == ["page"]


def test_layered_parameters() -> None:
    class MyController(Controller):
        path = "/controller"
        parameters = {
            "controller1": QueryParameter(lt=100),
            "controller2": QueryParameter(annotation=str, name="controller3"),
        }

        @get("/{local:int}")
        def my_handler(
            self,
            local: FromPath[int],
            controller1: FromQuery[int],
            router1: FromQuery[str],
            router2: FromHeader[float],
            app1: FromCookie[str],
            app2: FromQuery[list[str]],
            controller2: Annotated[float, QueryParameter(ge=5.0)],
        ) -> dict:
            return {}

    router = Router(
        path="/router",
        route_handlers=[MyController],
        parameters={
            "router1": QueryParameter(annotation=str, pattern="^[a-zA-Z]$"),
            "router2": HeaderParameter(annotation=float, multiple_of=5.0, name="router3"),
        },
    )

    parameters = _create_parameters(
        app=Litestar(
            route_handlers=[router],
            parameters={
                "app1": CookieParameter(annotation=str, name="app4"),
                "app2": QueryParameter(annotation=list[str], min_items=2),
                "app3": QueryParameter(annotation=bool, required=False),
            },
        ),
        path="/router/controller/{local}",
    )
    controller1, router1, router3, app4, app2, app3, local, controller2 = tuple(parameters)

    assert app4.param_in == ParamType.COOKIE
    assert app4.schema.type == OpenAPIType.STRING  # type: ignore[union-attr]
    assert app4.required
    assert app4.schema.examples  # type: ignore[union-attr]

    assert app2.param_in == ParamType.QUERY
    assert app2.schema.type == OpenAPIType.ARRAY  # type: ignore[union-attr]
    assert app2.required
    assert app2.schema.examples  # type: ignore[union-attr]

    assert app3.param_in == ParamType.QUERY
    assert app3.schema.type == OpenAPIType.BOOLEAN  # type: ignore[union-attr]
    assert not app3.required
    assert app3.schema.examples  # type: ignore[union-attr]

    assert router1.param_in == ParamType.QUERY
    assert router1.schema.type == OpenAPIType.STRING  # type: ignore[union-attr]
    assert router1.required
    assert router1.schema.pattern == "^[a-zA-Z]$"  # type: ignore[union-attr]
    assert router1.schema.examples  # type: ignore[union-attr]

    assert router3.param_in == ParamType.HEADER
    assert router3.schema.type == OpenAPIType.NUMBER  # type: ignore[union-attr]
    assert router3.required
    assert router3.schema.multiple_of == 5.0  # type: ignore[union-attr]
    assert router3.schema.examples  # type: ignore[union-attr]

    assert controller1.param_in == ParamType.QUERY
    assert controller1.schema.type == OpenAPIType.INTEGER  # type: ignore[union-attr]
    assert controller1.required
    assert controller1.schema.exclusive_maximum == 100.0  # type: ignore[union-attr]
    assert controller1.schema.examples  # type: ignore[union-attr]

    assert controller2.param_in == ParamType.QUERY
    assert controller2.schema.type == OpenAPIType.NUMBER  # type: ignore[union-attr]
    assert controller2.required
    assert controller2.schema.minimum == 5.0  # type: ignore[union-attr]
    assert controller2.schema.examples  # type: ignore[union-attr]

    assert local.param_in == ParamType.PATH
    assert local.schema.type == OpenAPIType.INTEGER  # type: ignore[union-attr]
    assert local.required
    assert local.schema.examples  # type: ignore[union-attr]


def test_sequence_layer_parameters() -> None:
    @get("/")
    def handler(limit: FromQuery[int], size: Annotated[int, QueryParameter(name="page-size", le=10)]) -> None:
        return None

    router = Router(
        "/",
        route_handlers=[handler],
        parameters=[
            QueryParameter(name="limit", annotation=int, ge=1),
            QueryParameter(name="page-size", annotation=int, ge=1, le=100),
            HeaderParameter(name="X-Token", annotation=str),
        ],
    )
    parameters = Litestar([router]).openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]

    assert {(parameter["in"], parameter["name"]): parameter["schema"] for parameter in parameters} == {
        ("query", "limit"): {"type": "integer", "minimum": 1.0},
        ("query", "page-size"): {"type": "integer", "maximum": 10.0},
        ("header", "X-Token"): {"type": "string"},
    }


def test_layer_parameter_bound_by_marker_documents_handler_default() -> None:
    @get("/")
    def handler(layer_param: FromQuery[int] = 5) -> None:
        return None

    app = Litestar(route_handlers=[handler], parameters={"layer_param": QueryParameter(annotation=int)})
    (parameter,) = app.openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]

    assert parameter["name"] == "layer_param"
    assert parameter["required"] is False
    assert parameter["schema"]["default"] == 5


@pytest.mark.parametrize(
    "layer_parameter",
    [
        pytest.param(QueryParameter(lt=100, description="Limit"), id="layer-description"),
        pytest.param(QueryParameter(annotation=int, lt=100), id="no-layer-description"),
    ],
)
def test_handler_marker_setting_documentation_field_replaces_layer_parameter(layer_parameter: Any) -> None:
    @get("/")
    def handler(limit: Annotated[int, QueryParameter(description="Page size")]) -> None:
        return None

    router = Router("/", route_handlers=[handler], parameters={"limit": layer_parameter})
    (parameter,) = Litestar([router]).openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]

    assert parameter["description"] == "Page size"
    assert "exclusiveMaximum" not in parameter["schema"]


def test_documentation_only_parameter_documents_constraint() -> None:
    @get("/")
    def handler() -> None:
        return None

    app = Litestar(
        route_handlers=[handler],
        parameters={"limit": QueryParameter(annotation=int, gt=3, documentation_only=True)},
    )
    (parameter,) = app.openapi_schema.to_schema()["paths"]["/"]["get"]["parameters"]

    assert parameter["schema"]["exclusiveMinimum"] == 3


def test_parameters_of_provider_handler_does_not_use_not_documented() -> None:
    async def provide_limit(limit: FromQuery[int]) -> int:
        return limit

    @get("/", dependencies={"limit": Provide(provide_limit)})
    def handler() -> None:
        return None

    app = Litestar(route_handlers=[handler])

    assert "parameters" not in app.openapi_schema.to_schema()["paths"]["/"]["get"]


def test_parameter_examples() -> None:
    @get(path="/")
    async def index(
        text: Annotated[str, QueryParameter(examples=[Example(value="example value", summary="example summary")])],
    ) -> str:
        return text

    with create_test_client(
        route_handlers=[index], openapi_config=OpenAPIConfig(title="Test API", version="1.0.0")
    ) as client:
        response = client.get("/schema/openapi.json")
        assert response.json()["paths"]["/"]["get"]["parameters"][0]["examples"] == {
            "text-example-1": {"summary": "example summary", "value": "example value"}
        }


def test_parameter_schema_extra() -> None:
    @get()
    async def handler(
        query1: Annotated[
            str,
            QueryParameter(
                schema_extra={
                    "schema_not": Schema(
                        any_of=[
                            Schema(type=OpenAPIType.STRING, pattern=r"^somePrefix:.*$"),
                            Schema(type=OpenAPIType.STRING, enum=["denied", "values"]),
                        ]
                    ),
                }
            ),
        ],
        query2: Annotated[
            Gender,
            QueryParameter(description="gender description", schema_extra={"format": "foo"}, schema_component_key="q2"),
        ],
        query3: Annotated[Gender, QueryParameter(schema_extra={"format": "bar"}, schema_component_key="q3")],
    ) -> Any:
        return query1

    @get()
    async def error_handler(query1: Annotated[str, QueryParameter(schema_extra={"invalid": "dummy"})]) -> Any:
        return query1

    # Success
    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()
    assert schema["paths"]["/"]["get"]["parameters"][0]["schema"]["not"] == {
        "anyOf": [
            {"type": "string", "pattern": r"^somePrefix:.*$"},
            {"type": "string", "enum": ["denied", "values"]},
        ]
    }
    assert schema["paths"]["/"]["get"]["parameters"][1]["schema"] == {
        "allOf": [{"$ref": "#/components/schemas/q2"}],
        "description": "gender description",
        "format": "foo",
    }
    assert schema["paths"]["/"]["get"]["parameters"][1]["description"] == "gender description"
    assert schema["paths"]["/"]["get"]["parameters"][2]["schema"] == {
        "allOf": [{"$ref": "#/components/schemas/q3"}],
        "format": "bar",
    }
    assert schema["paths"]["/"]["get"]["parameters"][2]["description"] == Gender.__doc__

    # Attempt to pass invalid key
    app = Litestar([error_handler])
    with pytest.raises(ValueError) as e:
        app.openapi_schema
    assert str(e.value).startswith("`schema_extra` declares key")


def test_uuid_path_description_generation() -> None:
    # https://github.com/litestar-org/litestar/issues/2967
    @get("str/{id:str}")
    async def str_path(id: Annotated[str, PathParameter(description="String ID")]) -> str:
        return id

    @get("uuid/{id:uuid}")
    async def uuid_path(id: Annotated[UUID, PathParameter(description="UUID ID")]) -> UUID:
        return id

    with create_test_client(
        [str_path, uuid_path], openapi_config=OpenAPIConfig(title="Test API", version="1.0.0")
    ) as client:
        response = client.get("/schema/openapi.json")
        assert response.json()["paths"]["/str/{id}"]["get"]["parameters"][0]["description"] == "String ID"
        assert response.json()["paths"]["/uuid/{id}"]["get"]["parameters"][0]["description"] == "UUID ID"


def test_unwrap_new_type() -> None:
    FancyString = NewType("FancyString", str)

    @get("/{path_param:str}")
    async def handler(
        param: FromQuery[FancyString],
        optional_param: FromQuery[Optional[FancyString]],
        path_param: FromPath[FancyString],
    ) -> FancyString:
        return FancyString("")

    app = Litestar([handler])
    assert app.openapi_schema.paths["/{path_param}"].get.parameters[0].schema.type == OpenAPIType.STRING  # type: ignore[index, union-attr]
    assert app.openapi_schema.paths["/{path_param}"].get.parameters[1].schema.type == [  # type: ignore[index, union-attr]
        OpenAPIType.STRING,
        OpenAPIType.NULL,
    ]
    assert app.openapi_schema.paths["/{path_param}"].get.parameters[2].schema.type == OpenAPIType.STRING  # type: ignore[index, union-attr]
    assert (
        app.openapi_schema.paths["/{path_param}"].get.responses["200"].content["application/json"].schema.type  # type: ignore[index, union-attr]
        == OpenAPIType.STRING
    )


def test_unwrap_nested_new_type() -> None:
    FancyString = NewType("FancyString", str)
    FancierString = NewType("FancierString", FancyString)

    @get("/")
    async def handler(
        param: FromQuery[FancierString],
    ) -> None:
        return None

    app = Litestar([handler])
    assert app.openapi_schema.paths["/"].get.parameters[0].schema.type == OpenAPIType.STRING  # type: ignore[index, union-attr]


def test_unwrap_annotated_new_type() -> None:
    FancyString = NewType("FancyString", str)

    @dataclasses.dataclass
    class TestModel:
        param: Annotated[FancyString, "foo"]

    @get("/")
    async def handler(
        param: FromQuery[TestModel],
    ) -> None:
        return None

    app = Litestar([handler])

    testmodel_schema_name = app.openapi_schema.paths["/"].get.parameters[0].schema.value  # type: ignore[index, union-attr]
    assert app.openapi_schema.components.schemas[testmodel_schema_name].properties["param"].type == OpenAPIType.STRING  # type: ignore[index, union-attr]


def test_query_param_only_properties() -> None:
    # https://github.com/litestar-org/litestar/issues/3908
    @get("/{path_param:str}")
    def handler(
        path_param: FromPath[str],
        query_param: FromQuery[str],
        header_param: FromHeader[str],
        cookie_param: FromCookie[str],
    ) -> None:
        pass

    app = Litestar([handler])
    params = {p.name: p for p in app.openapi_schema.paths["/{path_param}"].get.parameters}  # type: ignore[union-attr, index]

    for key in ["path_param", "header_param", "cookie_param"]:
        schema = params[key].to_schema()
        assert "allowEmptyValue" not in schema
        assert "allowReserved" not in schema

    assert params["query_param"].to_schema() == {
        "name": "query_param",
        "in": "query",
        "schema": {"type": "string"},
        "required": True,
        "deprecated": False,
        "allowEmptyValue": False,
        "allowReserved": False,
    }


def test_not_included_in_schema_parameter() -> None:
    @get("/handler")
    async def handler(param: Annotated[str, QueryParameter(include_in_schema=False)]) -> None:
        pass

    with create_test_client(handler) as client:
        response = client.get("/schema/openapi.json")

        response_json = response.json()
        handler_schema = response_json["paths"]["/handler"]["get"]
        assert "parameters" not in handler_schema


def test_two_parameters_but_one_not_included_in_schema() -> None:
    @get("/handler")
    def handler(param1: FromQuery[str], param2: Annotated[str, QueryParameter(include_in_schema=False)]) -> None:
        pass

    with create_test_client(handler) as client:
        response = client.get("/schema/openapi.json")

        response_json = response.json()
        handler_schema = response_json["paths"]["/handler"]["get"]
        assert "parameters" in handler_schema

        parameter_names = {param["name"] for param in handler_schema["parameters"]}
        assert "param1" in parameter_names
        assert "param2" not in parameter_names


@pytest.mark.parametrize(
    ("annotation", "default", "expected_required"),
    [
        pytest.param(Optional[int], ..., True, id="nullable-no-default-is-required"),
        pytest.param(Optional[int], None, False, id="nullable-with-default-is-not-required"),
        pytest.param(int, ..., True, id="non-nullable-no-default-is-required"),
        pytest.param(int, 0, False, id="non-nullable-with-default-is-not-required"),
    ],
)
def test_nullable_query_param_required(annotation: Any, default: Any, expected_required: bool) -> None:
    # https://github.com/litestar-org/litestar/issues/4673
    if default is ...:

        @get("/test")
        def handler(param: FromQuery[annotation]) -> None:  # pyright: ignore[reportInvalidTypeForm]
            pass
    else:

        @get("/test")
        def handler(param: FromQuery[annotation] = default) -> None:  # pyright: ignore[reportInvalidTypeForm]
            pass

    with create_test_client(handler) as client:
        path_item = client.app.openapi_schema.paths["/test"]  # type: ignore[index]
        params = {p.name: p for p in (path_item.get.parameters or [])}  # type: ignore[union-attr]
        param = params["param"]
        assert not isinstance(param, Reference)
        assert param.required is expected_required


@pytest.mark.parametrize(
    "annotation, param_in",
    [(FromQuery[str], ParamType.QUERY), (FromHeader[str], ParamType.HEADER), (FromCookie[str], ParamType.COOKIE)],
)
def test_marker_named_like_path_param_documented_at_own_location(annotation: Any, param_in: ParamType) -> None:
    @get("/{value:str}", sync_to_thread=False)
    def handler(value: annotation) -> None:  # pyright: ignore
        return None

    parameters = _create_parameters(app=Litestar(route_handlers=[handler]), path="/{value}")

    assert {(parameter.name, parameter.param_in) for parameter in parameters} == {
        ("value", param_in),
        ("value", ParamType.PATH),
    }


def test_dependency_marker_named_like_path_param_documented_at_own_location() -> None:
    async def provide_value(value: FromQuery[str]) -> str:
        return value

    @get("/{value:str}", dependencies={"provided": provide_value}, sync_to_thread=False)
    def handler(provided: NamedDependency[str]) -> str:
        return provided

    parameters = _create_parameters(app=Litestar(route_handlers=[handler]), path="/{value}")

    assert {(parameter.name, parameter.param_in) for parameter in parameters} == {
        ("value", ParamType.QUERY),
        ("value", ParamType.PATH),
    }


def test_explicit_path_param_excluded_from_routes_without_placeholder() -> None:
    """A handler annotated with FromPath but registered against multiple paths must
    only advertise the path parameter on routes whose URL actually contains the
    placeholder. Otherwise the schema would describe an in-path parameter for a URL
    that has no such placeholder.
    """

    @get(path=["/", "/{message:str}"], sync_to_thread=False)
    def handler(message: FromPath[Optional[str]] = None) -> str:
        return message or ""

    with create_test_client(handler) as client:
        response = client.get("/schema/openapi.json")
        paths = response.json()["paths"]

        # the placeholder-less route has no parameters at all
        assert "parameters" not in paths["/"]["get"]

        # the route with the placeholder advertises the path parameter
        parameters = paths["/{message}"]["get"]["parameters"]
        assert len(parameters) == 1
        assert parameters[0]["in"] == ParamType.PATH
        assert parameters[0]["name"] == "message"


def test_explicit_path_param_with_alias_excluded_when_alias_not_in_path() -> None:
    """When the handler aliases a path parameter via ``PathParameter(name=...)``, the
    alias is what matters for the URL. The aliased path parameter must:
    - be omitted from routes whose URL doesn't contain the alias placeholder, and
    - appear under the alias on routes that do contain it (without being duplicated by
      the ``unconsumed_path_parameters`` stub injection).
    """

    @get(path=["/", "/{aliased:str}"], sync_to_thread=False)
    def handler(local: Annotated[Optional[str], PathParameter(name="aliased")] = None) -> str:
        return local or ""

    with create_test_client(handler) as client:
        response = client.get("/schema/openapi.json")
        paths = response.json()["paths"]

        assert "parameters" not in paths["/"]["get"]
        parameters = paths["/{aliased}"]["get"]["parameters"]
        assert len(parameters) == 1
        assert parameters[0]["in"] == ParamType.PATH
        assert parameters[0]["name"] == "aliased"

        # routing also works for the aliased path parameter
        assert client.get("/foo").text == "foo"
        assert client.get("/").text == ""


def test_reference_parameter_keeps_component_description_when_wrapper_has_none() -> None:
    @get("/genders")
    async def handler(gender: Annotated[Gender, QueryParameter(title="The gender")]) -> Any:
        return gender

    parameters = _create_parameters(app=Litestar(route_handlers=[handler]), path="/genders")

    assert parameters[0].description == Gender.__doc__
