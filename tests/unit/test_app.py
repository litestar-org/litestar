from __future__ import annotations

import gc
import inspect
import re
import warnings
import weakref
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractContextManager, asynccontextmanager, nullcontext
from dataclasses import fields
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, Mock, PropertyMock
from uuid import UUID

import pytest
from click import Group
from pytest import MonkeyPatch
from pytest_mock import MockerFixture

from litestar import Litestar, MediaType, Request, Response, get, post
from litestar.config.app import AppConfig, ExperimentalFeatures
from litestar.config.response_cache import ResponseCacheConfig
from litestar.datastructures import Cookie, MutableScopeHeaders, ResponseHeader, State
from litestar.di import NamedDependency, Provider
from litestar.di.exceptions import DivergenceError, DivergenceWarning
from litestar.events.emitter import SimpleEventEmitter
from litestar.exceptions import (
    ImproperlyConfiguredException,
    InternalServerException,
    LitestarWarning,
    NotFoundException,
)
from litestar.handlers import BaseRouteHandler
from litestar.params import FromPath, JSONBody, QueryParameter
from litestar.plugins import CLIPlugin
from litestar.status_codes import HTTP_200_OK, HTTP_400_BAD_REQUEST, HTTP_500_INTERNAL_SERVER_ERROR
from litestar.testing import TestClient, create_test_client
from litestar.types import composite_types

if TYPE_CHECKING:
    from litestar.types import Message, Scope


@pytest.fixture()
def app_config_object() -> AppConfig:
    return AppConfig(
        after_exception=[],
        after_request=None,
        after_response=None,
        allowed_hosts=[],
        before_request=None,
        before_send=[],
        response_cache_config=ResponseCacheConfig(),
        cache_control=None,
        compression_config=None,
        cors_config=None,
        csrf_config=None,
        debug=False,
        dependencies={},
        etag=None,
        event_emitter_backend=SimpleEventEmitter,
        exception_handlers={},
        guards=[],
        listeners=[],
        middleware=[],
        multipart_form_part_limit=1000,
        on_shutdown=[],
        on_startup=[],
        openapi_config=None,
        opt={},
        parameters={},
        plugins=[],
        request_class=None,
        response_class=None,
        response_cookies=[],
        response_headers=[],
        route_handlers=[],
        security=[],
        tags=[],
        template_config=None,
        websocket_class=None,
    )


def test_access_openapi_schema_raises_if_not_configured() -> None:
    """Test that accessing the openapi schema raises if not configured."""
    app = Litestar(openapi_config=None)
    with pytest.raises(ImproperlyConfiguredException):
        app.openapi_schema


@pytest.mark.parametrize("env_name,app_attr", [("LITESTAR_DEBUG", "debug"), ("LITESTAR_PDB", "pdb_on_exception")])
@pytest.mark.parametrize(
    "env_value,app_value,expected_value",
    [
        (None, None, False),
        (None, False, False),
        (None, True, True),
        ("0", None, False),
        ("0", False, False),
        ("0", True, True),
        ("1", None, True),
        ("1", False, False),
        ("1", True, True),
    ],
)
@pytest.mark.filterwarnings("ignore::litestar.utils.warnings.LitestarWarning:")
def test_set_env_flags(
    monkeypatch: MonkeyPatch,
    env_value: str | None,
    app_value: bool | None,
    expected_value: bool,
    env_name: str,
    app_attr: str,
) -> None:
    if env_value is not None:
        monkeypatch.setenv(env_name, env_value)
    else:
        monkeypatch.delenv(env_name, raising=False)

    app = Litestar(**{app_attr: app_value})  # type: ignore[arg-type]

    assert getattr(app, app_attr) is expected_value


@pytest.mark.parametrize(
    "env_name,app_attr", [("LITESTAR_FORCE_DEBUG", "debug"), ("LITESTAR_FORCE_PDB", "pdb_on_exception")]
)
@pytest.mark.parametrize(
    "env_value,app_value,expected_value", [("1", False, True), ("1", None, True), ("0", False, False)]
)
@pytest.mark.filterwarnings("ignore::litestar.utils.warnings.LitestarWarning:")
def test_force_env_flags(
    monkeypatch: MonkeyPatch,
    env_value: str,
    app_value: bool | None,
    expected_value: bool,
    env_name: str,
    app_attr: str,
) -> None:
    monkeypatch.setenv(env_name, env_value)

    app = Litestar(**{app_attr: app_value})  # type: ignore[arg-type]

    assert getattr(app, app_attr) is expected_value


