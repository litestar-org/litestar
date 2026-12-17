import gc
import weakref
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Annotated, Any, ClassVar, Generic, Optional, TypeVar

import msgspec
import pytest

from litestar import Controller, Litestar, Router, get, patch, post, put
from litestar.dto import DataclassDTO, DTOConfig, DTOData, DTOFieldDefinition, dto_field
from litestar.dto._backend import DTOBackend
from litestar.exceptions import DTOTransferTypeError, ImproperlyConfiguredException
from litestar.handlers import HTTPRouteHandler
from litestar.params import JSONBody
from litestar.types.protocols import DataclassProtocol

T = TypeVar("T", bound=DataclassProtocol)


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
UsersItem.__qualname__ = ItemsItem.__qualname__ = "Item"


@dataclass
class Page(Generic[T]):
    items: list[T]


class UserDTO(DataclassDTO[User]):
    config = DTOConfig(exclude={"secret"})


class UserPublicDTO(DataclassDTO[User]):
    config = DTOConfig(exclude={"secret", "id"})


class CustomerDTO(DataclassDTO[Customer]):
    pass


class NodeDTO(DataclassDTO[Node]):
    config = DTOConfig(max_nested_depth=2)


class NamedCustomerDTO(DataclassDTO[Customer]):
    __schema_name__ = "CustomerOut"


class AccountDTO(DataclassDTO[Account]):
    __schema_name__ = "Account"


class HolderDTO(DataclassDTO[Holder]):
    __schema_name__ = "Holder"
    config = DTOConfig(exclude={"account"})


def components(*handlers: Any) -> dict[str, list[str]]:
    """The names of the component schemas, each with those of its properties"""
    schemas = Litestar(handlers).openapi_schema.components.schemas
    return {name: sorted(schema.properties or {}) for name, schema in schemas.items()}


def same_dto_on_several_handlers() -> list[HTTPRouteHandler]:
    @get("/u", return_dto=UserDTO)
    async def get_user() -> User:
        return User()

    @get("/us", return_dto=UserDTO)
    async def list_users() -> list[User]:
        return []

    return [get_user, list_users]


def two_dtos_over_one_model() -> list[HTTPRouteHandler]:
    @post("/u", dto=UserPublicDTO, return_dto=UserDTO)
    async def create_user(data: JSONBody[User]) -> User:
        return data

    @get("/u", return_dto=UserPublicDTO)
    async def get_user() -> User:
        return User()

    return [create_user, get_user]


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


def schema_name_with_read_only_field() -> list[HTTPRouteHandler]:
    @post("/a", dto=AccountDTO)
    async def create(data: JSONBody[Account]) -> Account:
        return data

    return [create]


def schema_name_with_read_only_field_under_excluded_parent() -> list[HTTPRouteHandler]:
    @post("/h", dto=HolderDTO)
    async def create(data: JSONBody[Holder]) -> Holder:
        return data

    return [create]


def subscripts_without_a_config() -> list[HTTPRouteHandler]:
    @post("/u", dto=DataclassDTO[User], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @put("/u", dto=DataclassDTO[User], return_dto=None)
    async def replace(data: JSONBody[User]) -> None:
        return None

    return [create, replace]


def subscripts_with_different_configs() -> list[HTTPRouteHandler]:
    @post("/u", dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @patch("/u", dto=DataclassDTO[Annotated[User, DTOConfig(partial=True)]], return_dto=None)
    async def update(data: JSONBody[DTOData[User]]) -> None:
        return None

    return [create, update]


def subscripts_over_same_named_models_in_two_modules() -> list[HTTPRouteHandler]:
    @get("/u", return_dto=DataclassDTO[UsersItem])
    async def get_users_item() -> UsersItem:
        return UsersItem()

    @get("/i", return_dto=DataclassDTO[ItemsItem])
    async def get_items_item() -> ItemsItem:
        return ItemsItem()

    return [get_users_item, get_items_item]


def subscripts_of_generic_dto_classes() -> list[HTTPRouteHandler]:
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

    return [create, update]


def same_named_dtos_in_two_controllers() -> list[type[Controller]]:
    class Users(Controller):
        path = "/u"

        class ReadDTO(DataclassDTO[User]):
            pass

        @get(return_dto=ReadDTO)
        async def read(self) -> User:
            return User()

    class Addresses(Controller):
        path = "/a"

        class ReadDTO(DataclassDTO[Address]):
            pass

        @get(return_dto=ReadDTO)
        async def read(self) -> Address:
            return Address()

    return [Users, Addresses]


def subscripts_on_same_named_handlers_in_two_controllers() -> list[type[Controller]]:
    class Users(Controller):
        path = "/u"

        @post(dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
        async def create(self, data: JSONBody[User]) -> None:
            return None

    class Admins(Controller):
        path = "/a"

        @post(dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]], return_dto=None)
        async def create(self, data: JSONBody[User]) -> None:
            return None

    return [Users, Admins]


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
        (model_subclass, ["UserDTOAdminResponseBody", "UserDTOResponseBody"]),
        (
            schema_name_with_same_fields_in_both_directions,
            ["CustomerOut", "CustomerOut.billing", "CustomerOut.previous", "CustomerOut.shipping"],
        ),
        (schema_name_with_read_only_field, ["AccountRequestBody", "AccountResponseBody"]),
        (schema_name_with_read_only_field_under_excluded_parent, ["Holder"]),
        (subscripts_without_a_config, ["UserRequestBody"]),
        (subscripts_with_different_configs, ["create_UserRequestBody", "update_UserRequestBody"]),
        (subscripts_over_same_named_models_in_two_modules, ["items_ItemResponseBody", "users_ItemResponseBody"]),
        (subscripts_of_generic_dto_classes, ["PatchDTOUserRequestBody", "WriteDTOUserRequestBody"]),
        (same_named_dtos_in_two_controllers, ["Addresses_ReadDTOResponseBody", "Users_ReadDTOResponseBody"]),
        (
            subscripts_on_same_named_handlers_in_two_controllers,
            ["Admins_create_UserRequestBody", "Users_create_UserRequestBody"],
        ),
    ],
)
def test_component_names_in_any_registration_order(make_handlers: Callable[[], list[Any]], expected: list[str]) -> None:
    handlers = make_handlers()

    assert list(components(*handlers)) == list(components(*handlers[::-1])) == expected


