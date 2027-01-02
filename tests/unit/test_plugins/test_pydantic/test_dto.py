# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Generic, Literal, Optional, TypeVar, cast

import pydantic as pydantic_v2
import pytest
from pydantic import AwareDatetime

from litestar import Litestar, Request, post
from litestar.dto import DTOConfig, DTOField, Mark
from litestar.params import JSONBody
from litestar.plugins.pydantic import PydanticDTO
from litestar.status_codes import HTTP_201_CREATED
from litestar.testing import TestClient, create_test_client

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from pydantic import BaseModel

T = TypeVar("T")


class Page(pydantic_v2.BaseModel, Generic[T]):
    items: list[T]
    total: int = 0


class Described(pydantic_v2.BaseModel):
    name: str = pydantic_v2.Field(title="Full name", examples=["Ada"])


def test_aware_datetime_serialization_v2() -> None:
    class PydanticAwareDatetimeModel(pydantic_v2.BaseModel):
        tz_aware_datetime: AwareDatetime

    class AwareDatetimeDTO(PydanticDTO[PydanticAwareDatetimeModel]):
        pass

    @post(dto=AwareDatetimeDTO, signature_types=[PydanticAwareDatetimeModel])
    def handler(data: JSONBody[PydanticAwareDatetimeModel]) -> PydanticAwareDatetimeModel:
        return data

    with create_test_client(handler) as client:
        data = PydanticAwareDatetimeModel(tz_aware_datetime=datetime.now(tz=UTC))
        dict_payload = data.model_dump(mode="json")
        json_payload = data.model_dump_json()

        headers = {"Content-Type": "application/json; charset=utf-8"}
        response = client.post(
            "/",
            content=json_payload,
            headers=headers,
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == dict_payload


def test_marks_are_applied_to_downtyped_fields() -> None:
    class Model(pydantic_v2.BaseModel):
        name: str
        email: Annotated[pydantic_v2.EmailStr, DTOField(mark=Mark.PRIVATE)] = "private@example.com"
        created_at: Annotated[AwareDatetime, DTOField(mark=Mark.READ_ONLY)] = datetime(2020, 1, 1, tzinfo=UTC)

    @post(dto=PydanticDTO[Model], signature_types=[Model])
    def handler(data: JSONBody[Model]) -> Model:
        return data

    with create_test_client(handler) as client:
        response = client.post("/", json={"name": "a", "created_at": "1999-01-01T00:00:00Z"})

    assert response.status_code == HTTP_201_CREATED
    assert response.json() == {"name": "a", "created_at": "2020-01-01T00:00:00Z"}


def test_schema_required_fields_with_pydantic_dto(base_model: type[BaseModel]) -> None:
    class PydanticUser(base_model):  # type: ignore[misc, valid-type]
        age: int
        name: str

    class UserDTO(PydanticDTO[PydanticUser]):
        pass

    @post(dto=UserDTO, return_dto=None, signature_types=[PydanticUser])
    def handler(data: JSONBody[PydanticUser], request: Request) -> dict:
        schema = request.app.openapi_schema
        return schema.to_schema()

    with create_test_client(handler) as client:
        data = PydanticUser(name="A", age=10)
        headers = {"Content-Type": "application/json; charset=utf-8"}
        received = client.post(
            "/",
            content=data.model_dump_json(),
            headers=headers,
        )
        required = next(iter(received.json()["components"]["schemas"].values()))["required"]
        assert len(required) == 2


def test_field_definition_implicit_optional_default(base_model: type[BaseModel]) -> None:
    class Model(base_model):  # type: ignore[misc, valid-type]
        a: Optional[str]

    dto_type = PydanticDTO[Model]
    field_defs = list(dto_type.generate_field_definitions(Model))
    assert len(field_defs) == 1
    assert field_defs[0].default is None


def test_pydantic_field_descriptions(create_module: Callable[[str], ModuleType]) -> None:
    module = create_module(
        """
from litestar import Litestar, get
from litestar.plugins.pydantic import PydanticDTO
from litestar.dto import DTOConfig
from pydantic import BaseModel, Field
from typing_extensions import Annotated

class User(BaseModel):
    id: Annotated[
        int,
        Field(description="This is a test (id description).", gt=1),
    ]

class DataCollectionDTO(PydanticDTO[User]):
    config = DTOConfig(rename_strategy="camel")

@get("/user", return_dto=DataCollectionDTO, sync_to_thread=False)
def get_user() -> User:
    return User(id=user_id)

app = Litestar(route_handlers=[get_user])
        """
    )
    app = cast(Litestar, module.app)
    schema = app.openapi_schema
    assert schema.components.schemas is not None
    component_schema = schema.components.schemas["DataCollectionDTOResponseBody"]
    assert component_schema.properties is not None
    assert component_schema.properties["id"].description == "This is a test (id description)."
    assert component_schema.properties["id"].exclusive_minimum == 1  # type: ignore[union-attr]


def test_dto_field_serialization_name(create_module: Callable[[str], ModuleType]) -> None:
    # https://github.com/litestar-org/litestar/issues/2817
    module = create_module(
        """
from typing import Annotated

from pydantic import BaseModel

from litestar import Litestar, post
from litestar.dto import DTOConfig, DTOField
from litestar.params import JSONBody
from litestar.plugins.pydantic import PydanticDTO

class Inner(BaseModel):
    some_value: Annotated[int, DTOField(serialization_name="someValue")]

class Outer(BaseModel):
    id: str
    first_name: Annotated[str, DTOField(serialization_name="firstName")]
    inner: Inner
    last_name: Annotated[str, DTOField(serialization_name="surname")]

config = DTOConfig(rename_fields={"last_name": "family_name"}, rename_strategy="upper")

@post("/", dto=PydanticDTO[Annotated[Outer, config]], sync_to_thread=False)
def handler(data: JSONBody[Outer]) -> Outer:
    assert (data.id, data.first_name, data.inner.some_value, data.last_name) == ("1", "a", 2, "b")
    return data

app = Litestar(route_handlers=[handler])
"""
    )
    expected = {"ID": "1", "firstName": "a", "INNER": {"someValue": 2}, "family_name": "b"}

    with TestClient(cast(Litestar, module.app)) as client:
        response = client.post("/", json=expected)
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == expected

        schemas = client.app.openapi_schema.components.schemas
        assert schemas is not None
        for suffix in ("RequestBody", "ResponseBody"):
            assert schemas[f"handler_Outer{suffix}"].properties.keys() == expected.keys()  # type: ignore[union-attr]
            assert schemas[f"handler_Outer{suffix}.inner"].properties.keys() == {"someValue"}  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "model_config_option, forbid_unknown_fields_default, expected_dto_config_option",
    [
        ("forbid", False, True),
        ("forbid", True, True),
        ("allow", False, False),
        ("allow", True, True),
        ("ignore", True, True),
        ("ignore", False, False),
    ],
)
def test_forbid_unknown_fields_if_forbid_extra_is_set_v2(
    forbid_unknown_fields_default: bool,
    model_config_option: Literal["forbid", "allow", "ignore"],
    expected_dto_config_option: bool,
) -> None:
    class Model(pydantic_v2.BaseModel):
        a: str
        model_config = pydantic_v2.ConfigDict(extra=model_config_option)

    dto_config = DTOConfig(
        max_nested_depth=2,
        # config set on the pydantic model should take precedence
        forbid_unknown_fields=forbid_unknown_fields_default,
    )
    dto = PydanticDTO[Annotated[Model, dto_config]]

    assert dto.config.forbid_unknown_fields is expected_dto_config_option
    # ensure the config is merged
    assert dto.config.max_nested_depth == 2


