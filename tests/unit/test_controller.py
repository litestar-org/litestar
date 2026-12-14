import sys
from dataclasses import dataclass
from typing import Annotated, Any, Generic, Literal, TypeVar, cast

import msgspec
import pytest

from litestar import (
    Controller,
    HttpMethod,
    Litestar,
    Response,
    delete,
    get,
    patch,
    post,
    put,
    websocket,
)
from litestar.connection import WebSocket
from litestar.exceptions import ImproperlyConfiguredException
from litestar.params import FromPath, JSONBody
from litestar.status_codes import HTTP_200_OK, HTTP_201_CREATED, HTTP_204_NO_CONTENT, HTTP_400_BAD_REQUEST
from litestar.testing import create_test_client
from litestar.types import HTTPHandlerDecorator
from tests.models import DataclassPerson, DataclassPersonFactory


@pytest.mark.parametrize(
    "decorator, http_method, expected_status_code, return_value, return_annotation",
    [
        (
            get,
            HttpMethod.GET,
            HTTP_200_OK,
            Response(content=DataclassPersonFactory.build()),
            Response[DataclassPerson],
        ),
        (get, HttpMethod.GET, HTTP_200_OK, DataclassPersonFactory.build(), DataclassPerson),
        (post, HttpMethod.POST, HTTP_201_CREATED, DataclassPersonFactory.build(), DataclassPerson),
        (put, HttpMethod.PUT, HTTP_200_OK, DataclassPersonFactory.build(), DataclassPerson),
        (patch, HttpMethod.PATCH, HTTP_200_OK, DataclassPersonFactory.build(), DataclassPerson),
        (delete, HttpMethod.DELETE, HTTP_204_NO_CONTENT, None, None),
    ],
)
async def test_controller_http_method(
    decorator: HTTPHandlerDecorator,
    http_method: HttpMethod,
    expected_status_code: int,
    return_value: Any,
    return_annotation: Any,
) -> None:
    test_path = "/person"

    class MyController(Controller):
        path = test_path

        @decorator()
        def test_method(self) -> return_annotation:  # pyright: ignore[reportInvalidTypeForm]
            return return_value

    with create_test_client(MyController) as client:
        response = client.request(http_method, test_path)
        assert response.status_code == expected_status_code
        if return_value is not None and not isinstance(return_value, Response):
            assert response.json() == msgspec.to_builtins(return_value)


def test_controller_with_websocket_handler() -> None:
    test_path = "/person"

    class MyController(Controller):
        path = test_path

        @get()
        def get_person(self) -> DataclassPerson:
            return DataclassPersonFactory.build()

        @websocket(path="/socket")
        async def ws(self, socket: WebSocket) -> None:
            await socket.accept()
            await socket.send_json({"data": "123"})
            await socket.close()

    with (
        create_test_client(route_handlers=MyController) as client,
        client.websocket_connect(f"{test_path}/socket") as ws,
    ):
        ws.send_json({"data": "123"})
        data = ws.receive_json()
        assert data


def test_controller_validation() -> None:
    class BuggyController(Controller):
        path: str = "/ctrl"

        @get()
        async def handle_get(self) -> str:
            return "Hello World"

        @get()
        async def handle_get2(self) -> str:
            return "Hello World"

    with pytest.raises(ImproperlyConfiguredException):
        Litestar(route_handlers=[BuggyController])


def test_controller_subclassing() -> None:
    class BaseController(Controller):
        @get("/{id:int}")
        async def test_get(self, id: FromPath[int]) -> str:
            return f"{self.__class__.__name__} {id}"

    class FooController(BaseController):
        path = "/foo"

    class BarController(BaseController):
        path = "/bar"

    with create_test_client([FooController, BarController]) as client:
        response = client.get("/foo/123")
        assert response.status_code == 200
        assert response.text == "FooController 123"

        response = client.get("/bar/123")
        assert response.status_code == 200
        assert response.text == "BarController 123"


T = TypeVar("T")
U = TypeVar("U")


@dataclass
class _Item:
    name: str


@dataclass
class _Other:
    count: int


