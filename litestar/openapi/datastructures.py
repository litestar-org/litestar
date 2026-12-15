from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypeAlias

from litestar.enums import MediaType

if TYPE_CHECKING:
    from litestar.openapi.spec import Example
    from litestar.types import DataContainerType


__all__ = ("ResponseSpec", "ResponseStatusCodeRange")

ResponseStatusCodeRange: TypeAlias = Literal["1XX", "2XX", "3XX", "4XX", "5XX", "default"]
"""A range of status codes, or ``"default"``, as a key of the ``responses`` of a route handler."""


@dataclass
class ResponseSpec:
    """Container type of additional responses."""

    data_container: DataContainerType | None
    """A model that describes the content of the response."""
    generate_examples: bool = field(default=True)
    """Generate examples for the response content."""
    description: str = field(default="Additional response")
    """A description of the response."""
    media_type: MediaType | str = field(default=MediaType.JSON)
    """Response media type."""
    examples: list[Example] | None = field(default=None)
    """A list of Example models."""
