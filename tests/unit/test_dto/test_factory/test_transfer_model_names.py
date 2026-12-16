from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Annotated, Any, ClassVar, Generic, Optional, TypeVar

import msgspec
import pytest

from litestar import Controller, Litestar, get, patch, post, put
from litestar.dto import DataclassDTO, DTOConfig, DTOData, DTOFieldDefinition, dto_field
from litestar.dto._backend import DTOBackend
from litestar.exceptions import DTOTransferTypeError, ImproperlyConfiguredException
from litestar.handlers import HTTPRouteHandler
from litestar.params import JSONBody
from litestar.types.protocols import DataclassProtocol
from litestar.typing import FieldDefinition


@dataclass
class Address:
    street: str = ""
    city: str = ""


@dataclass
class User:
    id: int = 0
    name: str = ""
    secret: str = ""


@dataclass
class Admin(User):
    level: int = 0


@dataclass
class Customer:
    id: int = 0
    billing: Address = field(default_factory=Address)
    shipping: Address = field(default_factory=Address)
    previous: list[Address] = field(default_factory=list)


@dataclass
class Node:
    id: int = 0
    parent: Optional["Node"] = None
    children: list["Node"] = field(default_factory=list)


@dataclass
class Cafe:
    id: int = 0
    address: Address = field(default_factory=Address)


Cafe.__name__ = "Zoë"


@dataclass
class Unicode:
    größe: Address = field(default_factory=Address)  # noqa: PLC2401
    grösse: Address = field(default_factory=Address)  # noqa: PLC2401


@dataclass
class Account:
    name: str = ""
    id: int = field(default=0, metadata=dto_field("read-only"))


@dataclass
class Holder:
    name: str = ""
    account: Account = field(default_factory=Account)


@dataclass
class UsersItem:
    x: int = 0


@dataclass
class ItemsItem:
    x: int = 0


UsersItem.__module__, ItemsItem.__module__ = "users", "items"
UsersItem.__name__ = UsersItem.__qualname__ = ItemsItem.__name__ = ItemsItem.__qualname__ = "Item"


class UserDTO(DataclassDTO[User]):
    config = DTOConfig(exclude={"secret"})


class UserPublicDTO(DataclassDTO[User]):
    config = DTOConfig(exclude={"secret", "id"})


class CustomerDTO(DataclassDTO[Customer]):
    config = DTOConfig()


class NodeDTO(DataclassDTO[Node]):
    config = DTOConfig(max_nested_depth=2)


class UniDTO(DataclassDTO[Unicode]):
    config = DTOConfig()


class NamedCustomerDTO(DataclassDTO[Customer]):
    __schema_name__ = "CustomerOut"
    config = DTOConfig()


class AccountDTO(DataclassDTO[Account]):
    __schema_name__ = "Account"


class HolderDTO(DataclassDTO[Holder]):
    __schema_name__ = "Holder"
    config = DTOConfig(exclude={"account"})


def same_dto_on_several_handlers() -> list[HTTPRouteHandler]:
    @get("/u", return_dto=UserDTO)
    async def get_user() -> User:
        return User()

    @get("/us", return_dto=UserDTO)
    async def list_users() -> list[User]:
        return []

    @get("/u2", return_dto=UserDTO)
    async def other_user() -> User:
        return User()

    return [get_user, list_users, other_user]


def two_dtos_over_one_model() -> list[HTTPRouteHandler]:
    @post("/u", dto=UserPublicDTO, return_dto=UserDTO)
    async def create_user(data: JSONBody[User]) -> User:
        return data

    @get("/u", return_dto=UserPublicDTO)
    async def get_user() -> User:
        return User()

    @get("/u2", return_dto=UserDTO)
    async def get_user2() -> User:
        return User()

    return [create_user, get_user, get_user2]


def nested_by_two_paths_and_in_a_list() -> list[HTTPRouteHandler]:
    @get("/c", return_dto=CustomerDTO)
    async def get_customer() -> Customer:
        return Customer()

    return [get_customer]


def self_reference() -> list[HTTPRouteHandler]:
    @get("/n", return_dto=NodeDTO)
    async def get_node() -> Node:
        return Node()

    return [get_node]