@dataclass
class _Box(Generic[T]):
    value: T


class _GenericController(Controller, Generic[T]):
    @post()
    async def create(self, data: JSONBody[T]) -> T:
        return data


class _MidController(_GenericController[T]):
    pass


class _ListController(_GenericController[list[U]], Generic[U]):
    pass


class _Mixin(Generic[T]):
    pass


class _PairController(Controller, Generic[T, U]):
    @post()
    async def create(self, data: JSONBody[T]) -> U:
        return data  # type: ignore[return-value]


def _post_schemas(schema: dict[str, Any], path: str) -> tuple[Any, Any]:
    operation = schema["paths"][path]["post"]
    return (
        operation["requestBody"]["content"]["application/json"]["schema"],
        operation["responses"]["201"]["content"]["application/json"]["schema"],
    )


def test_generic_controller_infers_type_var_from_base() -> None:
    class ItemController(_GenericController[_Item]):
        path = "/item"

    class OtherController(_MidController[_Other]):
        path = "/other"

    with create_test_client([ItemController, OtherController]) as client:
        assert client.post("/item", json={"name": "a"}).json() == {"name": "a"}
        assert client.post("/item", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST
        assert client.post("/other", json={"count": 1}).json() == {"count": 1}
        assert client.post("/other", json={"name": "a"}).status_code == HTTP_400_BAD_REQUEST

        schema = client.app.openapi_schema.to_schema()
        item_ref = {"$ref": "#/components/schemas/_Item"}
        other_ref = {"$ref": "#/components/schemas/_Other"}
        assert _post_schemas(schema, "/item") == (item_ref, item_ref)
        assert _post_schemas(schema, "/other") == (other_ref, other_ref)


def test_generic_controller_shared_signature_namespace_does_not_leak() -> None:
    class Base(_GenericController[T]):
        signature_namespace = {"Foo": int}

    class ItemController(Base[_Item]):
        path = "/item"

    class OtherController(Base[_Other]):
        path = "/other"

    with create_test_client([ItemController, OtherController]) as client:
        assert client.post("/item", json={"name": "a"}).status_code == HTTP_201_CREATED
        assert client.post("/other", json={"count": 1}).status_code == HTTP_201_CREATED
        assert client.post("/other", json={"name": "a"}).status_code == HTTP_400_BAD_REQUEST

    assert Base.signature_namespace == {"Foo": int}


def test_generic_controller_multiple_and_partially_bound_type_vars() -> None:
    class BoundController(_PairController[_Item, _Other]):
        path = "/bound"

    class PartialController(_PairController[_Item, U]):
        path = "/partial"

    bound_namespace: dict[Any, Any] = BoundController().signature_namespace
    partial_namespace: dict[Any, Any] = PartialController().signature_namespace
    assert bound_namespace == {T: _Item, U: _Other}
    assert partial_namespace == {T: _Item}

    with create_test_client([BoundController, PartialController]) as client:
        assert client.post("/partial", json={"name": "a"}).status_code == HTTP_201_CREATED
        assert client.post("/partial", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST

        schema = client.app.openapi_schema.to_schema()
        item_ref = {"$ref": "#/components/schemas/_Item"}
        assert _post_schemas(schema, "/bound") == (item_ref, {"$ref": "#/components/schemas/_Other"})
        assert _post_schemas(schema, "/partial") == (item_ref, {"type": "object"})


def test_generic_controller_nested_type_var() -> None:
    class ItemsController(_ListController[_Item]):
        path = "/items"

    with create_test_client([ItemsController]) as client:
        assert client.post("/items", json=[{"name": "a"}]).json() == [{"name": "a"}]
        assert client.post("/items", json=[{"count": 1}]).status_code == HTTP_400_BAD_REQUEST
        assert _post_schemas(client.app.openapi_schema.to_schema(), "/items")[1]["type"] == "array"


def test_generic_controller_string_literal_and_metadata_are_not_forward_refs() -> None:
    class LiteralController(_GenericController[Literal["a", "b"]]):
        path = "/literal"

    class AnnotatedController(_GenericController[Annotated[_Item, "meta"]]):
        path = "/annotated"

    class NestedController(_GenericController[list[Literal["a"]]]):
        path = "/nested"

    for controller in (LiteralController, AnnotatedController, NestedController):
        assert T in cast("dict[Any, Any]", controller().signature_namespace)

    with create_test_client([LiteralController, AnnotatedController, NestedController]) as client:
        assert client.post("/literal", json="a").status_code == HTTP_201_CREATED
        assert client.post("/literal", json="c").status_code == HTTP_400_BAD_REQUEST
        assert client.post("/annotated", json={"name": "a"}).json() == {"name": "a"}
        assert client.post("/annotated", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST
        assert client.post("/nested", json=["a"]).json() == ["a"]
        assert client.post("/nested", json=["c"]).status_code == HTTP_400_BAD_REQUEST


def test_generic_controller_ambiguous_or_unresolvable_type_var_is_not_inferred() -> None:
    class ReusedController(_GenericController[list[T]]):
        pass

    class LeafController(ReusedController[_Item]):
        path = "/reused"

    class ForwardRefController(_GenericController["_Item"]):
        path = "/forward-ref"

    class UnsubscriptedController(_GenericController[_Box]):
        path = "/unsubscripted"

    class NestedForwardRefController(_GenericController[list["_Item"]]):
        path = "/nested-forward-ref"

    class RedeclaredController(_GenericController[_Other], Generic[T]):
        path = "/redeclared"

    for controller in (LeafController, ForwardRefController, NestedForwardRefController, RedeclaredController):
        assert T not in cast("dict[Any, Any]", controller().signature_namespace)

    with create_test_client([LeafController, ForwardRefController, UnsubscriptedController]) as client:
        assert client.post("/reused", json={"count": 1}).status_code == HTTP_201_CREATED
        assert client.post("/forward-ref", json={"count": 1}).status_code == HTTP_201_CREATED
        assert client.post("/unsubscripted", json={"value": 1}).status_code == HTTP_201_CREATED


def test_generic_controller_explicit_signature_namespace_takes_precedence() -> None:
    class ItemController(_GenericController[_Item]):
        path = "/item"
        signature_namespace = {T: _Other}  # type: ignore[dict-item]

    with create_test_client([ItemController]) as client:
        assert client.post("/item", json={"count": 1}).status_code == HTTP_201_CREATED
        assert client.post("/item", json={"name": "a"}).status_code == HTTP_400_BAD_REQUEST


def test_non_generic_controller_signature_namespace_is_unchanged() -> None:
    class MyController(Controller):
        signature_types = [_Item]

    assert MyController().signature_namespace == {"_Item": _Item}
    assert MyController.resolved_type_vars == {}


def test_generic_controller_exposes_resolved_type_vars() -> None:
    class ItemController(_GenericController[_Item]):
        path = "/item"

        @get()
        async def kind(self) -> str:
            model: type = self.resolved_type_vars[T]
            return model.__name__

    class PairController(_PairController[_Item, _Other]):
        pass

    assert ItemController.resolved_type_vars == {T: _Item}
    assert PairController.resolved_type_vars == {T: _Item, U: _Other}
    assert _GenericController.resolved_type_vars == {}
    with pytest.raises(TypeError):
        ItemController.resolved_type_vars[T] = _Other  # type: ignore[index]

    with create_test_client([ItemController]) as client:
        assert client.get("/item").text == "_Item"


def test_generic_controller_type_var_renamed_by_intermediate_base() -> None:
    V = TypeVar("V")

    class RenamedController(_GenericController[V], Generic[V]):
        pass

    class ItemController(RenamedController[_Item]):
        path = "/item"

    assert ItemController.resolved_type_vars == {T: _Item, V: _Item}

    with create_test_client([ItemController]) as client:
        assert client.post("/item", json={"name": "a"}).json() == {"name": "a"}
        assert client.post("/item", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST


def test_generic_controller_unresolved_type_vars_are_absent() -> None:
    class UnboundController(_GenericController[T]):
        pass

    class MixedController(_GenericController[_Item], _Mixin[_Other]):
        pass

    class ForwardRefController(_GenericController["_Item"]):
        pass

    assert UnboundController.resolved_type_vars == {}
    assert MixedController.resolved_type_vars == {}
    assert ForwardRefController.resolved_type_vars == {}


@pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 syntax not available before 3.12")
def test_generic_controller_pep_695_syntax() -> None:
    namespace: dict[str, Any] = {
        "__name__": __name__,
        "Controller": Controller,
        "post": post,
        "JSONBody": JSONBody,
        "_Item": _Item,
    }
    exec(
        "class CreateController[X](Controller):\n"
        "    @post()\n"
        "    async def create(self, data: JSONBody[X]) -> X:\n"
        "        return data\n"
        "class ItemController(CreateController[_Item]):\n"
        "    path = '/item'\n",
        namespace,
    )
    item_controller = namespace["ItemController"]
    (type_var,) = namespace["CreateController"].__type_params__
    assert item_controller.resolved_type_vars == {type_var: _Item}

    with create_test_client([item_controller]) as client:
        assert client.post("/item", json={"name": "a"}).json() == {"name": "a"}
        assert client.post("/item", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST


@pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 syntax not available before 3.12")
def test_generic_controller_subscripted_type_alias_is_not_inferred() -> None:
    namespace: dict[str, Any] = {"__name__": __name__, "_GenericController": _GenericController, "_Item": _Item}
    exec(
        "type Items[V] = list[V]\nclass ItemsController(_GenericController[Items[_Item]]):\n    path = '/items'\n",
        namespace,
    )
    items_controller = namespace["ItemsController"]
    assert items_controller.resolved_type_vars == {}

    with create_test_client([items_controller]) as client:
        assert client.post("/items", json=[{"count": 1}]).status_code == HTTP_201_CREATED


class _MixinFirstController(_Mixin[T], Controller):
    @post()
    async def create(self, data: JSONBody[T]) -> T:
        return data


class _GenericFirstController(Generic[T], Controller):
    @post()
    async def create(self, data: JSONBody[T]) -> T:
        return data


def test_generic_controller_generic_base_before_controller() -> None:
    class MixinFirstController(_MixinFirstController[_Item]):
        path = "/mixin-first"

    class GenericFirstController(_GenericFirstController[_Item]):
        path = "/generic-first"

    assert MixinFirstController.resolved_type_vars == {T: _Item}
    assert GenericFirstController.resolved_type_vars == {T: _Item}

    with create_test_client([MixinFirstController, GenericFirstController]) as client:
        assert client.post("/mixin-first", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST
        assert client.post("/generic-first", json={"count": 1}).status_code == HTTP_400_BAD_REQUEST


def test_controller_route_handlers_keep_definition_order() -> None:
    class BaseController(Controller):
        @get("/inherited")
        async def inherited(self) -> None: ...

        @get("/overridden")
        async def overridden(self) -> None: ...

    class JobController(BaseController):
        path = "/jobs"

        @post("/submit")
        async def submit(self) -> None: ...

        @get("/status")
        async def status(self) -> None: ...

        @get("/overridden")
        async def overridden(self) -> str:
            return ""

        @get("/result")
        async def result(self) -> None: ...

    app = Litestar([JobController])

    handlers = JobController().get_route_handlers()
    assert [handler.handler_name for handler in handlers] == ["inherited", "overridden", "submit", "status", "result"]
    assert handlers[1].parsed_fn_signature.return_type.annotation is str

    assert list(app.openapi_schema.paths or {}) == [
        "/jobs/inherited",
        "/jobs/overridden",
        "/jobs/submit",
        "/jobs/status",
        "/jobs/result",
    ]


def test_controller_route_handler_set_on_instance_is_registered() -> None:
    class MyController(Controller):
        path = "/"

        def __init__(self) -> None:
            super().__init__()

            @get("/instance")
            async def instance(_: Any) -> None: ...

            self.instance = instance

        @get("/defined")
        async def defined(self) -> None: ...

    assert [handler.handler_name for handler in MyController().get_route_handlers()] == ["defined", "instance"]
