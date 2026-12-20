from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from litestar._openapi.schema_generation.schema import SchemaCreator

__all__ = ("TYPE_KEY", "Definition", "Library", "SchemaMode")

SchemaMode = Literal["validation", "serialization"]

TYPE_KEY = "x-litestar-type"
"""In a generated JSON schema: the key of a type. The schema that Litestar has for the type takes its place."""


@dataclass(frozen=True, eq=False)
class Definition:
    """A JSON schema that a library generated for ``type``."""

    type: Any
    schema: dict[str, Any]
    definitions: "Mapping[str, Definition]" = field(repr=False)
    """The definitions of the same call, by the value of a ``$ref`` to them"""
    name: str | None = None
    """The name of the schema, if only the library documents the type: for a dataclass in a Pydantic model, the schema
    plugins have another schema.
    """
    identity: Any = None
    """What tells the schema apart from the others that the library has for ``type``, equal in every call: a type
    alias has no ``type``, and a generic class can have one for all its type arguments.
    """


class Library(ABC):
    """Generates the schemas of the types that it validates."""

    name: str

    @abstractmethod
    def generate(self, types: Sequence[Any], creator: "SchemaCreator") -> Mapping[Any, Definition]:
        """Generate the schemas of ``types`` in the mode of ``creator``, and of the types in them.

        Returns:
            The definitions by their type, without the types that the library cannot document.
        """

    def to_input_example(self, value: Any) -> Any:
        """Convert an instance of a type of the library to a value that validation accepts."""
        raise TypeError(f"Cannot convert {value!r} to an input value")
