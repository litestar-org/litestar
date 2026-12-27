from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict
from unittest.mock import ANY, MagicMock

import pytest
from typing_extensions import ReadOnly

from litestar import Controller, Litestar, post
from litestar._openapi.datastructures import OpenAPIContext
from litestar._openapi.request_body import create_request_body
from litestar.datastructures.upload_file import UploadFile
from litestar.di import NamedDependency, Provide
from litestar.dto import AbstractDTO, DataclassDTO, DTOConfig, DTOData
from litestar.enums import RequestEncodingType
from litestar.handlers import BaseRouteHandler
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.spec import Example, RequestBody
from litestar.params import Body, JSONBody, MultipartBody
from litestar.typing import FieldDefinition


@dataclass
class FormData:
    cv: UploadFile
    image: UploadFile


RequestBodyFactory = Callable[[BaseRouteHandler, FieldDefinition], RequestBody]


@pytest.fixture()
def openapi_context() -> OpenAPIContext:
    return OpenAPIContext(
        openapi_config=OpenAPIConfig(title="test", version="1.0.0", create_examples=True),
        plugins=[],
    )


@pytest.fixture()
def create_request(openapi_context: OpenAPIContext) -> RequestBodyFactory:
    def _factory(route_handler: BaseRouteHandler, data_field: FieldDefinition) -> RequestBody:
        return create_request_body(
            context=openapi_context,
            route_handler=route_handler,
            resolved_data_dto=route_handler.data_dto,
            data_field=data_field,
        )

    return _factory


def test_create_request_body(person_controller: type[Controller], create_request: RequestBodyFactory) -> None:
    for route in Litestar(route_handlers=[person_controller]).routes:
        for route_handler in route.route_handler_map.values():  # type: ignore[union-attr]
            handler_fields = route_handler.parsed_fn_signature.parameters
            if "data" in handler_fields:
                request_body = create_request(route_handler, handler_fields["data"])
                assert request_body