def test_subscript_without_a_config_is_one_class() -> None:
    config = DTOConfig()

    assert DataclassDTO[User] is DataclassDTO[User]
    assert DataclassDTO[User] is not DataclassDTO[Admin]
    assert DataclassDTO[Annotated[User, config]] is not DataclassDTO[Annotated[User, config]]


def test_subscript_is_freed_with_its_application() -> None:
    def use_subscript() -> Any:
        @dataclass
        class Local:
            x: int = 0

        @get("/", return_dto=DataclassDTO[Local])
        async def handler() -> Local:
            return Local()

        Litestar([handler]).openapi_schema
        return weakref.ref(DataclassDTO[Local])

    subscript = use_subscript()
    gc.collect()

    assert subscript() is None


def test_subscript_with_a_config_is_named_after_the_first_handler_in_the_schema() -> None:
    read_dto = DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]]

    @get("/hidden", return_dto=read_dto, include_in_schema=False)
    async def hidden() -> User:
        return User()

    @get("/b", return_dto=read_dto)
    async def read_b() -> User:
        return User()

    @get("/a", return_dto=read_dto)
    async def read_a() -> list[User]:
        return []

    @post("/c", dto=read_dto, return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    assert list(components(hidden, read_b, read_a, create)) == ["create_UserRequestBody", "read_b_UserResponseBody"]


def test_subscript_with_a_config_is_named_after_its_schema_name() -> None:
    write_dto = DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]]
    write_dto.__schema_name__ = "UserWrite"

    @post("/u", dto=write_dto, return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @put("/u", dto=write_dto, return_dto=None)
    async def replace(data: JSONBody[User]) -> None:
        return None

    assert components(create, replace) == {"UserWrite": ["name", "secret"]}


def test_subclass_of_a_subscript_with_a_config_is_named_after_itself() -> None:
    class CreateUser(DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]]):
        pass

    @post("/u", dto=CreateUser, return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    assert components(create) == {"CreateUserRequestBody": ["name", "secret"]}


def test_handler_under_two_routers_has_one_component() -> None:
    @post("/u", dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]], return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    routers = [Router(path, route_handlers=[create]) for path in ("/v1", "/v2")]

    assert list(components(*routers)) == ["create_UserRequestBody"]


def test_generic_wrapper_is_named_after_the_handler_of_its_dto() -> None:
    @get("/a", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"id"})]])
    async def read_a() -> Page[User]:
        return Page(items=[])

    @get("/b", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]])
    async def read_b() -> Page[User]:
        return Page(items=[])

    assert list(components(read_a, read_b)) == [
        f"read_a_Page_{__name__}.UserResponseBody_",
        "read_a_UserResponseBody",
        f"read_b_Page_{__name__}.UserResponseBody_",
        "read_b_UserResponseBody",
    ]


def test_title_includes_the_handler() -> None:
    schemas = Litestar(subscripts_with_different_configs()).openapi_schema.components.schemas

    assert [schema.title for schema in schemas.values()] == ["create_UserRequestBody", "update_UserRequestBody"]