def test_warn_pdb_on_exception() -> None:
    with pytest.warns(LitestarWarning, match="Debugger"):
        Litestar(pdb_on_exception=True)


def test_app_params_defined_on_app_config_object() -> None:
    """Ensures that all parameters to the `Litestar` constructor are present on the `AppConfig` object."""
    litestar_signature = inspect.signature(Litestar)
    app_config_fields = {f.name for f in fields(AppConfig)}
    for name in litestar_signature.parameters:
        if name in {"on_app_init", "initial_state", "_preferred_validation_backend"}:
            continue
        assert name in app_config_fields
    # ensure there are not fields defined on AppConfig that aren't in the Litestar signature
    assert not (app_config_fields - set(litestar_signature.parameters.keys()))


def test_app_config_object_used(app_config_object: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure that the properties on the `AppConfig` object are accessed within the `Litestar` constructor.

    In the test we replace every field on the `AppConfig` type with a property mock so that we can check that it has at
    least been accessed. It doesn't actually check that we do the right thing with it, but is a guard against the case
    of adding a parameter to the `Litestar` signature and to the `AppConfig` object, and using the value from the
    parameter downstream from construction of the `AppConfig` object.
    """

    # replace each field on the `AppConfig` object with a `PropertyMock`, this allows us to assert that the properties
    # have been accessed during app instantiation.
    property_mocks: list[tuple[str, Mock]] = []
    for field in fields(AppConfig):
        property_mock = PropertyMock()
        property_mocks.append((field.name, property_mock))
        monkeypatch.setattr(type(app_config_object), field.name, property_mock, raising=False)

    # Things that we don't actually need to call for this test
    monkeypatch.setattr(Litestar, "register", MagicMock())
    monkeypatch.setattr(Litestar, "_create_asgi_handler", MagicMock())

    # instantiates the app with an `on_app_config` that returns our patched `AppConfig` object.
    Litestar(on_app_init=[MagicMock(return_value=app_config_object)])

    # this ensures that each of the properties of the `AppConfig` object have been accessed within `Litestar.__init__()`
    for name, mock in property_mocks:
        assert mock.called, f"expected {name} to be called"


def test_set_state() -> None:
    def modify_state_in_hook(app_config: AppConfig) -> AppConfig:
        assert isinstance(app_config.state, State)
        app_config.state["c"] = "D"
        app_config.state["e"] = "f"
        return app_config

    app = Litestar(state=State({"a": "b", "c": "d"}), on_app_init=[modify_state_in_hook])
    assert app.state._state == {"a": "b", "c": "D", "e": "f"}


@pytest.mark.parametrize(
    "response_headers, response_cookies",
    [
        (None, None),
        ([ResponseHeader(name="a", value="1")], [Cookie(key="a", value="1")]),
        ((ResponseHeader(name="a", value="1"),), (Cookie(key="a", value="1"),)),
        ({"a": "1"}, {"a": "1"}),
    ],
    ids=["none", "list", "tuple", "mapping"],
)
def test_on_app_init_mutates_response_headers_and_cookies(response_headers: Any, response_cookies: Any) -> None:
    def add_header_and_cookie(app_config: AppConfig) -> AppConfig:
        assert type(app_config.response_headers) is list
        assert type(app_config.response_cookies) is list
        app_config.response_headers.extend([ResponseHeader(name="b", value="2")])
        app_config.response_cookies.append(Cookie(key="b", value="2"))
        return app_config

    @get("/")
    def handler() -> None:
        return None

    with create_test_client(
        [handler],
        response_headers=response_headers,
        response_cookies=response_cookies,
        on_app_init=[add_header_and_cookie],
    ) as client:
        response = client.get("/")

    assert response.headers["b"] == "2"
    assert response.cookies["b"] == "2"
    if response_headers is not None:
        assert response.headers["a"] == "1"
        assert response.cookies["a"] == "1"
        assert len(response_headers) == 1
        assert len(response_cookies) == 1


def test_app_config_collections_are_concrete() -> None:
    exception_handlers: dict[int | type[Exception], Any] = {ValueError: lambda request, exc: Response(content=None)}
    configs: list[AppConfig] = []

    def on_app_init(app_config: AppConfig) -> AppConfig:
        configs.append(app_config)
        return app_config

    Litestar(
        dependency_scopes=("app", "request", "handler"),
        exception_handlers=exception_handlers,
        parameters=(QueryParameter(name="q", annotation=str),),
        type_decoders=((lambda t: False, lambda t, v: v),),
        type_encoders=MappingProxyType({UUID: str}),
        multipart_form_allowed_charsets=("utf-8",),
        di_check_graph_divergence_ignore=(),
        on_app_init=[on_app_init],
    )

    config = configs[0]
    assert type(config.dependency_scopes) is list
    assert config.exception_handlers is not exception_handlers
    assert type(config.parameters) is list
    assert type(config.type_decoders) is list
    assert type(config.type_encoders) is dict
    assert type(config.multipart_form_allowed_charsets) is list
    assert type(config.di_check_graph_divergence_ignore) is list


def test_app_config_has_no_abstract_collection_types() -> None:
    abstract = r"Sequence|Mapping|MutableMapping|Iterable|Collection"
    aliases = [
        name for name, value in vars(composite_types).items() if isinstance(value, str) and re.search(abstract, value)
    ]
    pattern = re.compile(rf"\b({'|'.join([abstract, *aliases])})\b")
    assert [f.name for f in fields(AppConfig) if pattern.search(str(f.type))] == []


def test_app_config_parameters_default_to_a_list() -> None:
    configs: list[AppConfig] = []

    def on_app_init(app_config: AppConfig) -> AppConfig:
        configs.append(app_config)
        return app_config

    Litestar(on_app_init=[on_app_init])

    assert configs[0].parameters == []
    assert AppConfig().parameters == []


async def test_dont_override_initial_state(create_scope: Callable[..., Scope]) -> None:
    app = Litestar()

    scope = create_scope(headers=[], state={"foo": "bar"})

    async def send(message: Message) -> None:
        pass

    async def receive() -> None:
        pass

    await app(scope, receive, send)  # type: ignore[arg-type]

    assert scope["state"].get("foo") == "bar"


def test_app_from_config(app_config_object: AppConfig) -> None:
    Litestar.from_config(app_config_object)


def test_app_from_config_default_request_max_body_size() -> None:
    @post("/")
    async def handler(data: JSONBody[dict[str, int]]) -> dict[str, int]:
        return data

    config = AppConfig(route_handlers=[handler])
    assert config.request_max_body_size == inspect.signature(Litestar).parameters["request_max_body_size"].default

    with TestClient(Litestar.from_config(config)) as client:
        assert client.post("/", json={"a": 1}).json() == {"a": 1}


def test_before_send() -> None:
    @get("/test")
    def handler() -> dict[str, str]:
        return {"key": "value"}

    async def before_send_hook_handler(message: Message, scope: Scope) -> None:
        if message["type"] == "http.response.start":
            headers = MutableScopeHeaders(message)
            headers.add("My-Header", Litestar.from_scope(scope).state.message)

    def on_startup(app: Litestar) -> None:
        app.state.message = "value injected during send"

    with create_test_client(handler, on_startup=[on_startup], before_send=[before_send_hook_handler]) as client:
        response = client.get("/test")
        assert response.status_code == HTTP_200_OK
        assert response.headers.get("My-Header") == "value injected during send"


def test_using_custom_http_exception_handler() -> None:
    @get("/{param:int}")
    def my_route_handler(param: FromPath[int]) -> None: ...

    def my_custom_handler(_: Request[Any, Any, State], __: Exception) -> Response[str]:
        return Response(content="custom message", media_type=MediaType.TEXT, status_code=HTTP_400_BAD_REQUEST)

    with create_test_client(my_route_handler, exception_handlers={NotFoundException: my_custom_handler}) as client:
        response = client.get("/abc")
        assert response.text == "custom message"
        assert response.status_code == HTTP_400_BAD_REQUEST


def test_debug_response_created() -> None:
    # this will test exception causes are recorded in output
    # since frames include code in context we should not raise
    # exception directly
    def exception_thrower() -> float:
        return 1 / 0

    @get("/")
    def my_route_handler() -> None:
        try:
            exception_thrower()
        except Exception as e:
            raise InternalServerException() from e

    app = Litestar(route_handlers=[my_route_handler], debug=True)
    with TestClient(app=app) as client:
        default_response = client.get("/")
        html_response = client.get("/", headers={"accept": "text/html"})

    assert default_response.status_code == HTTP_500_INTERNAL_SERVER_ERROR
    assert "text/plain" in default_response.headers["content-type"]

    assert html_response.status_code == HTTP_500_INTERNAL_SERVER_ERROR
    assert "text/html" in html_response.headers["content-type"]
    assert "ZeroDivisionError" in html_response.text


def test_handler_error_return_status_500() -> None:
    @get("/")
    def my_route_handler() -> None:
        raise KeyError("custom message")

    with create_test_client(my_route_handler) as client:
        response = client.get("/")
        assert response.status_code == HTTP_500_INTERNAL_SERVER_ERROR


def test_lifespan() -> None:
    events: list[str] = []
    counter = {"value": 0}

    def sync_function_without_app() -> None:
        events.append("sync_function_without_app")
        counter["value"] += 1

    async def async_function_without_app() -> None:
        events.append("async_function_without_app")
        counter["value"] += 1

    def sync_function_with_app(app: Litestar) -> None:
        events.append("sync_function_with_app")
        assert app is not None
        assert isinstance(app.state, State)
        counter["value"] += 1
        app.state.x = True

    async def async_function_with_app(app: Litestar) -> None:
        events.append("async_function_with_app")
        assert app is not None
        assert isinstance(app.state, State)
        counter["value"] += 1
        app.state.y = True

    with create_test_client(
        [],
        on_startup=[
            sync_function_without_app,
            async_function_without_app,
            sync_function_with_app,
            async_function_with_app,
        ],
        on_shutdown=[
            sync_function_without_app,
            async_function_without_app,
            sync_function_with_app,
            async_function_with_app,
        ],
    ) as client:
        assert counter["value"] == 4
        assert client.app.state.x
        assert client.app.state.y
        counter["value"] = 0
        assert counter["value"] == 0
    assert counter["value"] == 4
    assert events == [
        "sync_function_without_app",
        "async_function_without_app",
        "sync_function_with_app",
        "async_function_with_app",
        "sync_function_without_app",
        "async_function_without_app",
        "sync_function_with_app",
        "async_function_with_app",
    ]


def test_registering_route_handler_generates_openapi_docs() -> None:
    def fn() -> None:
        return

    app = Litestar(route_handlers=[])
    assert app.openapi_schema

    app.register(get("/path1")(fn))

    assert app.openapi_schema.paths is not None
    assert app.openapi_schema.paths.get("/path1")

    app.register(get("/path2")(fn))
    assert app.openapi_schema.paths.get("/path1")
    assert app.openapi_schema.paths.get("/path2")


def test_plugin_registry() -> None:
    class FooPlugin(CLIPlugin):
        def on_cli_init(self, cli: Group) -> None:
            return

    foo = FooPlugin()

    app = Litestar(plugins=[foo])

    assert foo in app.plugins.cli


def test_lifespan_context_and_shutdown_hook_execution_order() -> None:
    events: list[str] = []
    counter = {"value": 0}

    @asynccontextmanager
    async def lifespan_context_1(app: Litestar) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            events.append("ctx_1")
            counter["value"] += 1

    @asynccontextmanager
    async def lifespan_context_2(app: Litestar) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            events.append("ctx_2")
            counter["value"] += 1

    async def hook_a(app: Litestar) -> None:
        events.append("hook_a")
        counter["value"] += 1

    async def hook_b(app: Litestar) -> None:
        events.append("hook_b")
        counter["value"] += 1

    with create_test_client(
        route_handlers=[],
        lifespan=[
            lifespan_context_1,
            lifespan_context_2,
        ],
        on_shutdown=[hook_a, hook_b],
    ):
        assert counter["value"] == 0

    assert counter["value"] == 4
    assert events[0] == "ctx_2"
    assert events[1] == "ctx_1"
    assert events[2] == "hook_a"
    assert events[3] == "hook_b"


def test_use_future_feature_flag_warns() -> None:
    app = Litestar(experimental_features=[ExperimentalFeatures.FUTURE])
    assert app.experimental_features == frozenset([ExperimentalFeatures.FUTURE])


def test_using_custom_path_parameter() -> None:
    @get()
    def my_route_handler() -> None: ...

    with create_test_client(my_route_handler, path="/abc") as client:
        response = client.get("/abc")
        assert response.status_code == HTTP_200_OK


def test_from_scope() -> None:
    mock = MagicMock()

    @get()
    def handler(request: Request) -> None:
        mock(Litestar.from_scope(request.scope))
        return

    app = Litestar(route_handlers=[handler])

    with TestClient(app) as client:
        client.get("/")

    mock.assert_called_once_with(app)


def test_handler_registration_on_registration_called_only_once(mocker: MockerFixture) -> None:
    mock_on_registration = mocker.spy(BaseRouteHandler, "on_registration")

    @get(["/a", "/b"], name="hello_this_is_a_test")
    async def handler() -> None:
        pass

    Litestar([handler], openapi_config=None)

    assert (
        len(
            [
                c
                for c in mock_on_registration.call_args_list
                if isinstance(c.args[0], BaseRouteHandler) and c.args[0].name == "hello_this_is_a_test"
            ]
        )
        == 1
    )


@pytest.mark.parametrize("charset", ["not-a-charset", "rot13", "base64", "undefined"])
def test_multipart_form_allowed_charsets_invalid(charset: str) -> None:
    with pytest.raises(ImproperlyConfiguredException, match="Invalid multipart form charset"):
        Litestar(multipart_form_allowed_charsets=["utf-8", charset])


@pytest.mark.parametrize(
    ("kwargs", "expectation"),
    [
        pytest.param({}, pytest.warns(DivergenceWarning, match="^Provider 'session'"), id="default"),
        pytest.param(
            {"di_check_graph_divergence": "warn"},
            pytest.warns(DivergenceWarning, match="^Provider 'session'"),
            id="warn",
        ),
        pytest.param(
            {"di_check_graph_divergence": "raise"},
            pytest.raises(DivergenceError, match="^Provider 'session'"),
            id="raise",
        ),
        pytest.param({"di_check_graph_divergence": False}, nullcontext(), id="false"),
    ],
)
def test_di_check_graph_divergence(kwargs: dict[str, Any], expectation: AbstractContextManager[Any]) -> None:
    async def provide_engine() -> str:
        return "engine"

    async def provide_other_engine() -> str:
        return "other engine"

    async def provide_session(engine: NamedDependency[str]) -> str:
        return engine

    @get("/one")
    async def one(session: NamedDependency[str]) -> None: ...

    @get("/two", dependencies=[Provider(provide_other_engine, key="engine", scope="app")])
    async def two(session: NamedDependency[str]) -> None: ...

    with warnings.catch_warnings():
        # a DivergenceWarning the expectation does not take fails the test
        warnings.simplefilter("error", DivergenceWarning)
        with expectation:
            Litestar(
                [one, two],
                dependencies=[
                    Provider(provide_session, key="session", scope="app"),
                    Provider(provide_engine, key="engine", scope="app"),
                ],
                openapi_config=None,
                **kwargs,
            )


def test_di_check_graph_divergence_ignore_key() -> None:
    async def provide_engine() -> str:
        return "engine"

    async def provide_other_engine() -> str:
        return "other engine"

    async def provide_session(engine: NamedDependency[str]) -> str:
        return engine

    @get("/one")
    async def one(session: NamedDependency[str]) -> None: ...

    @get("/two", dependencies=[Provider(provide_other_engine, key="engine", scope="app")])
    async def two(session: NamedDependency[str]) -> None: ...

    Litestar(
        [one, two],
        dependencies=[
            Provider(provide_session, key="session", scope="app"),
            Provider(provide_engine, key="engine", scope="app"),
        ],
        di_check_graph_divergence="raise",
        di_check_graph_divergence_ignore=["session"],
        openapi_config=None,
    )


def test_di_check_graph_divergence_ignore_provider() -> None:
    async def provide_engine() -> str:
        return "engine"

    async def provide_other_engine() -> str:
        return "other engine"

    async def provide_session(engine: NamedDependency[str]) -> str:
        return engine

    @get("/one")
    async def one(session: NamedDependency[str]) -> None: ...

    @get("/two", dependencies=[Provider(provide_other_engine, key="engine", scope="app")])
    async def two(session: NamedDependency[str]) -> None: ...

    session_provider = Provider(provide_session, key="session", scope="app")

    Litestar(
        [one, two],
        dependencies=[session_provider, Provider(provide_engine, key="engine", scope="app")],
        di_check_graph_divergence="raise",
        di_check_graph_divergence_ignore=[session_provider],
        openapi_config=None,
    )


def test_weak_reference() -> None:
    app = Litestar([])
    ref = weakref.ref(app)
    assert ref() is app

    del app
    gc.collect()
    assert ref() is None
