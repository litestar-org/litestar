from __future__ import annotations

from typing import Any

import pydantic
import pytest

from litestar import Litestar, Router, get, post
from litestar.datastructures import UploadFile
from litestar.exceptions import ImproperlyConfiguredException
from litestar.openapi import OpenAPIConfig
from litestar.params import JSONBody, MultipartBody
from litestar.plugins.pydantic import (
    PydanticConfig,
    PydanticDIPlugin,
    PydanticInitPlugin,
    PydanticPlugin,
    PydanticSchemaPlugin,
    PydanticUploadFile,
)
from litestar.testing import create_test_client
from tests.helpers import PREFIX, body_schema, components, response_schema


class User(pydantic.BaseModel):
    full_name: str | None = pydantic.Field(default=None, alias="fullName")
    age: int = 0


@get("/")
async def get_user() -> User:
    return User(fullName="Ann")


@post("/")
async def create_user(data: JSONBody[User]) -> int:
    return data.age


def test_config_of_layer() -> None:
    router = Router("/alias", route_handlers=[get_user], plugin_configs=[PydanticConfig(by_alias=True)])

    with create_test_client([get_user, router]) as client:
        assert client.get("/").json() == {"full_name": "Ann", "age": 0}
        assert client.get("/alias").json() == {"fullName": "Ann", "age": 0}

        document = client.app.openapi_schema.to_schema()

    assert response_schema(document, "/", "get") == {"$ref": f"{PREFIX}User"}
    assert response_schema(document, "/alias", "get") == {"$ref": f"{PREFIX}User_2"}
    assert list(components(document)["User"]["properties"]) == ["full_name", "age"]
    assert list(components(document)["User_2"]["properties"]) == ["fullName", "age"]


@pytest.mark.parametrize(
    "config, expected",
    [
        pytest.param(PydanticConfig(exclude={"age"}), {"full_name": "Ann"}, id="exclude"),
        pytest.param(PydanticConfig(include={"age"}), {"age": 0}, id="include"),
        pytest.param(PydanticConfig(exclude_defaults=True), {"full_name": "Ann"}, id="exclude_defaults"),
        pytest.param(PydanticConfig(exclude_unset=True), {"full_name": "Ann"}, id="exclude_unset"),
    ],
)
def test_config_of_handler_is_used_to_encode(config: PydanticConfig, expected: dict[str, Any]) -> None:
    @get("/", plugin_configs=[config])
    async def handler() -> User:
        return User(fullName="Ann")

    with create_test_client([handler]) as client:
        assert client.get("/").json() == expected


def test_config_of_handler_is_used_to_decode() -> None:
    @post("/strict", plugin_configs=[PydanticConfig(validate_strict=True)])
    async def strict(data: JSONBody[User]) -> int:
        return data.age

    with create_test_client([create_user, strict]) as client:
        assert client.post("/", json={"age": "1"}).json() == 1
        assert client.post("/strict", json={"age": "1"}).status_code == 400


def test_config_without_alias_has_schema_of_no_config() -> None:
    calls: list[Any] = []

    class Plugin(PydanticPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: Any) -> Any:
            calls.append(config)
            return super().get_json_schemas(types, mode, config)

    router = Router("/other", route_handlers=[get_user], plugin_configs=[PydanticConfig(exclude_none=True)])

    document = Litestar([get_user, router], plugins=[Plugin()]).openapi_schema.to_schema()

    assert calls == [None]
    assert list(components(document)) == ["User"]


def test_config_with_alias_has_request_schema_of_no_config() -> None:
    calls: list[Any] = []

    class Plugin(PydanticPlugin):
        def get_json_schemas(self, types: Any, mode: Any, config: Any) -> Any:
            calls.append((mode, config))
            return super().get_json_schemas(types, mode, config)

    router = Router("/alias", route_handlers=[create_user], plugin_configs=[PydanticConfig(by_alias=True)])

    document = Litestar([create_user, router], plugins=[Plugin()]).openapi_schema.to_schema()

    assert calls == [("decode", None)]
    assert list(components(document)) == ["User"]


def test_options_of_plugin_are_config_of_application() -> None:
    app = Litestar([get_user], plugins=[PydanticPlugin(prefer_alias=True, exclude_none=True)])

    assert app.plugin_configs == (PydanticConfig(by_alias=True, exclude_none=True),)


@pytest.mark.parametrize("plugin_class", [PydanticInitPlugin, PydanticSchemaPlugin, PydanticDIPlugin])
def test_deprecated_plugins(plugin_class: type[PydanticPlugin]) -> None:
    with pytest.warns(DeprecationWarning, match=f"{plugin_class.__name__}.*PydanticPlugin"):
        plugin = plugin_class()

    with create_test_client([get_user, create_user], plugins=[plugin]) as client:
        assert client.get("/").json() == {"full_name": "Ann", "age": 0}
        assert client.post("/", json={"age": 2}).json() == 2
        assert list(components(client.app.openapi_schema.to_schema())) == ["User-Input", "User-Output"]