def unusual_class_names() -> list[HTTPRouteHandler]:
    @get("/a", return_dto=DataclassDTO[Cafe])
    async def get_anonymous_cafe() -> Cafe:
        return Cafe()

    @get("/x", return_dto=UniDTO)
    async def uni() -> Unicode:
        return Unicode()

    return [get_anonymous_cafe, uni]


def model_subclass() -> list[HTTPRouteHandler]:
    @get("/u", return_dto=UserDTO)
    async def get_user() -> User:
        return User()

    @get("/a", return_dto=UserDTO)
    async def get_admin() -> Admin:
        return Admin()

    return [get_user, get_admin]


def schema_name_with_same_fields_in_both_directions() -> list[HTTPRouteHandler]:
    @post("/c", dto=NamedCustomerDTO)
    async def create(data: JSONBody[Customer]) -> Customer:
        return data

    @get("/c", return_dto=NamedCustomerDTO)
    async def read() -> Customer:
        return Customer()

    return [create, read]


def schema_name_with_directional_field_under_excluded_parent() -> list[HTTPRouteHandler]:
    @post("/h", dto=HolderDTO, return_dto=HolderDTO)
    async def create(data: JSONBody[Holder]) -> Holder:
        return data

    return [create]


def component_names(handlers: list[Any]) -> list[str]:
    return sorted(Litestar(handlers).openapi_schema.components.schemas)


def transfer_models(app: Litestar) -> set[type[Any]]:
    return {
        backend.transfer_model_type
        for route in app.routes
        for handler in getattr(route, "route_handler_map", {}).values()
        for backend in (handler._dto_data_backend, handler._dto_return_backend)
        if backend is not None
    }


@pytest.mark.parametrize(
    ("make_handlers", "expected_models"),
    [
        (same_dto_on_several_handlers, 1),
        (two_dtos_over_one_model, 3),
        (schema_name_with_same_fields_in_both_directions, 1),
        (schema_name_with_directional_field_under_excluded_parent, 1),
    ],
)
def test_handlers_with_the_same_dto_share_one_transfer_model(
    make_handlers: Callable[[], list[HTTPRouteHandler]], expected_models: int
) -> None:
    assert len(transfer_models(Litestar(make_handlers()))) == expected_models


def test_two_applications_do_not_share_transfer_models() -> None:
    handlers = same_dto_on_several_handlers()
    first, second = Litestar(handlers), Litestar(handlers)

    assert sorted(first.openapi_schema.components.schemas) == ["UserDTOResponseBody"]
    assert sorted(second.openapi_schema.components.schemas) == ["UserDTOResponseBody"]
    assert transfer_models(first).isdisjoint(transfer_models(second))


def schema_name_with_read_only_field() -> list[HTTPRouteHandler]:
    @post("/a", dto=AccountDTO)
    async def create(data: JSONBody[Account]) -> Account:
        return data

    return [create]


def schema_name_with_read_only_field_request_only() -> list[HTTPRouteHandler]:
    @post("/a", dto=AccountDTO, return_dto=None)
    async def create(data: JSONBody[Account]) -> None:
        return None

    return [create]