def test_generic_model_resolves_its_type_parameters() -> None:
    @post(dto=PydanticDTO[Page[int]], signature_types=[Page])
    def handler(data: JSONBody[Page[int]]) -> Page[int]:
        return data

    with create_test_client(handler) as client:
        assert client.post("/", json={"items": [1, 2]}).json() == {"items": [1, 2], "total": 0}
        assert client.post("/", json={"items": ["a"]}).status_code == 400
        schemas = client.app.openapi_schema.to_schema()["components"]["schemas"]

    (request,) = (schema for name, schema in schemas.items() if name.endswith("RequestBody"))
    assert request["properties"]["items"] == {"type": "array", "items": {"type": "integer"}}


def test_field_title_and_examples_are_documented() -> None:
    @post(dto=PydanticDTO[Described], return_dto=None, signature_types=[Described])
    def handler(data: JSONBody[Described]) -> None:
        return None

    schemas = Litestar([handler]).openapi_schema.to_schema()["components"]["schemas"]

    (request,) = schemas.values()
    assert request["properties"]["name"] == {"type": "string", "title": "Full name", "examples": ["Ada"]}


def test_dtos_over_a_model_forbidding_extra_share_one_transfer_model() -> None:
    class Model(pydantic_v2.BaseModel):
        model_config = pydantic_v2.ConfigDict(extra="forbid")
        a: int = 0

    @post("/a", dto=PydanticDTO[Model], return_dto=None, signature_namespace={"Model": Model})
    async def create(data: JSONBody[Model]) -> None:
        return None

    @post("/b", dto=PydanticDTO[Model], return_dto=None, signature_namespace={"Model": Model})
    async def replace(data: JSONBody[Model]) -> None:
        return None

    assert list(Litestar([create, replace]).openapi_schema.components.schemas) == ["ModelRequestBody"]
