from typing import Any

from litestar import Litestar, get
from litestar._openapi.plugin import OpenAPIPlugin
from litestar.openapi.datastructures import ResponseSpec
from litestar.openapi.spec import Example
from litestar.plugins import CheckFinding


def _check(app: Litestar) -> list[CheckFinding]:
    return list(app.plugins.get(OpenAPIPlugin).check(app))


def test_valid_schema() -> None:
    @get("/", sync_to_thread=False)
    def handler() -> None: ...

    app = Litestar([handler])

    assert _check(app) == []
    assert app.plugins.get(OpenAPIPlugin)._openapi is None


def test_duplicate_operation_id() -> None:
    @get("/one", operation_id="dup", sync_to_thread=False)
    def one() -> None: ...

    @get("/two", operation_id="dup", sync_to_thread=False)
    def two() -> None: ...

    (finding,) = _check(Litestar([one, two]))

    assert finding.code == "openapi.schema-error"
    assert finding.level == "error"
    assert finding.message.startswith("operation_ids must be unique")


def test_schema_cannot_be_encoded() -> None:
    @get(
        "/",
        responses={400: ResponseSpec(data_container=dict[str, str], examples=[Example(value=object())])},
        sync_to_thread=False,
    )
    def handler() -> None: ...

    (finding,) = _check(Litestar([handler]))

    assert finding.code == "openapi.schema-error"


def test_schema_is_encoded_with_type_encoders() -> None:
    class Custom: ...

    @get(
        "/",
        responses={400: ResponseSpec(data_container=dict[str, str], examples=[Example(value=Custom())])},
        sync_to_thread=False,
    )
    def handler() -> None: ...

    assert _check(Litestar([handler], type_encoders={Custom: lambda _: "custom"})) == []


def test_other_exception() -> None:
    def create_operation_id(*_: Any) -> str:
        raise KeyError("name")

    @get("/", operation_id=create_operation_id, sync_to_thread=False)
    def handler() -> None: ...

    (finding,) = _check(Litestar([handler]))

    assert finding.message.startswith("KeyError('name')")


def test_openapi_disabled() -> None:
    assert _check(Litestar([], openapi_config=None)) == []