def anonymous_dtos_over_one_model_with_the_same_config() -> list[HTTPRouteHandler]:
    config = DTOConfig(exclude={"id"})

    @post("/u", dto=DataclassDTO[Annotated[User, config]], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @put("/u", dto=DataclassDTO[Annotated[User, config]], return_dto=None)
    async def replace(data: JSONBody[User]) -> None:
        return None

    @get("/u", return_dto=DataclassDTO[User])
    async def read() -> User:
        return User()

    return [create, replace, read]


def anonymous_dtos_over_one_model_with_equal_configs() -> list[HTTPRouteHandler]:
    @post("/u", dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @put("/u", dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
    async def replace(data: JSONBody[User]) -> None:
        return None

    return [create, replace]


def anonymous_dtos_over_one_model_with_different_configs() -> list[HTTPRouteHandler]:
    @post("/u", dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @patch("/u", dto=DataclassDTO[Annotated[User, DTOConfig(partial=True)]], return_dto=None)
    async def update(data: JSONBody[DTOData[User]]) -> None:
        return None

    @post("/u/search", dto=DataclassDTO[User], return_dto=None)
    async def search(data: JSONBody[User]) -> None:
        return None

    return [create, update, search]


def make_read_dto(model: Any, module: str) -> Any:
    class ReadDTO(DataclassDTO[model]):
        config = DTOConfig()

    ReadDTO.__module__ = module
    return ReadDTO


def same_named_dtos_in_two_modules() -> list[HTTPRouteHandler]:
    users_read_dto, items_read_dto = make_read_dto(User, "app.users.dto"), make_read_dto(Customer, "app.items.dto")

    @get("/u", return_dto=users_read_dto)
    async def get_user() -> User:
        return User()

    @get("/c", return_dto=items_read_dto)
    async def get_customer() -> Customer:
        return Customer()

    return [get_user, get_customer]


def anonymous_dtos_over_same_named_models_in_two_modules() -> list[HTTPRouteHandler]:
    @get("/u", return_dto=DataclassDTO[UsersItem])
    async def get_users_item() -> UsersItem:
        return UsersItem()

    @get("/i", return_dto=DataclassDTO[ItemsItem])
    async def get_items_item() -> ItemsItem:
        return ItemsItem()

    return [get_users_item, get_items_item]


@pytest.mark.parametrize(
    ("make_handlers", "expected"),
    [
        (same_dto_on_several_handlers, ["UserDTOResponseBody"]),
        (two_dtos_over_one_model, ["UserDTOResponseBody", "UserPublicDTORequestBody", "UserPublicDTOResponseBody"]),
        (
            nested_by_two_paths_and_in_a_list,
            [
                "CustomerDTOResponseBody",
                "CustomerDTOResponseBody.billing",
                "CustomerDTOResponseBody.previous",
                "CustomerDTOResponseBody.shipping",
            ],
        ),
        (
            self_reference,
            [
                "NodeDTOResponseBody",
                "NodeDTOResponseBody.children",
                "NodeDTOResponseBody.children.children",
                "NodeDTOResponseBody.children.parent",
                "NodeDTOResponseBody.parent",
                "NodeDTOResponseBody.parent.children",
                "NodeDTOResponseBody.parent.parent",
            ],
        ),
        (
            unusual_class_names,
            [
                "UniDTOResponseBody",
                "UniDTOResponseBody.gr_f6_dfe",
                "UniDTOResponseBody.gr_f6sse",
                "Zo_ebResponseBody",
                "Zo_ebResponseBody.address",
            ],
        ),
        (model_subclass, ["UserDTOAdminResponseBody", "UserDTOResponseBody"]),
        (
            schema_name_with_same_fields_in_both_directions,
            ["CustomerOut", "CustomerOut.billing", "CustomerOut.previous", "CustomerOut.shipping"],
        ),
        (schema_name_with_directional_field_under_excluded_parent, ["Holder"]),
        (schema_name_with_read_only_field, ["AccountRequestBody", "AccountResponseBody"]),
        (schema_name_with_read_only_field_request_only, ["AccountRequestBody"]),
        (anonymous_dtos_over_one_model_with_the_same_config, ["UserRequestBody", "UserResponseBody"]),
        (anonymous_dtos_over_one_model_with_equal_configs, ["create_UserRequestBody", "replace_UserRequestBody"]),
        (
            anonymous_dtos_over_one_model_with_different_configs,
            ["UserRequestBody", "create_UserRequestBody", "update_UserRequestBody"],
        ),
        (
            same_named_dtos_in_two_modules,
            [
                "ReadDTOResponseBody.billing",
                "ReadDTOResponseBody.previous",
                "ReadDTOResponseBody.shipping",
                "items_dto_ReadDTOResponseBody",
                "users_dto_ReadDTOResponseBody",
            ],
        ),
        (anonymous_dtos_over_same_named_models_in_two_modules, ["items_ItemResponseBody", "users_ItemResponseBody"]),
    ],
)
def test_component_names_in_any_registration_order(
    make_handlers: Callable[[], list[HTTPRouteHandler]], expected: list[str]
) -> None:
    handlers = make_handlers()

    assert component_names(handlers) == component_names(handlers[::-1]) == expected


def test_anonymous_dto_with_a_config_is_named_after_its_model_until_another_one_uses_the_name() -> None:
    create, update, _ = anonymous_dtos_over_one_model_with_different_configs()

    assert component_names([create]) == ["UserRequestBody"]
    assert component_names([create, update]) == ["create_UserRequestBody", "update_UserRequestBody"]


def test_anonymous_dto_used_by_several_handlers_is_qualified_by_the_first_one_by_name() -> None:
    read_dto = DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]]

    @get("/b", return_dto=read_dto)
    async def read_b() -> User:
        return User()

    @get("/a", return_dto=read_dto)
    async def read_a() -> list[User]:
        return []

    @get("/c", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]])
    async def read_c() -> User:
        return User()

    assert component_names([read_b, read_a]) == ["UserResponseBody"]
    assert component_names([read_b, read_a, read_c]) == ["read_a_UserResponseBody", "read_c_UserResponseBody"]