@pytest.mark.parametrize("plugin_class", [PydanticInitPlugin, PydanticSchemaPlugin])
def test_deprecated_plugin_with_prefer_alias(plugin_class: type[PydanticPlugin]) -> None:
    with pytest.warns(DeprecationWarning):
        plugin = plugin_class(prefer_alias=True)

    with create_test_client([get_user], plugins=[plugin]) as client:
        assert client.get("/").json() == {"fullName": "Ann", "age": 0}


def test_init_plugin_subclass_overrides_encoders_and_decoders() -> None:
    options: list[Any] = []

    class Plugin(PydanticInitPlugin):
        @classmethod
        def encoders(cls, *args: Any, **kwargs: Any) -> dict[Any, Any]:
            options.append(kwargs)
            return {pydantic.BaseModel: lambda model: "encoded"}

        @classmethod
        def decoders(cls, validate_strict: bool = False) -> list[Any]:
            options.append(validate_strict)
            return [(lambda type_: type_ is User, lambda type_, value: User(age=100))]

    with pytest.warns(DeprecationWarning):
        plugin = Plugin(prefer_alias=True, exclude_none=True, validate_strict=True)

    with create_test_client([get_user, create_user], plugins=[plugin]) as client:
        assert client.get("/").json() == "encoded"
        assert client.post("/", json={"age": 2}).json() == 100

    assert options == [
        {
            "exclude": None,
            "exclude_defaults": False,
            "exclude_none": True,
            "exclude_unset": False,
            "include": None,
            "prefer_alias": True,
            "round_trip": False,
        },
        True,
    ]


def test_plugins_with_the_same_options() -> None:
    with pytest.warns(DeprecationWarning):
        plugins = [PydanticInitPlugin(prefer_alias=True), PydanticSchemaPlugin(prefer_alias=True)]

    with create_test_client([get_user], plugins=plugins) as client:
        assert client.get("/").json() == {"fullName": "Ann", "age": 0}


def test_plugins_with_different_options_raise() -> None:
    with pytest.warns(DeprecationWarning):
        plugins = [PydanticInitPlugin(exclude_none=True), PydanticSchemaPlugin(prefer_alias=True)]

    with pytest.raises(
        ImproperlyConfiguredException,
        match=r"PydanticInitPlugin has PydanticConfig\(by_alias=False, .*exclude_none=True.* and "
        r"PydanticSchemaPlugin has PydanticConfig\(by_alias=True, .*exclude_none=False",
    ):
        Litestar([get_user], plugins=plugins)


def test_upload_file_in_model() -> None:
    class Form(pydantic.BaseModel):
        name: str
        file: PydanticUploadFile

    @post("/")
    async def handler(data: MultipartBody[Form]) -> str:
        return f"{data.name}: {(await data.file.read()).decode()}"

    with create_test_client([handler], signature_types=[Form]) as client:
        assert client.post("/", data={"name": "notes"}, files={"file": b"content"}).text == "notes: content"

        schema = components(client.app.openapi_schema.to_schema())["Form"]

    assert schema["properties"]["file"] == {
        "type": "string",
        "format": "binary",
        "contentMediaType": "application/octet-stream",
        "title": "File",
    }


def test_upload_file_class_of_application_is_kept() -> None:
    class OtherUploadFile(UploadFile):
        pass

    assert Litestar().upload_file_class is PydanticUploadFile
    assert Litestar(upload_file_class=OtherUploadFile).upload_file_class is OtherUploadFile


class Account(pydantic.BaseModel):
    account_id: int = pydantic.Field(alias="accountId")


def test_generated_examples_have_the_names_of_request_and_response() -> None:
    @get("/")
    async def get_account() -> Account:
        raise NotImplementedError

    @post("/")
    async def create_account(data: JSONBody[Account]) -> None: ...

    router = Router("/alias", route_handlers=[get_account], plugin_configs=[PydanticConfig(by_alias=True)])
    app = Litestar(
        [get_account, create_account, router], openapi_config=OpenAPIConfig("Test", "1", create_examples=True)
    )

    document = app.openapi_schema.to_schema()

    (request_example,) = body_schema(document)["examples"]
    (response_example,) = response_schema(document, "/", "get")["examples"]
    (alias_response_example,) = response_schema(document, "/alias", "get")["examples"]
    assert list(request_example) == ["accountId"]
    assert list(response_example) == ["account_id"]
    assert list(alias_response_example) == ["accountId"]


def test_generated_request_example_of_model_that_validates_by_name() -> None:
    class ByName(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(validate_by_alias=False, validate_by_name=True)

        account_id: int = pydantic.Field(alias="accountId")

    @post("/")
    async def handler(data: JSONBody[ByName]) -> None: ...

    app = Litestar([handler], signature_types=[ByName], openapi_config=OpenAPIConfig("Test", "1", create_examples=True))

    (example,) = body_schema(app.openapi_schema.to_schema())["examples"]
    assert list(example) == ["account_id"]
