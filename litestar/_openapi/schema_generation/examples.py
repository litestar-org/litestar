from __future__ import annotations

import typing
from dataclasses import replace
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from functools import partial
from typing import TYPE_CHECKING, Any, get_args
from uuid import UUID

import msgspec
from polyfactory.exceptions import ParameterException
from polyfactory.factories import DataclassFactory
from polyfactory.field_meta import FieldMeta, Null
from polyfactory.utils.helpers import unwrap_annotation
from polyfactory.utils.predicates import is_union

from litestar.openapi.spec import Example
from litestar.serialization import default_deserializer, get_serializer
from litestar.types import Empty

if TYPE_CHECKING:
    from collections.abc import Sequence

    from litestar.plugins import SerializationMode, TypePlugin
    from litestar.types import TypeDecodersSequence, TypeEncodersMap
    from litestar.typing import FieldDefinition


class ExampleFactory(DataclassFactory[Example]):
    __model__ = Example
    __random_seed__ = 10
    __check_model__ = False


def _normalize_example_value(value: Any) -> Any:
    """Normalize the example value to make it look a bit prettier."""
    # if UnsetType is part of the union, then it might get chosen as the value
    # but that will not be properly serialized by msgspec unless it is for a field
    # in a msgspec Struct
    if is_union(value):
        args = list(get_args(value))
        try:
            args.remove(msgspec.UnsetType)
            value = typing.Union[tuple(args)]
        except ValueError:
            # UnsetType not part of the Union
            pass

    value = unwrap_annotation(annotation=value)
    if isinstance(value, (Decimal, float)):
        value = round(float(value), 2)
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, (list, set)):
        value = [_normalize_example_value(v) for v in value]
    if isinstance(value, dict):
        for k, v in value.items():
            value[k] = _normalize_example_value(v)
    return value


def _create_field_meta(field: FieldDefinition) -> FieldMeta:
    return FieldMeta.from_type(
        annotation=field.annotation,
        default=field.default if field.default is not Empty else Null,
        name=field.name,
    )


def create_examples_for_field(field: FieldDefinition) -> list[Example]:
    """Create an OpenAPI Example instance.

    Args:
        field: A signature field.

    Returns:
        A list including a single example.
    """
    try:
        field_meta = _create_field_meta(replace(field, annotation=_normalize_example_value(field.annotation)))
        value = ExampleFactory.get_field_value(field_meta)
        return [Example(description=f"Example {field.name} value", value=value)]
    except (ParameterException, ValueError):
        return []


def encode_examples(
    examples: list[Example],
    field: FieldDefinition,
    mode: SerializationMode,
    type_plugins: Sequence[TypePlugin[Any]],
    type_encoders: TypeEncodersMap | None,
    type_decoders: TypeDecodersSequence | None,
) -> list[Example]:
    """Return generated examples as the values that a request or a response of a route handler has.

    Args:
        examples: Examples created by :func:`create_examples_for_field`.
        field: The field that the examples are for.
        mode: ``"decode"`` for a request, ``"encode"`` for a response.
        type_plugins: The type plugins of the application. A value that one of them encodes for the route handler is
            encoded with its ``encode_schema_value_for_mode()``.
        type_encoders: The type encoders of the route handler, which encode the values msgspec cannot.
        type_decoders: The type decoders of the route handler.

    Returns:
        The encoded examples, without those that cannot be encoded, and for a request without those that the decoders
        do not decode to the type of ``field``.
    """
    encode_methods = {plugin.encode: plugin for plugin in type_plugins}
    serializer = get_serializer(
        {
            type_: partial(
                encode_methods[encoder.func].encode_schema_value_for_mode, mode=mode, config=encoder.keywords["config"]
            )
            if isinstance(encoder, partial) and encoder.func in encode_methods
            else encoder
            for type_, encoder in (type_encoders or {}).items()
        }
    )
    builtin_types = (datetime, date, time, Decimal, UUID, bytes)
    encoded_examples: list[Example] = []
    for example in examples:
        try:
            value = msgspec.to_builtins(example.value, builtin_types=builtin_types, enc_hook=serializer)
            if mode == "decode":
                msgspec.convert(
                    value,
                    field.annotation,
                    builtin_types=builtin_types,
                    dec_hook=partial(default_deserializer, type_decoders=type_decoders),
                )
        except (TypeError, ValueError, msgspec.MsgspecError):
            continue
        encoded_examples.append(replace(example, value=value))
    return encoded_examples