def test_anonymous_dtos_of_handlers_with_the_same_name_are_qualified_by_their_path() -> None:
    class Users(Controller):
        path = "/users"

        @post(dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
        async def create(self, data: JSONBody[User]) -> None:
            return None

    class Admins(Controller):
        path = "/admins"

        @post(dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]], return_dto=None)
        async def create(self, data: JSONBody[User]) -> None:
            return None

    assert component_names([Users, Admins]) == ["Admins_create_UserRequestBody", "Users_create_UserRequestBody"]


def test_anonymous_dto_is_qualified_when_a_dto_class_has_its_name() -> None:
    class UserNamed(DataclassDTO[User]):
        __schema_name__ = "UserResponseBody"
        config = DTOConfig(exclude={"secret"})

    UserNamed.__module__ = User.__module__

    @get("/n", return_dto=UserNamed)
    async def read_named() -> User:
        return User()

    @get("/u", return_dto=DataclassDTO[User])
    async def read() -> User:
        return User()

    assert component_names([read_named, read]) == ["UserResponseBody", "read_UserResponseBody"]
    assert component_names([read, read_named]) == ["UserResponseBody", "read_UserResponseBody"]


def test_subscripted_generic_dto_with_a_schema_name_keeps_it_in_both_directions() -> None:
    class ThingDTO(DataclassDTO[T], Generic[T]):
        __schema_name__ = "Thing"
        config = DTOConfig(exclude={"secret"})

    @post("/a", dto=ThingDTO[User], return_dto=ThingDTO[User])
    async def create(data: JSONBody[User]) -> User:
        return data

    @post("/b", dto=ThingDTO[User])
    async def replace(data: JSONBody[User]) -> User:
        return data

    assert component_names([create, replace]) == ["Thing"]


def test_anonymous_dtos_of_handlers_with_the_same_qualified_name_get_distinct_names() -> None:
    def make_handler(path: str, config: DTOConfig) -> HTTPRouteHandler:
        @get(path, return_dto=DataclassDTO[Annotated[User, config]])
        async def read() -> User:
            return User()

        return read

    @get("/c", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"name"})]])
    async def read_1() -> User:
        return User()

    handlers = [
        make_handler("/a", DTOConfig(exclude={"id"})),
        make_handler("/b", DTOConfig(exclude={"secret"})),
        read_1,
    ]

    assert len(component_names(handlers)) == 3
    assert len(component_names(handlers[::-1])) == 3


def test_generic_wrapper_of_a_qualified_anonymous_dto() -> None:
    @get("/a", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]])
    async def read_a() -> Page[User]:
        return Page(items=[])

    @get("/b", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]])
    async def read_b() -> Page[User]:
        return Page(items=[])

    assert component_names([read_a, read_b]) == [
        "Page_read_a_UserResponseBody_",
        "Page_read_b_UserResponseBody_",
        "read_a_UserResponseBody",
        "read_b_UserResponseBody",
    ]


def test_anonymous_dtos_with_different_configs_validate_with_their_own_config() -> None:
    create, update, _ = anonymous_dtos_over_one_model_with_different_configs()
    schemas = Litestar([create, update]).openapi_schema.to_schema()["components"]["schemas"]

    assert sorted(schemas["create_UserRequestBody"]["properties"]) == ["name", "secret"]
    assert sorted(schemas["update_UserRequestBody"]["properties"]) == ["id", "name", "secret"]
    assert schemas["update_UserRequestBody"]["required"] == []


