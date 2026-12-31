from __future__ import annotations

from typing import TYPE_CHECKING, Any

from litestar._openapi.schema_generation import SchemaCreator
from litestar._openapi.schema_generation.utils import get_formatted_examples
from litestar.enums import RequestEncodingType
from litestar.openapi.spec.media_type import OpenAPIMediaType
from litestar.openapi.spec.request_body import RequestBody
from litestar.params import BodyKwarg

__all__ = ("create_request_body",)


if TYPE_CHECKING:
    from litestar._openapi.datastructures import OpenAPIContext
    from litestar.dto import AbstractDTO
    from litestar.handlers.base import BaseRouteHandler
    from litestar.openapi.spec import Example, Reference
    from litestar.typing import FieldDefinition


def create_request_body(
    context: OpenAPIContext,
    route_handler: BaseRouteHandler,
    resolved_data_dto: type[AbstractDTO] | None,
    data_field: FieldDefinition,
    signature_namespace: dict[str, Any] | None = None,
) -> RequestBody:
    """Create a RequestBody instance for the given route handler's data field.

    Args:
        context: The OpenAPIContext instance.
        route_handler: The route handler.
        resolved_data_dto: The resolved data dto.
        data_field: The data field.
        signature_namespace: Additional names for forward reference resolution.

    Returns:
        A RequestBody instance.
    """
    media_type: RequestEncodingType | str = RequestEncodingType.JSON
    schema_creator = SchemaCreator.from_openapi_context(
        context,
        signature_namespace=signature_namespace,
        schema_mode="decode",
        plugin_configs=route_handler.plugin_configs,
        handler_type_encoders=route_handler.type_encoders,
        handler_type_decoders=route_handler.type_decoders,
    )
    if isinstance(data_field.kwarg_definition, BodyKwarg) and data_field.kwarg_definition.media_type:
        media_type = data_field.kwarg_definition.media_type

    if resolved_data_dto:
        schema = resolved_data_dto.create_openapi_schema(
            field_definition=data_field,
            route_handler=route_handler,
            schema_creator=schema_creator,
        )
    else:
        schema = schema_creator.for_field_definition(data_field)

    examples: dict[str, Example | Reference] | None = None
    if isinstance(data_field.kwarg_definition, BodyKwarg) and data_field.kwarg_definition.examples:
        examples = dict(get_formatted_examples(data_field, data_field.kwarg_definition.examples))

    return RequestBody(
        required=not data_field.is_optional,
        content={media_type: OpenAPIMediaType(schema=schema, examples=examples)},
    )