def test_same_named_dto_classes_have_their_own_schemas() -> None:
    def make_dto(model: Any) -> Any:
        class ReadDTO(DataclassDTO[model]):
            pass

        return ReadDTO

    @get("/u", return_dto=make_dto(User))
    async def get_user() -> User:
        return User()

    @get("/a", return_dto=make_dto(Address))
    async def get_address() -> Address:
        return Address()

    assert components(get_user, get_address) == {
        "ReadDTOResponseBody": ["id", "name", "secret"],
        "ReadDTOResponseBody_2": ["city", "street"],
    }


def test_nested_models_of_one_field_have_their_own_schemas() -> None:
    @dataclass
    class Trip:
        ends: tuple[Address, User]

    @get("/", return_dto=DataclassDTO[Trip])
    async def get_trip() -> Trip:
        return Trip(ends=(Address(), User()))

    assert components(get_trip) == {
        "TripResponseBody": ["ends"],
        "TripResponseBody.ends": ["city", "street"],
        "TripResponseBody.ends_2": ["id", "name", "secret"],
    }


@pytest.mark.parametrize(
    ("received", "returned"),
    [
        pytest.param("user", "address", id="no suffix"),
        pytest.param("user", "account", id="suffix on the returned one"),
        pytest.param("account", "address", id="suffix on the received one"),
        pytest.param("account", "account", id="different suffixes"),
    ],
)
def test_dtos_with_the_same_schema_name_raise(received: str, returned: str) -> None:
    class ReceivedUser(DataclassDTO[User]):
        __schema_name__ = "Out"

    class ReceivedAccount(DataclassDTO[Account]):
        __schema_name__ = "Out"

    class ReturnedAddress(DataclassDTO[Address]):
        __schema_name__ = "Out"

    class ReturnedAccount(DataclassDTO[Account]):
        __schema_name__ = "Out"

    @post("/u", dto=ReceivedUser, return_dto=None)
    async def receive_user(data: JSONBody[User]) -> None:
        return None

    @post("/c", dto=ReceivedAccount, return_dto=None)
    async def receive_account(data: JSONBody[Account]) -> None:
        return None

    @get("/a", return_dto=ReturnedAddress)
    async def return_address() -> Address:
        return Address()

    @get("/c", return_dto=ReturnedAccount)
    async def return_account() -> Account:
        return Account()

    app = Litestar(
        [
            {"user": receive_user, "account": receive_account}[received],
            {"address": return_address, "account": return_account}[returned],
        ]
    )

    with pytest.raises(ImproperlyConfiguredException, match=r"'__schema_name__'.*'Out'.*\.Received.*\.Returned"):
        app.openapi_schema


def test_schema_name_of_a_dto_is_kept_if_a_model_has_it() -> None:
    @get("/a", return_dto=AccountDTO)
    async def read_account() -> Account:
        return Account()

    class UserAsAddress(DataclassDTO[User]):
        __schema_name__ = "Address"

    @get("/u", return_dto=UserAsAddress)
    async def read_user() -> User:
        return User()

    @get("/address")
    async def read_address() -> Address:
        return Address()

    module = __name__.replace(".", "_")
    assert components(read_user, read_address) == {
        "Address": ["id", "name", "secret"],
        f"{module}_Address": ["city", "street"],
    }


def test_handlers_and_applications_share_the_transfer_model_of_a_dto() -> None:
    handlers = same_dto_on_several_handlers()
    transfer_models = {
        route.route_handler_map["GET"]._dto_return_backend.transfer_model_type  # type: ignore[union-attr]
        for app in (Litestar(handlers), Litestar(handlers))
        for route in app.routes
        if route.path in ("/u", "/us")
    }

    assert len(transfer_models) == 1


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

    assert components(get_user) == {"Custom": ["id"]}


def test_backends_of_one_dto_model_and_direction_parse_the_model_once_per_process() -> None:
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
    parsed_by_first_app, CountingDTO.parsed = CountingDTO.parsed, []
    app = Litestar([handler("/a"), handler("/b"), handler("/c")])
    backends = [
        h._dto_return_backend
        for route in app.routes
        for h in getattr(route, "route_handler_map", {}).values()
        if h._dto_return_backend is not None
    ]

    assert parsed_by_first_app
    assert CountingDTO.parsed == []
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

    with pytest.raises(
        DTOTransferTypeError, match=r"handler='write'\] msgspec cannot decode the transfer model of 'Unenforceable'"
    ):
        Litestar([read, write] if response_first else [write, read])


def test_dto_subclass_whose_mixin_skips_init_subclass_is_named_after_itself() -> None:
    class Mixin:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            pass

    class ReadUser(Mixin, DataclassDTO[User]):
        pass

    @get("/", return_dto=ReadUser)
    async def handler() -> User:
        return User()

    assert list(components(handler)) == ["ReadUserResponseBody"]