def test_subscripted_generic_dto_subclasses_are_named_after_their_class_and_model() -> None:
    class WriteDTO(DataclassDTO[T], Generic[T]):
        config = DTOConfig(exclude={"id"})

    class PatchDTO(DataclassDTO[T], Generic[T]):
        config = DTOConfig(exclude={"id"}, partial=True)

    @post("/u", dto=WriteDTO[User], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @patch("/u", dto=PatchDTO[User], return_dto=None)
    async def update(data: JSONBody[DTOData[User]]) -> None:
        return None

    assert component_names([create, update]) == ["PatchDTOUserRequestBody", "WriteDTOUserRequestBody"]


def test_named_subclasses_of_anonymous_dtos_over_one_model_with_different_configs() -> None:
    class CreateUser(DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]]):
        pass

    @post("/u", dto=CreateUser, return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @patch("/u", dto=DataclassDTO[Annotated[User, DTOConfig(partial=True)]], return_dto=None)
    async def update(data: JSONBody[DTOData[User]]) -> None:
        return None

    assert component_names([create, update]) == ["CreateUserRequestBody", "UserRequestBody"]


def test_same_named_dto_classes_in_one_module_are_qualified_by_handler() -> None:
    first, second = make_read_dto(User, "app.dto"), make_read_dto(Address, "app.dto")

    @get("/u", return_dto=first)
    async def get_user() -> User:
        return User()

    @get("/a", return_dto=second)
    async def get_address() -> Address:
        return Address()

    expected = ["get_address_ReadDTOResponseBody", "get_user_ReadDTOResponseBody"]
    assert component_names([get_user]) == ["ReadDTOResponseBody"]
    assert component_names([get_user, get_address]) == component_names([get_address, get_user]) == expected


def test_dto_classes_with_the_same_schema_name_fail_at_startup() -> None:
    class First(DataclassDTO[User]):
        __schema_name__ = "Out"

    class Second(DataclassDTO[Address]):
        __schema_name__ = "Out"

    @get("/u", return_dto=First)
    async def get_user() -> User:
        return User()

    @get("/a", return_dto=Second)
    async def get_address() -> Address:
        return Address()

    with pytest.raises(ImproperlyConfiguredException, match=r"'Out'.*\.First' and .*\.Second'.*'__schema_name__'"):
        Litestar([get_user, get_address])


def test_anonymous_dtos_without_a_config_over_same_named_models_of_one_module_are_qualified() -> None:
    @dataclass
    class FirstItem:
        a: int = 0

    @dataclass
    class SecondItem:
        b: int = 0

    FirstItem.__name__ = SecondItem.__name__ = "Item"

    @get("/a", return_dto=DataclassDTO[FirstItem])
    async def read_a() -> FirstItem:
        return FirstItem()

    @get("/b", return_dto=DataclassDTO[SecondItem])
    async def read_b() -> SecondItem:
        return SecondItem()

    expected = ["read_a_ItemResponseBody", "read_b_ItemResponseBody"]
    assert component_names([read_a, read_b]) == component_names([read_b, read_a]) == expected


def test_subscript_of_an_anonymous_generic_dto_is_named_after_its_model() -> None:
    write_dto: Any = DataclassDTO.__class_getitem__(Annotated[T, DTOConfig(exclude={"id"})])  # pyright: ignore

    @post("/u", dto=write_dto[User], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    assert component_names([create]) == ["UserRequestBody"]


def test_qualified_component_has_its_name_as_title() -> None:
    create, update, _ = anonymous_dtos_over_one_model_with_different_configs()
    schemas = Litestar([create, update]).openapi_schema.components.schemas

    assert {name: schema.title for name, schema in schemas.items()} == {
        "create_UserRequestBody": "create_UserRequestBody",
        "update_UserRequestBody": "update_UserRequestBody",
    }


def test_backend_class_creating_its_own_transfer_model() -> None:
    class Backend(DTOBackend):
        def create_transfer_model_type(self, model_name: str, field_definitions: Any) -> Any:
            return msgspec.defstruct("Custom", [("id", int)])

    class CustomDTO(DataclassDTO[User]):
        @classmethod
        def create_for_field_definition(cls, *args: Any, **kwargs: Any) -> Any:
            return super().create_for_field_definition(*args, **{**kwargs, "backend_cls": Backend})

    @get("/u", return_dto=CustomDTO)
    async def get_user() -> User:
        return User()

    assert component_names([get_user]) == ["Custom"]


def test_backend_without_application_has_the_same_names_and_no_sharing() -> None:
    first, second = (
        UserDTO.create_for_field_definition(FieldDefinition.from_annotation(User), handler_id="h") for _ in range(2)
    )

    assert first.transfer_model_type.__name__ == second.transfer_model_type.__name__
    assert first.transfer_model_type.__name__ == "UserDTOResponseBody"
    assert first.transfer_model_type is not second.transfer_model_type


def test_parse_model_names_the_transfer_model_after_the_dto_by_default() -> None:
    backend = UserDTO.create_for_field_definition(FieldDefinition.from_annotation(User), handler_id="h")

    config = UserDTO.config
    field_definitions = backend.parse_model(
        User, exclude=config.exclude, include=config.include, rename_fields=config.rename_fields
    )

    assert field_definitions == backend.parsed_field_definitions


def test_field_paths_get_distinct_names() -> None:
    @dataclass
    class Leaf:
        x: int = 1

    @dataclass
    class OtherLeaf:
        y: int = 1

    @dataclass
    class Branch:
        b: OtherLeaf = field(default_factory=OtherLeaf)

    @dataclass
    class Root:
        a_b: Leaf = field(default_factory=Leaf)
        a: Branch = field(default_factory=Branch)

    class RootDTO(DataclassDTO[Root]):
        config = DTOConfig(max_nested_depth=2)

    @get("/", return_dto=RootDTO, sync_to_thread=False)
    def handler() -> Root:
        return Root()

    schemas = Litestar([handler]).openapi_schema.components.schemas

    assert {name: sorted(schema.properties or {}) for name, schema in schemas.items()} == {
        "RootDTOResponseBody": ["a", "a_b"],
        "RootDTOResponseBody.a": ["b"],
        "RootDTOResponseBody.a.b": ["y"],
        "RootDTOResponseBody.a_b": ["x"],
    }


T = TypeVar("T", bound=DataclassProtocol)


@dataclass
class Page(Generic[T]):
    items: list[T]


def test_generic_wrapper_component_is_named_without_module_paths() -> None:
    @get("/", return_dto=UserDTO, sync_to_thread=False)
    def handler() -> Page[User]:
        return Page(items=[])

    schemas = Litestar([handler]).openapi_schema.components.schemas

    assert set(schemas) == {"UserDTOResponseBody", "Page_UserDTOResponseBody_"}


def test_backends_of_one_dto_model_and_direction_parse_the_model_once() -> None:
    class CountingDTO(DataclassDTO[Customer]):
        parsed: ClassVar[list[Any]] = []

        @classmethod
        def generate_field_definitions(cls, model_type: Any) -> Generator[DTOFieldDefinition, None, None]:
            cls.parsed.append(model_type)
            return super().generate_field_definitions(model_type)

    def handler(path: str) -> HTTPRouteHandler:
        @get(path, return_dto=CountingDTO, sync_to_thread=False)
        def read() -> list[Customer]:
            return []

        return read

    Litestar([handler("/")])
    parsed_by_one, CountingDTO.parsed = CountingDTO.parsed, []
    app = Litestar([handler("/a"), handler("/b"), handler("/c")])
    backends = [
        h._dto_return_backend
        for route in app.routes
        for h in getattr(route, "route_handler_map", {}).values()
        if h._dto_return_backend is not None
    ]

    assert CountingDTO.parsed == parsed_by_one
    assert len(backends) == 3
    assert len({(id(b.transfer_model_type), id(b.parsed_field_definitions)) for b in backends}) == 1


@dataclass
class Unenforceable:
    x: Annotated[int, msgspec.Meta(min_length=1)] = 0


class UnenforceableDTO(DataclassDTO[Unenforceable]):
    __schema_name__ = "Unenforceable"


@pytest.mark.parametrize("response_first", [False, True])
def test_request_backend_sharing_a_response_model_checks_its_own_at_startup(response_first: bool) -> None:
    @get("/", return_dto=UnenforceableDTO, sync_to_thread=False)
    def read() -> Unenforceable:
        return Unenforceable()

    @post("/", dto=UnenforceableDTO, return_dto=None, sync_to_thread=False)
    def write(data: JSONBody[Unenforceable]) -> None:
        return None

    with pytest.raises(DTOTransferTypeError, match=r"handler='write'\] msgspec cannot decode .* field 'x'"):
        Litestar([read, write] if response_first else [write, read])


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        pytest.param(("First", "Second"), ["First", "Second"], id="schema-name-set-after-creation"),
        pytest.param((None, None), ["CustomerResponseBody", "CustomerResponseBody"], id="unnamed"),
    ],
)
def test_anonymous_dto_classes_do_not_reuse_each_others_transfer_model(
    names: tuple[Optional[str], Optional[str]], expected: list[str]
) -> None:
    handlers = []
    for path, name in zip(("/a", "/b"), names, strict=True):
        dto = DataclassDTO[Customer]
        if name is not None:
            dto.__schema_name__ = name

        @get(path, return_dto=dto, sync_to_thread=False)
        def read() -> Customer:
            return Customer()

        handlers.append(read)

    app = Litestar(handlers)

    backends = [app.route_handler_method_map[path]["GET"]._dto_return_backend for path in ("/a", "/b")]
    assert [backend.transfer_model_type.__name__ for backend in backends if backend] == expected


