import warnings
from typing import Annotated, Any

import pytest

from litestar import Controller, Litestar, Router, WebSocket, asgi, get, websocket
from litestar.di import NamedDependency, Provider
from litestar.exceptions import ImproperlyConfiguredException, LitestarDeprecationWarning
from litestar.params import FromHeader, FromQuery, HeaderParameter, QueryParameter
from litestar.testing import TestClient
from litestar.types import Receive, Scope, Send


def test_sequence_parameter_enforced_without_declaring_parameter() -> None:
    @get("/")
    async def handler() -> None:
        return None

    layer_parameters = [QueryParameter(name="limit", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?limit=1").status_code == 200
        missing = client.get("/")
        violated = client.get("/?limit=0")

    assert missing.json()["extra"] == [
        {"message": "Missing required query parameter", "key": "limit", "source": "query"}
    ]
    assert violated.json()["extra"] == [{"message": "Expected `int` >= 1", "key": "limit", "source": "query"}]


def test_bare_marker_binds_sequence_parameter_of_its_name() -> None:
    @get("/")
    async def handler(limit: FromQuery[int]) -> int:
        return limit

    layer_parameters = [QueryParameter(name="limit", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?limit=1").json() == 1
        violated = client.get("/?limit=0")

    assert violated.json()["extra"] == [{"message": "Expected `int` >= 1", "key": "limit", "source": "query"}]


def test_marker_setting_only_name_binds_sequence_parameter() -> None:
    @get("/")
    async def handler(size: Annotated[int, QueryParameter(name="page-size")]) -> int:
        return size

    layer_parameters = [QueryParameter(name="page-size", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?page-size=1").json() == 1
        violated = client.get("/?page-size=0")

    assert violated.json()["extra"] == [{"message": "Expected `int` >= 1", "key": "page-size", "source": "query"}]


def test_header_marker_binds_sequence_parameter_named_in_other_case() -> None:
    @get("/")
    async def handler(token: Annotated[str, HeaderParameter(name="x-token")]) -> str:
        return token

    layer_parameters = [HeaderParameter(name="X-Token", annotation=str, min_length=3)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/", headers={"X-Token": "abc"}).text == "abc"
        assert client.get("/", headers={"X-Token": "ab"}).status_code == 400


def test_marker_setting_field_replaces_sequence_parameter() -> None:
    @get("/")
    async def handler(size: Annotated[int, QueryParameter(name="page-size", lt=5)]) -> int:
        return size

    layer_parameters = [QueryParameter(name="page-size", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?page-size=0").json() == 0
        violated = client.get("/?page-size=5")

    assert violated.json()["extra"] == [{"message": "Expected `int` <= 4", "key": "page-size", "source": "query"}]


def test_sequence_parameter_replaced_for_declaring_handler_only() -> None:
    @get("/replaced")
    async def replacing(limit: Annotated[int, QueryParameter(lt=5)]) -> int:
        return limit

    @get("/bound")
    async def binding(limit: FromQuery[int]) -> int:
        return limit

    layer_parameters = [QueryParameter(name="limit", annotation=int, gt=0)]
    with TestClient(Litestar([replacing, binding], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/replaced?limit=0").json() == 0
        assert client.get("/bound?limit=0").status_code == 400


def test_parameter_of_other_request_name_does_not_replace_sequence_parameter() -> None:
    @get("/")
    async def handler(limit: Annotated[int, QueryParameter(lt=5)]) -> int:
        return limit

    layer_parameters = [QueryParameter(name="page-size", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?limit=0&page-size=1").json() == 0
        without_layer_parameter = client.get("/?limit=0")

    assert without_layer_parameter.json()["extra"] == [
        {"message": "Missing required query parameter", "key": "page-size", "source": "query"}
    ]


def test_parameter_of_other_kind_does_not_replace_sequence_parameter() -> None:
    @get("/")
    async def handler(token: FromHeader[str]) -> list[str]:
        return [token]

    layer_parameters = [QueryParameter(name="token", annotation=str)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?token=q", headers={"token": "h"}).json() == ["h"]
        without_layer_parameter = client.get("/", headers={"token": "h"})

    assert without_layer_parameter.json()["extra"] == [
        {"message": "Missing required query parameter", "key": "token", "source": "query"}
    ]


def test_provider_marker_setting_only_name_binds_sequence_parameter() -> None:
    async def provide_size(size: Annotated[int, QueryParameter(name="page-size")]) -> int:
        return size

    @get("/", dependencies=[Provider(provide_size, key="provided")])
    async def handler(provided: NamedDependency[int]) -> int:
        return provided

    layer_parameters = [QueryParameter(name="page-size", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?page-size=1").json() == 1
        assert client.get("/?page-size=0").status_code == 400


def test_provider_marker_setting_field_replaces_sequence_parameter() -> None:
    async def provide_size(size: Annotated[int, QueryParameter(name="page-size", lt=5)]) -> int:
        return size

    @get("/", dependencies=[Provider(provide_size, key="provided")])
    async def handler(provided: NamedDependency[int]) -> int:
        return provided

    layer_parameters = [QueryParameter(name="page-size", annotation=int, gt=0)]
    with TestClient(Litestar([handler], parameters=layer_parameters, openapi_config=None)) as client:
        assert client.get("/?page-size=0").json() == 0
        assert client.get("/?page-size=5").status_code == 400


def test_provider_replacing_sequence_parameter_handler_binds_raises() -> None:
    async def provide_size(size: Annotated[int, QueryParameter(name="page-size", lt=5)]) -> int:
        return size

    @get("/", dependencies=[Provider(provide_size, key="provided")])
    async def handler(limit: Annotated[int, QueryParameter(name="page-size")], provided: NamedDependency[int]) -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([handler], parameters=[QueryParameter(name="page-size", annotation=int, gt=0)], openapi_config=None)
    assert exc_info.value.detail == (
        "[paths='/', handler='handler'] parameter 'limit' of handler 'handler' and parameter 'size' of provider "
        "'provided' declare the query parameter 'page-size' differently: gt 0 and gt None"
    )


@pytest.mark.parametrize(
    "app_parameters, router_parameters, handler_parameters",
    [
        pytest.param(
            None,
            [QueryParameter(name="limit", annotation=int, lt=50)],
            [QueryParameter(name="limit", annotation=int, lt=100)],
            id="sequence-under-sequence",
        ),
        pytest.param(
            None,
            {"limit": QueryParameter(annotation=int, lt=50)},
            {"limit": QueryParameter(annotation=int, lt=100)},
            id="mapping-under-mapping",
        ),
        pytest.param(
            None,
            {"limit": QueryParameter(annotation=int, lt=50)},
            [QueryParameter(name="limit", annotation=int, lt=100)],
            id="sequence-under-mapping",
        ),
        pytest.param(
            None,
            [QueryParameter(name="limit", annotation=int, lt=50)],
            {"limit": QueryParameter(annotation=int, lt=100)},
            id="mapping-under-sequence",
        ),
        pytest.param(
            None,
            {"size": QueryParameter(name="limit", annotation=int, lt=50)},
            [QueryParameter(name="limit", annotation=int, lt=100)],
            id="sequence-under-mapping-of-other-key",
        ),
        pytest.param(
            None,
            [QueryParameter(name="limit", annotation=int, lt=50)],
            {"size": QueryParameter(name="limit", annotation=int, lt=100)},
            id="mapping-of-other-key-under-sequence",
        ),
        # what the router's parameter replaces stays replaced under the handler's
        pytest.param(
            {"size": QueryParameter(annotation=int, lt=10)},
            {"size": QueryParameter(name="limit", annotation=int, lt=50)},
            [QueryParameter(name="limit", annotation=int, lt=100)],
            id="sequence-under-mapping-under-mapping",
        ),
        pytest.param(
            {"limit": QueryParameter(annotation=int, lt=10)},
            [QueryParameter(name="limit", annotation=int, lt=50)],
            {"size": QueryParameter(name="limit", annotation=int, lt=100)},
            id="mapping-under-sequence-under-mapping",
        ),
    ],
)
def test_parameter_of_closer_layer_replaces_outer(
    app_parameters: Any, router_parameters: Any, handler_parameters: Any
) -> None:
    @get("/", parameters=handler_parameters)
    async def handler() -> None:
        return None

    router = Router("/", route_handlers=[handler], parameters=router_parameters)
    app = Litestar([router], parameters=app_parameters, openapi_config=None)
    with TestClient(app) as client:
        assert client.get("/?limit=75").status_code == 200
        assert client.get("/?limit=100").status_code == 400


def test_sequence_header_parameter_of_closer_layer_replaces_outer_named_in_other_case() -> None:
    @get("/")
    async def handler() -> None:
        return None

    router = Router("/", route_handlers=[handler], parameters=[HeaderParameter(name="x-token", annotation=str)])
    app = Litestar(
        [router], parameters=[HeaderParameter(name="X-Token", annotation=str, min_length=3)], openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/", headers={"X-Token": "ab"}).status_code == 200


def test_layers_in_both_forms() -> None:
    @get("/")
    async def handler(limit: FromQuery[int], page: FromQuery[int]) -> dict:
        return {"limit": limit, "page": page}

    router = Router("/", route_handlers=[handler], parameters=[QueryParameter(name="page", gt=0)])
    app = Litestar([router], parameters={"limit": QueryParameter(annotation=int, lt=100)}, openapi_config=None)
    with TestClient(app) as client:
        assert client.get("/?limit=99&page=1").json() == {"limit": 99, "page": 1}
        assert client.get("/?limit=100&page=1").status_code == 400
        assert client.get("/?limit=99&page=0").status_code == 400


def test_parameter_under_mapping_key_and_sequence_name_binds_mapping_parameter() -> None:
    @get("/")
    async def handler(limit: FromQuery[int]) -> int:
        return limit

    router = Router("/", route_handlers=[handler], parameters=[QueryParameter(name="limit", annotation=int)])
    app = Litestar(
        [router], parameters={"limit": QueryParameter(annotation=int, name="page-size")}, openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/?page-size=5&limit=3").json() == 5
        without_sequence_parameter = client.get("/?page-size=5")

    assert without_sequence_parameter.json()["extra"] == [
        {"message": "Missing required query parameter", "key": "limit", "source": "query"}
    ]


def test_parameter_binding_sequence_parameter_replaces_mapping_parameter_of_its_key() -> None:
    @get("/")
    async def handler(limit: Annotated[int, QueryParameter(name="limit")]) -> int:
        return limit

    router = Router("/", route_handlers=[handler], parameters=[QueryParameter(name="limit", annotation=int, le=100)])
    app = Litestar(
        [router], parameters={"limit": QueryParameter(annotation=int, name="page-size")}, openapi_config=None
    )
    with TestClient(app) as client:
        assert client.get("/?limit=100").json() == 100
        assert client.get("/?limit=101").status_code == 400


def test_router_keeps_parameters_in_form_given() -> None:
    parameter = QueryParameter(name="limit", annotation=int)

    assert Router("/", route_handlers=[], parameters=[parameter]).parameters == (parameter,)
    assert Router("/", route_handlers=[], parameters={"limit": parameter}).parameters == {"limit": parameter}


def test_sequence_parameter_without_name_raises() -> None:
    async def handler() -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        get("/", parameters=[QueryParameter(annotation=int)])(handler)
    assert exc_info.value.detail == "QueryParameter in a sequence of layer parameters sets no 'name'"


def test_sequence_declaring_request_parameter_twice_raises() -> None:
    async def handler() -> None:
        return None

    layer_parameters = [
        HeaderParameter(name="X-Token", annotation=str),
        HeaderParameter(name="x-token", annotation=str, min_length=3),
    ]

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        get("/", parameters=layer_parameters)(handler)
    assert exc_info.value.detail == "A sequence of layer parameters declares the header parameter 'x-token' twice"


def test_sequence_parameter_without_name_on_router_raises() -> None:
    @get("/")
    async def handler() -> None:
        return None

    router = Router("/inner", route_handlers=[handler], parameters=[QueryParameter(annotation=int)])

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([router], openapi_config=None)
    assert exc_info.value.detail == (
        "QueryParameter in a sequence of layer parameters sets no 'name', on the layer with the path '/inner'"
    )


def test_sequence_declaring_request_parameter_twice_on_controller_raises() -> None:
    class MyController(Controller):
        path = "/inner"
        parameters = [QueryParameter(name="limit", annotation=int), QueryParameter(name="limit", annotation=str)]

        @get("/")
        async def handler(self) -> None:
            return None

    with pytest.raises(ImproperlyConfiguredException) as exc_info:
        Litestar([MyController], openapi_config=None)
    assert exc_info.value.detail == (
        "A sequence of layer parameters declares the query parameter 'limit' twice, on the layer with the path '/inner'"
    )


def _app_parameters(parameters: Any) -> None:
    @get("/one")
    async def one() -> None:
        return None

    @get("/two")
    async def two() -> None:
        return None

    Litestar([one, two], parameters=parameters, openapi_config=None)


def _router_parameters(parameters: Any) -> None:
    @get("/one")
    async def one() -> None:
        return None

    @get("/two")
    async def two() -> None:
        return None

    Litestar([Router("/", route_handlers=[one, two], parameters=parameters)], openapi_config=None)


def _controller_parameters(parameters: Any) -> None:
    class MyController(Controller):
        path = "/"

        @get("/one")
        async def one(self) -> None:
            return None

        @get("/two")
        async def two(self) -> None:
            return None

    MyController.parameters = parameters
    Litestar([MyController], openapi_config=None)


def _handler_parameters(parameters: Any) -> None:
    @get("/", parameters=parameters)
    async def handler() -> None:
        return None

    Litestar([handler], openapi_config=None)


def _websocket_handler_parameters(parameters: Any) -> None:
    @websocket("/", parameters=parameters)
    async def handler(socket: WebSocket) -> None:
        return None

    Litestar([handler], openapi_config=None)


def _asgi_handler_parameters(parameters: Any) -> None:
    @asgi("/", parameters=parameters)
    async def handler(scope: Scope, receive: Receive, send: Send) -> None:
        return None

    Litestar([handler], openapi_config=None)


LAYERS = [
    pytest.param(_app_parameters, id="app"),
    pytest.param(_router_parameters, id="router"),
    pytest.param(_controller_parameters, id="controller"),
    pytest.param(_handler_parameters, id="handler"),
    pytest.param(_websocket_handler_parameters, id="websocket-handler"),
    pytest.param(_asgi_handler_parameters, id="asgi-handler"),
]


@pytest.mark.parametrize("create_app", LAYERS)
def test_mapping_warns_once(create_app: Any) -> None:
    with pytest.warns(LitestarDeprecationWarning) as record:
        create_app({"limit": QueryParameter(annotation=int), "page": QueryParameter(annotation=int)})

    assert [str(warning.message) for warning in record] == [
        "Layer parameters given as a mapping, with the keys 'limit', 'page'. Deprecated in litestar 3.0. A mapping "
        "will not be accepted in 4.0. Give a sequence of parameters that each set 'name' instead, e.g. "
        "'parameters=[QueryParameter(name=\"limit\", annotation=int)]'"
    ]


@pytest.mark.parametrize("create_app", LAYERS)
def test_sequence_does_not_warn(create_app: Any) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        create_app([QueryParameter(name="limit", annotation=int), QueryParameter(name="page", annotation=int)])
