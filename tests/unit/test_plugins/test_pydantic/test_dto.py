# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal, Optional, Union, cast

import pydantic as pydantic_v2
import pytest
from pydantic import AwareDatetime

from litestar import Litestar, Request, post
from litestar.dto import DTOConfig
from litestar.exceptions import InvalidAnnotationException
from litestar.params import JSONBody
from litestar.plugins.pydantic import PydanticDTO, _model_dump, _model_dump_json
from litestar.status_codes import HTTP_201_CREATED
from litestar.testing import create_test_client

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from pydantic import BaseModel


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
        dict_payload = _model_dump(data)
        json_payload = _model_dump_json(data)

        headers = {"Content-Type": "application/json; charset=utf-8"}
        response = client.post(
            "/",
            content=json_payload,
            headers=headers,
        )
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == dict_payload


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
            content=_model_dump_json(data),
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


@pytest.mark.parametrize("excluded_name", ["user's note", "other'] = 2 #"])
def test_excluded_field_name_not_valid_as_string_literal(excluded_name: str) -> None:
    model = pydantic_v2.create_model("QuotedFieldName", **{"other": (int, 0), excluded_name: (int, 0)})  # type: ignore[call-overload]
    dto_config = DTOConfig(exclude={excluded_name})

    @post(
        dto=PydanticDTO[Annotated[model, dto_config]], return_dto=None, signature_namespace={"QuotedFieldName": model}
    )
    def handler(data: JSONBody[QuotedFieldName]) -> dict[str, int]:  # type: ignore[name-defined]  # noqa: F821
        return data.model_dump()  # type: ignore[no-any-return]

    with create_test_client(handler) as client:
        response = client.post("/", json={"other": 1})

    assert response.status_code == HTTP_201_CREATED
    assert response.json() == {"other": 1, excluded_name: 0}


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


class Shout(pydantic_v2.BaseModel):
    name: str

    @pydantic_v2.computed_field  # type: ignore[prop-decorator]
    @property
    def loud(self) -> str:
        return self.name.upper()


def test_pydantic_dto_does_not_require_computed_fields_in_request_data() -> None:
    @post("/", dto=PydanticDTO[Shout])
    def create_shout(data: JSONBody[Shout]) -> Shout:
        return data

    with create_test_client([create_shout]) as client:
        response = client.post("/", json={"name": "a"})
        assert response.status_code == HTTP_201_CREATED
        assert response.json() == {"name": "a", "loud": "A"}
        request_schema = client.get("/schema/openapi.json").json()["components"]["schemas"]["ShoutRequestBody"]

    assert "loud" not in request_schema["properties"]


def test_pydantic_dto_fails_at_startup_for_data_msgspec_cannot_decode() -> None:
    class First(pydantic_v2.BaseModel):
        x: int

    class Second(pydantic_v2.BaseModel):
        y: int

    class Holder(pydantic_v2.BaseModel):
        item: Union[First, Second]

    @post("/", dto=PydanticDTO[Holder], return_dto=None, signature_types=[Holder])
    async def handler(data: JSONBody[Holder]) -> None:
        return None

    with pytest.raises(InvalidAnnotationException, match="msgspec cannot decode the transfer model of"):
        Litestar([handler])
