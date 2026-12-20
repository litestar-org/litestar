from abc import abstractmethod
from functools import partial
from typing import TYPE_CHECKING

from litestar.plugins import OpenAPISchemaPlugin

if TYPE_CHECKING:
    from litestar._openapi.schema_generation.schema import SchemaCreator
    from litestar.openapi.spec.reference import Reference
    from litestar.openapi.spec.schema import Schema
    from litestar.typing import FieldDefinition

__all__ = ("MsgspecRoutedPlugin",)


class MsgspecRoutedPlugin(OpenAPISchemaPlugin):
    """A built-in schema plugin whose types msgspec documents.

    Subclasses implement ``_own_schema`` for the types that msgspec cannot document, and for the transfer models of a
    DTO. A subclass that overrides ``to_openapi_schema`` documents every type itself.
    """

    def to_openapi_schema(
        self, field_definition: "FieldDefinition", schema_creator: "SchemaCreator"
    ) -> "Schema | Reference":
        """Given a type annotation, transform it into an OpenAPI schema class.

        Args:
            field_definition: FieldDefinition instance.
            schema_creator: An instance of the schema creator class

        Returns:
            An :class:`OpenAPI <litestar.openapi.spec.schema.Schema>` instance.
        """
        is_overridden = type(self).to_openapi_schema is not MsgspecRoutedPlugin.to_openapi_schema
        # the transfer models of a DTO are documented by Litestar, with the titles, descriptions and examples of the model
        if is_overridden or hasattr(field_definition.annotation, "__schema_group__"):
            return self._own_schema(field_definition, schema_creator)

        from litestar._openapi.schema_generation.library._msgspec import MSGSPEC

        return schema_creator.for_library(
            field_definition, MSGSPEC, fallback=partial(self._own_schema, field_definition, schema_creator)
        )

    @abstractmethod
    def _own_schema(self, field_definition: "FieldDefinition", schema_creator: "SchemaCreator") -> "Schema | Reference":
        """Document ``field_definition`` without msgspec."""
