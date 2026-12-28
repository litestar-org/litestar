from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic_core import core_schema

from litestar.datastructures import UploadFile

if TYPE_CHECKING:
    from pydantic import GetCoreSchemaHandler, GetJsonSchemaHandler
    from pydantic.json_schema import JsonSchemaValue

__all__ = ("PydanticUploadFile",)


class PydanticUploadFile(UploadFile):
    """An :class:`UploadFile <litestar.datastructures.UploadFile>` that can be the type of a field of a pydantic model.

    .. versionadded:: 3.0
    """

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        return core_schema.is_instance_schema(cls)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return {"type": "string", "format": "binary", "contentMediaType": "application/octet-stream"}
