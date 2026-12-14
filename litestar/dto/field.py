"""DTO domain types."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from litestar.exceptions import ImproperlyConfiguredException

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any, Literal

    from litestar.typing import FieldDefinition

__all__ = (
    "DTO_FIELD_META_KEY",
    "DTOField",
    "Mark",
    "dto_field",
    "extract_dto_field",
)

DTO_FIELD_META_KEY = "__dto__"


class Mark(StrEnum):
    """For marking field definitions on domain models."""

    READ_ONLY = "read-only"
    """To mark a field that can be read, but not updated by clients."""
    WRITE_ONLY = "write-only"
    """To mark a field that can be written to, but not read by clients."""
    PRIVATE = "private"
    """To mark a field that can neither be read or updated by clients."""


@dataclass(frozen=True)
class DTOField:
    """For configuring DTO behavior on model fields."""

    mark: Mark | Literal["read-only", "write-only", "private"] | None = None
    """Mark the field as read-only, or private."""
    serialization_name: str | None = None
    """Name of the field in the transferred data and in the OpenAPI schema.

    An entry for the field in :attr:`DTOConfig.rename_fields <litestar.dto.config.DTOConfig.rename_fields>` takes
    precedence. Fields with a serialization name are ignored by
    :attr:`DTOConfig.rename_strategy <litestar.dto.config.DTOConfig.rename_strategy>`.

    .. versionadded:: 3.0
    """


def dto_field(
    mark: Literal["read-only", "write-only", "private"] | Mark | None = None,
    *,
    serialization_name: str | None = None,
) -> dict[str, DTOField]:
    """Create a field metadata mapping.

    Args:
        mark: A DTO mark for the field, e.g., "read-only".
        serialization_name: Name of the field in the transferred data and in the OpenAPI schema, see
            :attr:`DTOField.serialization_name`.

            .. versionadded:: 3.0

    Returns:
        A dict for setting as field metadata, such as the dataclass "metadata" field key, or the SQLAlchemy "info"
        field.

        Marking a field automates its inclusion/exclusion from DTO field definitions, depending on the DTO's purpose.
    """
    return {
        DTO_FIELD_META_KEY: DTOField(
            mark=Mark(mark) if mark is not None else None,
            serialization_name=serialization_name,
        )
    }


def extract_dto_field(field_definition: FieldDefinition, field_info_mapping: Mapping[str, Any]) -> DTOField:
    """Extract ``DTOField`` instance for a model field.

    Supports ``DTOField`` to bet set via ``Annotated`` or via a field info/metadata mapping.

    E.g., ``Annotated[str, DTOField(mark="read-only")]`` or ``info=dto_field(mark="read-only")``.

    If a value is found in ``field_info_mapping``, it is prioritized over the field definition's metadata.

    Args:
        field_definition: A field definition.
        field_info_mapping: A field metadata/info attribute mapping, e.g., SQLAlchemy's ``info`` attribute,
          or dataclasses ``metadata`` attribute.

    Returns:
        DTO field info, if any.
    """
    if inst := field_info_mapping.get(DTO_FIELD_META_KEY):
        if not isinstance(inst, DTOField):
            raise ImproperlyConfiguredException(f"DTO field info must be an instance of DTOField, got '{inst}'")
        return inst

    return next((f for f in field_definition.metadata if isinstance(f, DTOField)), DTOField())