def test_dto_class_with_a_bracket_in_its_name_is_named_after_itself() -> None:
    dto = type("Read[User]", (DataclassDTO[User],), {})

    @get("/", return_dto=dto, sync_to_thread=False)
    def handler() -> User:
        return User()

    assert component_names([handler]) == ["Read_5bUser_5dResponseBody"]


def test_dto_subclass_whose_mixin_skips_init_subclass_is_named_after_itself() -> None:
    class Mixin:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

    class ReadUser(Mixin, DataclassDTO[User]):
        pass

    @get("/", return_dto=ReadUser, sync_to_thread=False)
    def handler() -> User:
        return User()

    assert component_names([handler]) == ["ReadUserResponseBody"]


U = TypeVar("U")


@dataclass
class Pair(Generic[T, U]):
    first: T
    second: U


def test_generic_wrapper_schema_key_with_a_repeated_transfer_model() -> None:
    from litestar._openapi.datastructures import _get_normalized_schema_key

    transfer_model: Any = UserDTO.create_for_field_definition(
        FieldDefinition.from_annotation(User), handler_id="h"
    ).transfer_model_type
    key = _get_normalized_schema_key(FieldDefinition.from_annotation(Pair[transfer_model, transfer_model]))

    assert key[-1] == "Pair_UserDTOResponseBody_UserDTOResponseBody_"
    assert key.count("_backend") == 1


def test_dto_named_like_a_nested_transfer_model_of_another_dto_fails_at_startup() -> None:
    class BillingDTO(DataclassDTO[Address]):
        __schema_name__ = "CustomerOut.billing"

    @get("/c", return_dto=NamedCustomerDTO)
    async def get_customer() -> Customer:
        return Customer()

    @get("/a", return_dto=BillingDTO)
    async def get_address() -> Address:
        return Address()

    with pytest.raises(ImproperlyConfiguredException, match=r"'CustomerOut\.billing'"):
        Litestar([get_customer, get_address])


def test_nested_models_of_a_tuple_are_numbered() -> None:
    @dataclass
    class Trip:
        ends: tuple[Address, Address]
        stop: Optional[Address] = None

    @get("/", return_dto=DataclassDTO[Trip])
    async def get_trip() -> Trip:
        return Trip(ends=(Address(), Address()))

    assert component_names([get_trip]) == [
        "TripResponseBody",
        "TripResponseBody.ends.0",
        "TripResponseBody.ends.1",
        "TripResponseBody.stop",
    ]