def test_dto_config_replaced_after_use_creates_a_new_transfer_model() -> None:
    class ReadUser(DataclassDTO[User]):
        config = DTOConfig(exclude={"secret"})

    @get("/", return_dto=ReadUser)
    async def handler() -> User:
        return User()

    before = components(handler)
    ReadUser.config = DTOConfig(exclude={"id"})
    after = components(handler)

    assert "secret" not in before["ReadUserResponseBody"]
    assert "secret" in after["ReadUserResponseBody"]
    assert "id" not in after["ReadUserResponseBody"]


def test_replaced_config_applies_to_both_directions() -> None:
    class UserDTO(DataclassDTO[User]):
        config = DTOConfig(exclude={"secret"})

    @post("/", dto=UserDTO, return_dto=None)
    async def create(data: JSONBody[User]) -> None:
        return None

    @get("/", return_dto=UserDTO)
    async def read() -> User:
        return User()

    @put("/", dto=UserDTO, return_dto=None)
    async def replace(data: JSONBody[User]) -> None:
        return None

    app = Litestar([read])
    UserDTO.config = DTOConfig(exclude={"id"})

    assert app.openapi_schema
    assert components(create, read, replace) == {
        "UserDTORequestBody": ["name", "secret"],
        "UserDTOResponseBody": ["name", "secret"],
    }


def test_replaced_config_of_a_dto_with_a_schema_name() -> None:
    class NamedDTO(DataclassDTO[Account]):
        __schema_name__ = "Account"

    @post("/", dto=NamedDTO, return_dto=None)
    async def create(data: JSONBody[Account]) -> None:
        return None

    @get("/", return_dto=NamedDTO)
    async def read() -> Account:
        return Account()

    app = Litestar([read])
    NamedDTO.config = DTOConfig(exclude={"id"})

    assert app.openapi_schema
    assert components(create, read) == {"Account": ["name"]}


def test_schema_name_set_after_use() -> None:
    class ReadUser(DataclassDTO[User]):
        pass

    @get("/", return_dto=ReadUser)
    async def handler() -> User:
        return User()

    app = Litestar([handler])
    ReadUser.__schema_name__ = "UserOut"

    assert app.openapi_schema
    assert list(components(handler)) == ["UserOut"]


def test_transfer_models_are_freed_with_their_application() -> None:
    class ReadUser(DataclassDTO[User]):
        pass

    class ReadNode(DataclassDTO[Node]):
        pass

    def use_dtos() -> Any:
        @dataclass
        class Local(User):
            x: int = 0

        @get("/user", return_dto=ReadUser)
        async def get_user() -> Local:
            return Local()

        @get("/node", return_dto=ReadNode)
        async def get_node() -> Node:
            return Node()

        app = Litestar([get_user, get_node])
        assert app.openapi_schema
        assert len(ReadUser._transfer_model_infos) == len(ReadNode._transfer_model_infos) == 1
        return weakref.ref(Local)

    model = use_dtos()
    gc.collect()

    assert model() is None
    assert not ReadUser._transfer_model_infos
    assert not ReadNode._transfer_model_infos


def test_model_with_dotted_type_arguments_in_its_name() -> None:
    @dataclass
    class Parametrized:
        x: int = 0

    Parametrized.__qualname__ = "Parametrized[Outer.Inner]"

    @get("/", return_dto=DataclassDTO[Parametrized])
    async def handler() -> Parametrized:
        return Parametrized()

    assert list(components(handler)) == ["Parametrized_Outer.Inner_ResponseBody"]


def test_subscript_with_a_config_on_a_lambda_handler_has_a_valid_component_key() -> None:
    def create() -> User:
        return User()

    create.__name__ = create.__qualname__ = "<lambda>"
    handler = get("/", return_dto=DataclassDTO[Annotated[User, DTOConfig(exclude={"secret"})]], sync_to_thread=False)(
        create
    )

    assert list(components(handler)) == ["_lambda__UserResponseBody"]


def test_subscript_of_a_generic_subscript_with_a_config_is_named_after_its_handler() -> None:
    read_dto = DataclassDTO[Annotated[T, DTOConfig(exclude={"secret"})]]  # pyright: ignore[reportGeneralTypeIssues]
    public_dto = DataclassDTO[Annotated[T, DTOConfig(exclude={"secret", "id"})]]  # pyright: ignore[reportGeneralTypeIssues]

    @get("/r", return_dto=read_dto[User])  # pyright: ignore[reportInvalidTypeArguments]
    async def read() -> User:
        return User()

    @get("/p", return_dto=public_dto[User])  # pyright: ignore[reportInvalidTypeArguments]
    async def public() -> User:
        return User()

    assert components(read, public) == components(public, read)
    assert components(read, public) == {
        "public_UserResponseBody": ["name"],
        "read_UserResponseBody": ["id", "name"],
    }