def test_request_body_schema_extra() -> None:
    @dataclass
    class RequestBody:
        foo: str

    @post()
    async def handler(
        data: Annotated[
            RequestBody,
            Body(
                title="Default title",
                schema_extra={
                    "title": "Overridden title",
                },
            ),
        ],
    ) -> Any:
        return data

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()
    component_key, resp = next(iter(schema["components"]["schemas"].items()))
    assert resp["title"] == "RequestBody"
    request_body_schema = schema["paths"]["/"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert request_body_schema["title"] == "Overridden title"
    assert request_body_schema["allOf"] == [{"$ref": f"#/components/schemas/{component_key}"}]


def test_request_body_descriptions_do_not_mutate_shared_component_schema() -> None:
    @dataclass
    class RequestBody:
        foo: str

    @post("/first")
    async def first(data: Annotated[RequestBody, Body(description="first description")]) -> Any:
        return data

    @post("/second")
    async def second(data: Annotated[RequestBody, Body(description="second description")]) -> Any:
        return data

    for handlers in ([first, second], [second, first]):
        app = Litestar(handlers)
        schema = app.openapi_schema.to_schema()
        component_key = next(k for k in schema["components"]["schemas"] if k.endswith("RequestBody"))
        assert schema["components"]["schemas"][component_key].get("description") is None

        first_schema = schema["paths"]["/first"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        second_schema = schema["paths"]["/second"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        assert first_schema["description"] == "first description"
        assert second_schema["description"] == "second description"
        assert first_schema["allOf"] == [{"$ref": f"#/components/schemas/{component_key}"}]
        assert second_schema["allOf"] == [{"$ref": f"#/components/schemas/{component_key}"}]


def test_upload_single_file_schema_generation() -> None:
    @post(path="/file-upload")
    async def handle_file_upload(data: MultipartBody[UploadFile]) -> None:
        return None

    app = Litestar([handle_file_upload])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/file-upload"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"] == {
        "properties": {"file": {"type": "string", "format": "binary", "contentMediaType": "application/octet-stream"}},
        "type": "object",
    }


def test_upload_list_of_files_schema_generation() -> None:
    @post(path="/file-list-upload")
    async def handle_file_list_upload(data: MultipartBody[list[UploadFile]]) -> None:
        return None

    app = Litestar([handle_file_list_upload])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/file-list-upload"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"] == {
        "type": "object",
        "properties": {
            "files": {
                "items": {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"},
                "type": "array",
            }
        },
    }


def test_upload_file_dict_schema_generation() -> None:
    @post(path="/file-dict-upload")
    async def handle_file_list_upload(
        data: MultipartBody[dict[str, UploadFile]],
    ) -> None:
        return None

    app = Litestar([handle_file_list_upload])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/file-dict-upload"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"] == {
        "type": "object",
        "properties": {
            "files": {
                "items": {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"},
                "type": "array",
            }
        },
    }


def test_upload_file_model_schema_generation() -> None:
    @post(path="/form-upload")
    async def handle_form_upload(data: MultipartBody[FormData]) -> None:
        return None

    app = Litestar([handle_form_upload])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/form-upload"]["post"]["requestBody"]["content"]["multipart/form-data"] == {
        "schema": {"$ref": "#/components/schemas/FormData"}
    }
    assert schema["components"] == {
        "schemas": {
            "FormData": {
                "properties": {
                    "cv": {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"},
                    "image": {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"},
                },
                "type": "object",
                "required": ["cv", "image"],
                "title": "FormData",
            }
        }
    }


def test_request_body_generation_with_dto(create_request: RequestBodyFactory) -> None:
    mock_dto = MagicMock(spec=AbstractDTO)

    @post(path="/form-upload", dto=mock_dto)
    async def handler(data: JSONBody[dict[str, Any]]) -> None:
        return None

    app = Litestar(route_handlers=[handler])
    resolved_handler = app.route_handler_method_map["/form-upload"]["POST"]
    field_definition = FieldDefinition.from_annotation(dict[str, Any])
    create_request(resolved_handler, field_definition)
    mock_dto.create_openapi_schema.assert_called_once_with(
        field_definition=field_definition, route_handler=resolved_handler, schema_creator=ANY
    )


def test_unwrap_read_only() -> None:
    class SchemaDict(TypedDict):
        id: ReadOnly[int]
        email: str

    @post("/")
    async def handler(
        data: JSONBody[SchemaDict],
    ) -> SchemaDict:
        return {"id": data["id"], "email": "new@example.com"}

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/"]["post"]["requestBody"]["content"]["application/json"] == {
        "schema": {"$ref": "#/components/schemas/test_unwrap_read_only.SchemaDict"}
    }
    assert schema["paths"]["/"]["post"]["responses"]["201"]["content"]["application/json"] == {
        "schema": {"$ref": "#/components/schemas/test_unwrap_read_only.SchemaDict"}
    }
    assert schema["components"] == {
        "schemas": {
            "test_unwrap_read_only.SchemaDict": {
                "properties": {
                    "id": {"type": "integer"},
                    "email": {"type": "string"},
                },
                "type": "object",
                "required": ["email", "id"],
                "title": "SchemaDict",
            }
        }
    }


def test_upload_optional_file_schema_generation() -> None:
    @post(path="/optional-file-upload")
    async def handle_file_upload(data: MultipartBody[UploadFile | None] = None) -> None:
        return None

    app = Litestar([handle_file_upload])
    schema = app.openapi_schema.to_schema()
    request_body = schema["paths"]["/optional-file-upload"]["post"]["requestBody"]

    assert request_body["required"] is False
    assert request_body["content"]["multipart/form-data"]["schema"] == {
        "properties": {"file": {"type": "string", "format": "binary", "contentMediaType": "application/octet-stream"}},
        "type": "object",
    }


def test_optional_data_request_body_is_not_required() -> None:
    @dataclass
    class Payload:
        name: str

    @post(path="/optional-data")
    async def handler(data: JSONBody[Payload | None] = None) -> None:
        return None

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/optional-data"]["post"]["requestBody"]["required"] is False


def test_data_request_body_is_required() -> None:
    @dataclass
    class Payload:
        name: str

    @post(path="/data")
    async def handler(data: JSONBody[Payload]) -> None:
        return None

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()

    assert schema["paths"]["/data"]["post"]["requestBody"]["required"] is True


def test_upload_optional_list_of_files_schema_generation() -> None:
    @post(path="/optional-file-list-upload")
    async def handle_file_list_upload(data: MultipartBody[list[UploadFile] | None] = None) -> None:
        return None

    app = Litestar([handle_file_list_upload])
    schema = app.openapi_schema.to_schema()
    request_body = schema["paths"]["/optional-file-list-upload"]["post"]["requestBody"]

    assert request_body["required"] is False
    assert request_body["content"]["multipart/form-data"]["schema"] == {
        "type": "object",
        "properties": {
            "files": {
                "items": {"type": "string", "contentMediaType": "application/octet-stream", "format": "binary"},
                "type": "array",
            }
        },
    }


def test_upload_file_mixed_union_keeps_alternatives() -> None:
    @post(path="/mixed-upload")
    async def handler(data: MultipartBody[UploadFile | str | None] = None) -> None:
        return None

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()
    body_schema = schema["paths"]["/mixed-upload"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]

    assert {"type": "string"} in body_schema["oneOf"]
    assert {"type": "null"} in body_schema["oneOf"]


def test_nested_optional_upload_file_keeps_null_alternative() -> None:
    @dataclass
    class Form:
        file: UploadFile | None

    @post(path="/nested-optional-upload")
    async def handler(data: MultipartBody[Form]) -> None:
        return None

    app = Litestar([handler])
    schema = app.openapi_schema.to_schema()
    form_schema = next(iter(schema["components"]["schemas"].values()))

    file_schema = form_schema["properties"]["file"]
    assert file_schema["type"] == ["string", "null"]
    assert file_schema["format"] == "binary"


@pytest.mark.parametrize("as_dto_data", [pytest.param(False, id="model"), pytest.param(True, id="dto-data")])
def test_body_only_provider_declares_documented_with_handler_dto(as_dto_data: bool) -> None:
    @dataclass
    class User:
        name: str
        secret: str = "default"

    class UserDTO(DataclassDTO[User]):
        config = DTOConfig(exclude={"secret"})

    body_type = DTOData[User] if as_dto_data else User

    async def provide_user(data: Annotated[body_type, Body()]) -> Any:  # type: ignore[valid-type]
        return data

    @post("/", dependencies={"user": Provide(provide_user)}, dto=UserDTO, return_dto=None)
    async def handler(user: NamedDependency[Any]) -> None:
        return None

    schema = Litestar(route_handlers=[handler]).openapi_schema.to_schema()

    reference = schema["paths"]["/"]["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"]
    assert set(schema["components"]["schemas"][reference.rsplit("/", 1)[1]]["properties"]) == {"name"}


def test_request_body_examples_in_openapi_schema() -> None:
    @post("/items")
    async def create_item(
        data: Annotated[
            dict[str, Any],
            Body(
                examples=[
                    Example(summary="Example A", value={"name": "Widget"}),
                    Example(id="custom-id", summary="Example B", value={"name": "Gadget"}),
                ]
            ),
        ],
    ) -> dict[str, Any]:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    examples = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert "data-example-1" in examples
    assert "custom-id" in examples
    assert examples["data-example-1"]["summary"] == "Example A"
    assert examples["custom-id"]["value"] == {"name": "Gadget"}


def test_request_body_examples_absent_when_not_set() -> None:
    @post("/items")
    async def create_item(data: JSONBody[dict[str, Any]]) -> dict[str, Any]:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    content = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]
    assert "examples" not in content


def test_request_body_example_with_description() -> None:
    @post("/items")
    async def create_item(
        data: Annotated[
            dict[str, Any],
            Body(
                examples=[
                    Example(
                        summary="Full example",
                        description="A detailed description of this example in **CommonMark**.",
                        value={"name": "Widget", "price": 9.99},
                    ),
                ]
            ),
        ],
    ) -> dict[str, Any]:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    examples = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    example = examples["data-example-1"]
    assert example["summary"] == "Full example"
    assert example["description"] == "A detailed description of this example in **CommonMark**."
    assert example["value"] == {"name": "Widget", "price": 9.99}


def test_request_body_example_with_external_value() -> None:
    @post("/items")
    async def create_item(
        data: Annotated[
            dict[str, Any],
            Body(
                examples=[
                    Example(
                        summary="External example",
                        external_value="https://example.com/samples/item.json",
                    ),
                ]
            ),
        ],
    ) -> dict[str, Any]:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    examples = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    example = examples["data-example-1"]
    assert example["summary"] == "External example"
    assert example["externalValue"] == "https://example.com/samples/item.json"
    assert "value" not in example


def test_request_body_examples_with_non_json_media_type() -> None:
    @post("/items")
    async def create_item(
        data: Annotated[
            dict[str, Any],
            Body(
                media_type=RequestEncodingType.URL_ENCODED,
                examples=[
                    Example(summary="Form example", value={"field": "value"}),
                ],
            ),
        ],
    ) -> dict[str, Any]:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    content = schema["paths"]["/items"]["post"]["requestBody"]["content"]
    assert "application/x-www-form-urlencoded" in content
    examples = content["application/x-www-form-urlencoded"]["examples"]
    assert "data-example-1" in examples
    assert examples["data-example-1"]["summary"] == "Form example"


def test_request_body_examples_with_dataclass_model() -> None:
    @dataclass
    class Item:
        name: str
        price: float

    @post("/items")
    async def create_item(
        data: Annotated[
            Item,
            Body(
                examples=[
                    Example(summary="Item example", value={"name": "Widget", "price": 9.99}),
                ]
            ),
        ],
    ) -> Item:
        return data

    app = Litestar([create_item])
    schema = app.openapi_schema.to_schema()

    examples = schema["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["examples"]
    assert "data-example-1" in examples
    assert examples["data-example-1"]["summary"] == "Item example"
    assert examples["data-example-1"]["value"] == {"name": "Widget", "price": 9.99}
