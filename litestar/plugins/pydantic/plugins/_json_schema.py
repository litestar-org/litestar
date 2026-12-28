from collections.abc import Sequence
from typing import Any, Literal

import pydantic

from litestar.dto.field import DTO_FIELD_META_KEY
from litestar.exceptions import ImproperlyConfiguredException

__all__ = ("generate",)


def generate(
    types: Sequence[Any], mode: Literal["validation", "serialization"], by_alias: bool
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return the JSON schema of each type for ``mode``, and the definitions by name.
    The fields of a response have their aliases as names if ``by_alias``.
    """
    # pydantic decides which names a request has: the aliases before 2.14, since then
    # what the model validates by
    options: dict[str, Any] = {"by_alias": by_alias} if mode == "serialization" else {}
    try:
        schemas, result = pydantic.TypeAdapter.json_schemas(
            [(index, mode, pydantic.TypeAdapter(type_)) for index, type_ in enumerate(types)], **options
        )
    except (pydantic.PydanticUserError, KeyError) as exc:
        if len(types) > 1:
            # the error does not say which model it is about
            for type_ in types:
                generate([type_], mode, by_alias)
        reason = exc.message if isinstance(exc, pydantic.PydanticUserError) else f"the reference {exc} has no target"
        raise ImproperlyConfiguredException(f"Cannot document {types[0]!r}: {reason}") from exc

    definitions: dict[str, dict[str, Any]] = result.get("$defs", {})
    for definition in definitions.values():
        for property_schema in definition.get("properties", {}).values():
            property_schema.pop(DTO_FIELD_META_KEY, None)
    return [schemas[index, mode] for index in range(len(types))], definitions
