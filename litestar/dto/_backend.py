"""DTO backends do the heavy lifting of decoding and validating raw bytes into domain models, and
back again, to bytes.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, replace
from functools import partial
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Final,
    Protocol,
    Union,
    cast,
)
from weakref import ref

import msgspec
from msgspec import UNSET, Struct, UnsetType, convert, defstruct, field

from litestar.dto._codegen_backend import TransferFunctionCache, TransferFunctionFactory
from litestar.dto._msgspec_rejection import find_rejected_field, rejected_field_message, rejection_hint
from litestar.dto._types import (
    CollectionType,
    CompositeType,
    MappingType,
    NestedFieldInfo,
    SimpleType,
    TransferDTOFieldDefinition,
    TransferType,
    TupleType,
    UnionType,
)
from litestar.dto.data_structures import DTOData, DTOFieldDefinition
from litestar.dto.field import Mark
from litestar.enums import RequestEncodingType
from litestar.exceptions import DTOFactoryException, DTOTransferTypeError, SerializationException
from litestar.params import BodyKwarg, KwargDefinition
from litestar.serialization import decode_json, decode_msgpack, default_deserializer
from litestar.types import Empty
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Set

    from litestar.connection import ASGIConnection
    from litestar.dto import AbstractDTO, DTOConfig, RenameStrategy
    from litestar.types import TypeDecodersSequence
    from litestar.types.serialization import LitestarEncodableType

__all__ = ("DTOBackend",)


class CompositeTypeHandler(Protocol):
    def __call__(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        unique_name: str,
        nested_depth: int,
    ) -> CompositeType: ...


@dataclass(frozen=True, eq=False)
class TransferModelInfo:
    model: type[Struct]
    field_definitions: tuple[TransferDTOFieldDefinition, ...]
    config: DTOConfig
    """Used as part of the cache key"""


class DTOBackend:
    __slots__ = (
        "_encode_data",
        "_has_directional_fields",
        "_passes_none",
        "_transfer_function_cache",
        "_transfer_model_info",
        "_transfer_model_key",
        "_transfer_to_dict",
        "_transfer_to_model_type",
        "annotation",
        "attribute_accessor",
        "dto_data_type",
        "dto_factory",
        "field_definition",
        "handler_id",
        "is_data_field",
        "model_type",
        "parsed_field_definitions",
        "reverse_name_map",
        "transfer_model_type",
        "type_decoders",
        "wrapper_attribute_name",
    )

    def __init__(
        self,
        dto_factory: type[AbstractDTO],
        field_definition: FieldDefinition,
        is_data_field: bool,
        model_type: type[Any],
        wrapper_attribute_name: str | None,
        handler_id: str | None = None,
        *,
        type_decoders: TypeDecodersSequence | None = None,
    ) -> None:
        """Create dto backend instance.

        Args:
            dto_factory: The DTO factory class calling this backend.
            field_definition: Parsed type.
            is_data_field: Whether the field is a subclass of DTOData.
            model_type: Model type.
            wrapper_attribute_name: If the data that DTO should operate upon is wrapped in a generic datastructure,
                this is the name of the attribute that the data is stored in.
            handler_id: The name of the handler that this backend is for, if any.
            type_decoders: Type decoders used when data is parsed without a connection.
        """
        self.dto_factory: Final[type[AbstractDTO]] = dto_factory
        self.field_definition: Final[FieldDefinition] = field_definition
        self.is_data_field: Final[bool] = is_data_field
        self.handler_id: Final[str | None] = handler_id
        self.type_decoders: Final[TypeDecodersSequence] = type_decoders or ()
        self.model_type: Final[type[Any]] = model_type
        self.wrapper_attribute_name: Final[str | None] = wrapper_attribute_name
        self.attribute_accessor = dto_factory.attribute_accessor
        self._has_directional_fields = False
        self._passes_none = False
        # the types of the transfer model have the key as an attribute, which should not keep the DTO or the model in use
        self._transfer_model_key = (
            type(self),
            ref(dto_factory),
            ref(model_type),
            # creates a new transfer model if the config of the DTO was replaced
            id(dto_factory.config),
            dto_factory.__schema_name__,
            is_data_field,
        )
        self._transfer_model_info = self._get_transfer_model_info()
        self.parsed_field_definitions = self._transfer_model_info.field_definitions
        self.transfer_model_type = self._transfer_model_info.model
        own_transfer_model_info = self._transfer_model_info
        if getattr(self.transfer_model_type, "__schema_group__", self._transfer_model_key) != self._transfer_model_key:
            own_transfer_model_info = self._create_transfer_model_info()
        own_field_definitions, own_transfer_model_type = (
            own_transfer_model_info.field_definitions,
            own_transfer_model_info.model,
        )
        self.dto_data_type: type[DTOData] | None = None

        if field_definition.is_subclass_of(DTOData):
            self.dto_data_type = field_definition.annotation
            field_definition = self.field_definition.inner_types[0]
        elif field_definition.is_optional and (
            dto_data := next((inner for inner in field_definition.inner_types if inner.is_subclass_of(DTOData)), None)
        ):
            self.dto_data_type = dto_data.annotation
            field_definition = FieldDefinition.from_annotation(dto_data.inner_types[0].annotation | None)

        self.annotation = build_annotation_for_backend(model_type, field_definition, self.transfer_model_type)
        self._transfer_function_cache: TransferFunctionCache = {}
        unbuilt = _unbuilt_transfer(is_data_field)
        self._encode_data = unbuilt
        self._transfer_to_model_type = unbuilt
        self._transfer_to_dict = unbuilt
        if not is_data_field:
            self._encode_data = self._create_transfer_data_fn(
                destination_type=self.transfer_model_type,
                field_definition=self.field_definition,
            )
        else:
            self._transfer_to_model_type = self._create_transfer_data_fn(
                destination_type=self.model_type,
                field_definition=self.field_definition,
            )
            if self.dto_data_type:
                self._transfer_to_dict = self._create_transfer_data_fn(
                    destination_type=dict,
                    field_definition=self.field_definition,
                )
        if self.is_data_field and self._decodes_with_annotation():
            try:
                msgspec.json.Decoder(
                    self.annotation
                    if own_transfer_model_type is self.transfer_model_type
                    else build_annotation_for_backend(model_type, field_definition, own_transfer_model_type),
                    strict=False,
                )
            except TypeError as exc:
                raise DTOTransferTypeError(
                    self._startup_error_message(exc, own_field_definitions, own_transfer_model_type)
                ) from exc

    def _startup_error_message(
        self,
        exc: TypeError,
        field_definitions: tuple[TransferDTOFieldDefinition, ...],
        transfer_model_type: type[Struct],
    ) -> str:
        prefix = "msgspec cannot decode the transfer model of"
        with suppress(Exception):
            rejected = find_rejected_field(self.model_type, field_definitions, transfer_model_type)
            if rejected is not None:
                owner, field_definition, field_exc = rejected
                return rejected_field_message(
                    prefix,
                    self.model_type,
                    field_definition,
                    field_exc,
                    owner=owner,
                    hint=rejection_hint(field_definition),
                )
        return f"{prefix} {self.model_type.__name__!r}: {exc}"

    def _decodes_with_annotation(self) -> bool:
        from litestar.dto.base_dto import AbstractDTO

        dto_factory = self.dto_factory
        return (
            dto_factory._decodes_with_backend
            or (
                dto_factory.decode_bytes is AbstractDTO.decode_bytes
                and dto_factory.decode_builtins is AbstractDTO.decode_builtins
            )
        ) and all(
            getattr(type(self), name) is getattr(DTOBackend, name)
            for name in ("parse_raw", "parse_builtins", "populate_data_from_raw", "populate_data_from_builtins")
        )

    def _get_transfer_model_info(self) -> TransferModelInfo:
        """Return the transfer model and its fields. The DTO class refers to them for as long as a backend uses them, so
        that all handlers using the DTO have the same transfer model.
        """
        dto, key = self.dto_factory, self._transfer_model_key
        if (info := dto._transfer_model_infos.get(key)) is None:
            info = dto._transfer_model_infos.setdefault(key, self._create_transfer_model_info())
            if dto.__schema_name__ and not self._has_directional_fields:
                # the same name in both directions, so the same transfer model
                dto._transfer_model_infos.setdefault((*key[:-1], not self.is_data_field), info)
        return info

    def _create_transfer_model_info(self) -> TransferModelInfo:
        _, name = self.dto_factory._get_transfer_model_name(self.model_type)
        if self.dto_factory.__schema_name__:
            self._parse_root_model(name)  # sets _has_directional_fields
        if self._has_directional_fields or not self.dto_factory.__schema_name__:
            name = f"{name}{'RequestBody' if self.is_data_field else 'ResponseBody'}"
        field_definitions = self._parse_root_model(name)
        transfer_model_type = self.create_transfer_model_type(name, field_definitions)
        if self.dto_factory.__schema_name__:
            setattr(transfer_model_type, "__schema_component_key__", name)
        return TransferModelInfo(transfer_model_type, field_definitions, self.dto_factory.config)

    def _parse_root_model(self, name: str) -> tuple[TransferDTOFieldDefinition, ...]:
        return self.parse_model(
            model_type=self.model_type,
            exclude=self.dto_factory.config.exclude,
            include=self.dto_factory.config.include,
            rename_fields=self.dto_factory.config.rename_fields,
            name=name,
        )

    def parse_model(
        self,
        model_type: Any,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        nested_depth: int = 0,
        name: str | None = None,
    ) -> tuple[TransferDTOFieldDefinition, ...]:
        """Reduce :attr:`model_type` to a tuple :class:`TransferDTOFieldDefinition` instances.

        ``name`` is the name of the transfer model of ``model_type``, prefix of the names of its nested transfer models.
        It defaults to the name of ``model_type``.

        Returns:
        Fields for data transfer.
        """
        if name is None:
            name = model_type.__name__
        defined_fields = []
        generic_field_definitions = list(FieldDefinition.from_annotation(model_type).generic_types or ())
        for field_definition in self.dto_factory.generate_field_definitions(model_type):
            if field_definition.is_type_var:
                base_arg_field = generic_field_definitions.pop()
                field_definition = replace(
                    field_definition, annotation=base_arg_field.annotation, raw=base_arg_field.raw
                )

            if _should_mark_private(field_definition, self.dto_factory.config.underscore_fields_private):
                field_definition.dto_field.mark = Mark.PRIVATE

            has_directional_fields = self._has_directional_fields
            try:
                transfer_type = self._create_transfer_type(
                    field_definition=field_definition,
                    exclude=exclude,
                    include=include,
                    rename_fields=rename_fields,
                    field_name=field_definition.name,
                    unique_name=f"{name}.{field_definition.name}",
                    nested_depth=nested_depth,
                )
            except RecursionError:
                continue

            is_excluded, is_excluded_in_other_direction = (
                _should_exclude_field(field_definition, exclude, include, is_data_field)
                for is_data_field in (self.is_data_field, not self.is_data_field)
            )
            if is_excluded and is_excluded_in_other_direction:
                self._has_directional_fields = has_directional_fields
            elif is_excluded != is_excluded_in_other_direction:
                self._has_directional_fields = True
            transfer_field_definition = TransferDTOFieldDefinition.from_dto_field_definition(
                field_definition=field_definition,
                serialization_name=rename_fields.get(field_definition.name),
                transfer_type=transfer_type,
                is_partial=self.dto_factory.config.partial,
                is_excluded=is_excluded,
            )
            defined_fields.append(transfer_field_definition)
        return tuple(defined_fields)

    def create_transfer_model_type(
        self,
        model_name: str,
        field_definitions: tuple[TransferDTOFieldDefinition, ...],
    ) -> type[Struct]:
        """Create a model for data transfer.

        Args:
            model_name: name of the transfer model.
            field_definitions: field definitions for the container type.

        Returns:
            A ``BackendT`` class.
        """
        struct = _create_struct_for_field_definitions(
            model_name=model_name,
            module=self.dto_factory._get_transfer_model_name(self.model_type)[0],
            field_definitions=field_definitions,
            rename_strategy=self.dto_factory.config.rename_strategy,
            forbid_unknown_fields=self.dto_factory.config.forbid_unknown_fields,
            is_data_field=self.is_data_field,
        )
        setattr(struct, "__schema_group__", self._transfer_model_key)
        return struct

    def parse_raw(
        self,
        raw: bytes,
        asgi_connection: ASGIConnection | None = None,
        media_type: RequestEncodingType | str | None = None,
    ) -> Struct | Collection[Struct]:
        """Parse raw bytes into transfer model type.

        Args:
            raw: bytes
            asgi_connection: The current ASGI Connection, if any.
            media_type: The media type of ``raw``. Defaults to the content type of ``asgi_connection``, without a
                connection to the media type of the body the backend was created for, or to JSON.

        Returns:
            The raw bytes parsed into transfer model type.
        """
        request_encoding = media_type or RequestEncodingType.JSON
        kwarg_definition = self.field_definition.kwarg_definition

        if media_type is None and asgi_connection is None and isinstance(kwarg_definition, BodyKwarg):
            request_encoding = kwarg_definition.media_type
        elif (
            media_type is None
            and (content_type := getattr(asgi_connection, "content_type", None))
            and (connection_media_type := content_type[0])
        ):
            request_encoding = connection_media_type

        type_decoders = self.type_decoders if asgi_connection is None else asgi_connection.route_handler.type_decoders

        if request_encoding == RequestEncodingType.MESSAGEPACK:
            result = decode_msgpack(value=raw, target_type=self.annotation, type_decoders=type_decoders, strict=False)
        else:
            result = decode_json(value=raw, target_type=self.annotation, type_decoders=type_decoders, strict=False)

        return cast("Struct | Collection[Struct]", result)

    def parse_builtins(self, builtins: Any, asgi_connection: ASGIConnection | None = None) -> Any:
        """Parse builtin types into transfer model type.

        Args:
            builtins: Builtin type.
            asgi_connection: The current ASGI Connection, if any.

        Returns:
            The builtin type parsed into transfer model type.

        Raises:
            SerializationException: If ``builtins`` is invalid for the transfer model type.
        """
        try:
            return convert(
                obj=builtins,
                type=self.annotation,
                dec_hook=partial(default_deserializer, type_decoders=self.type_decoders)
                if asgi_connection is None
                else asgi_connection.route_handler.default_deserializer,
                strict=False,
                str_keys=True,
            )
        except msgspec.ValidationError as exc:
            raise SerializationException(str(exc)) from exc

    def populate_data_from_builtins(self, builtins: Any, asgi_connection: ASGIConnection | None = None) -> Any:
        """Populate model instance from builtin types.

        Args:
            builtins: Builtin type.
            asgi_connection: The current ASGI Connection, if any.

        Returns:
            Instance or collection of ``model_type`` instances.
        """
        return self._populate(self.parse_builtins(builtins, asgi_connection), self.transfer_data_from_builtins)

    def transfer_data_from_builtins(self, builtins: Any) -> Any:
        """Populate model instance from builtin types.

        Args:
            builtins: Builtin type.

        Returns:
            Instance or collection of ``model_type`` instances.
        """
        return self._transfer_to_model_type(builtins)

    def populate_data_from_raw(
        self,
        raw: bytes,
        asgi_connection: ASGIConnection | None = None,
        media_type: RequestEncodingType | str | None = None,
    ) -> Any:
        """Parse raw bytes into instance of `model_type`.

        Args:
            raw: bytes
            asgi_connection: The current ASGI Connection, if any.
            media_type: The media type of ``raw``. Defaults to the content type of ``asgi_connection``, without a
                connection to the media type of the body the backend was created for, or to JSON.

        Returns:
            Instance or collection of ``model_type`` instances.
        """
        return self._populate(self.parse_raw(raw, asgi_connection, media_type), self._transfer_to_model_type)

    def _populate(self, parsed: Any, transfer: Callable[[Any], Any]) -> Any:
        if parsed is None and self._passes_none:
            return None
        if self.dto_data_type:
            return self.dto_data_type(backend=self, data_as_builtins=self._transfer_to_dict(parsed))
        return transfer(parsed)

    def encode_data(self, data: Any) -> LitestarEncodableType:
        """Encode data into a ``LitestarEncodableType``.

        Args:
            data: Data to encode.

        Returns:
            Encoded data.
        """
        if data is None and self._passes_none:
            return None
        if self.wrapper_attribute_name:
            wrapped = getattr(data, self.wrapper_attribute_name)
            if wrapped is None and self.field_definition.is_optional:
                return cast("LitestarEncodableType", data)
            setattr(data, self.wrapper_attribute_name, self._encode_data(wrapped))
            return cast("LitestarEncodableType", data)

        return cast("LitestarEncodableType", self._encode_data(data))

    def _create_transfer_data_fn(
        self,
        destination_type: type[Any],
        field_definition: FieldDefinition,
    ) -> Any:
        """Create instance or iterable of instances of ``destination_type``.

        Args:
            destination_type: the model type received by the DTO on type narrowing.
            field_definition: the parsed type that represents the handler annotation for which the DTO is being applied.

        Returns:
            Data parsed into ``destination_type``.
        """
        return TransferFunctionFactory.create_transfer_data(
            destination_type=destination_type,
            field_definitions=self.parsed_field_definitions,
            is_data_field=self.is_data_field,
            field_definition=field_definition,
            attribute_accessor=self.attribute_accessor,
            cache=self._transfer_function_cache,
            source_type=self.model_type,
        )

    def _get_handler_for_field_definition(self, field_definition: FieldDefinition) -> CompositeTypeHandler | None:
        if field_definition.is_union:
            return self._create_union_type

        if field_definition.is_tuple:
            if len(field_definition.inner_types) == 2 and field_definition.inner_types[1].annotation is Ellipsis:
                return self._create_collection_type
            return self._create_tuple_type

        if field_definition.is_mapping:
            return self._create_mapping_type

        if field_definition.is_non_string_collection:
            return self._create_collection_type
        return None

    def _create_transfer_type(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        field_name: str,
        unique_name: str,
        nested_depth: int,
    ) -> CompositeType | SimpleType:
        exclude = _filter_nested_field(exclude, field_name)
        include = _filter_nested_field(include, field_name)
        rename_fields = _filter_nested_field_mapping(rename_fields, field_name)

        if composite_type_handler := self._get_handler_for_field_definition(field_definition):
            return composite_type_handler(
                field_definition=field_definition,
                exclude=exclude,
                include=include,
                rename_fields=rename_fields,
                unique_name=unique_name,
                nested_depth=nested_depth,
            )

        transfer_model: NestedFieldInfo | None = None

        if self.dto_factory.detect_nested_field(field_definition):
            if nested_depth == self.dto_factory.config.max_nested_depth:
                raise RecursionError

            nested_field_definitions = self.parse_model(
                model_type=field_definition.annotation,
                exclude=exclude,
                include=include,
                rename_fields=rename_fields,
                name=unique_name,
                nested_depth=nested_depth + 1,
            )

            transfer_model = NestedFieldInfo(
                model=self.create_transfer_model_type(unique_name, nested_field_definitions),
                field_definitions=nested_field_definitions,
            )

        return SimpleType(field_definition, nested_field_info=transfer_model)

    def _create_collection_type(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        unique_name: str,
        nested_depth: int,
    ) -> CollectionType:
        inner_types = field_definition.inner_types
        inner_type = self._create_transfer_type(
            field_definition=inner_types[0] if inner_types else FieldDefinition.from_annotation(Any),
            exclude=exclude,
            include=include,
            field_name="0",
            unique_name=unique_name,
            nested_depth=nested_depth,
            rename_fields=rename_fields,
        )
        return CollectionType(
            field_definition=field_definition, inner_type=inner_type, has_nested=inner_type.has_nested
        )

    def _create_mapping_type(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        unique_name: str,
        nested_depth: int,
    ) -> MappingType:
        inner_types = field_definition.inner_types
        key_type = self._create_transfer_type(
            field_definition=inner_types[0] if inner_types else FieldDefinition.from_annotation(Any),
            exclude=exclude,
            include=include,
            field_name="0",
            unique_name=unique_name,
            nested_depth=nested_depth,
            rename_fields=rename_fields,
        )
        value_type = self._create_transfer_type(
            field_definition=inner_types[1] if inner_types else FieldDefinition.from_annotation(Any),
            exclude=exclude,
            include=include,
            field_name="1",
            unique_name=unique_name,
            nested_depth=nested_depth,
            rename_fields=rename_fields,
        )
        return MappingType(
            field_definition=field_definition,
            key_type=key_type,
            value_type=value_type,
            has_nested=key_type.has_nested or value_type.has_nested,
        )

    def _create_tuple_type(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        unique_name: str,
        nested_depth: int,
    ) -> TupleType:
        inner_types = tuple(
            self._create_transfer_type(
                field_definition=inner_type,
                exclude=exclude,
                include=include,
                field_name=str(i),
                unique_name=unique_name,
                nested_depth=nested_depth,
                rename_fields=rename_fields,
            )
            for i, inner_type in enumerate(field_definition.inner_types)
        )
        return TupleType(
            field_definition=field_definition,
            inner_types=inner_types,
            has_nested=any(t.has_nested for t in inner_types),
        )

    def _create_union_type(
        self,
        field_definition: FieldDefinition,
        exclude: Set[str],
        include: Set[str],
        rename_fields: dict[str, str],
        unique_name: str,
        nested_depth: int,
    ) -> UnionType:
        members = [i for i, inner_type in enumerate(field_definition.inner_types) if not inner_type.is_none_type]
        if len(members) == 1:
            prefix = f"{members[0]}."
            exclude = {*exclude, *(prefix + path for path in exclude)}
            include = {*include, *(prefix + path for path in include)}
            rename_fields = {**{prefix + path: name for path, name in rename_fields.items()}, **rename_fields}
        inner_types = tuple(
            self._create_transfer_type(
                field_definition=inner_type,
                exclude=exclude,
                include=include,
                field_name=str(i),
                unique_name=unique_name,
                nested_depth=nested_depth,
                rename_fields=rename_fields,
            )
            for i, inner_type in enumerate(field_definition.inner_types)
        )
        return UnionType(
            field_definition=field_definition,
            inner_types=inner_types,
            has_nested=any(t.has_nested for t in inner_types),
        )


def _filter_nested_field(field_name_set: Set[str], field_name: str) -> Set[str]:
    """Filter a nested field name."""
    return {split[1] for s in field_name_set if (split := s.split(".", 1))[0] == field_name and len(split) > 1}


def _filter_nested_field_mapping(field_name_mapping: Mapping[str, str], field_name: str) -> dict[str, str]:
    """Filter a nested field name."""
    return {
        split[1]: v
        for s, v in field_name_mapping.items()
        if (split := s.split(".", 1))[0] == field_name and len(split) > 1
    }


def _create_msgspec_field(field_definition: TransferDTOFieldDefinition) -> Any:
    kwargs: dict[str, Any] = {}
    if field_definition.is_partial:
        kwargs["default"] = UNSET

    elif field_definition.default is not Empty:
        kwargs["default"] = field_definition.default

    elif field_definition.default_factory is not None:
        kwargs["default_factory"] = field_definition.default_factory

    if field_definition.serialization_name is not None:
        kwargs["name"] = field_definition.serialization_name

    return field(**kwargs)


def _derived_constraint_kwargs(field_definition: FieldDefinition) -> dict[str, Any]:
    if (kwarg_definition := field_definition.kwarg_definition) is None or not isinstance(
        kwarg_definition, KwargDefinition
    ):
        return {}

    kwargs = {
        "description": kwarg_definition.description,
        "examples": [e.value for e in kwarg_definition.examples] if kwarg_definition.examples else None,
        "ge": kwarg_definition.ge,
        "gt": kwarg_definition.gt,
        "le": kwarg_definition.le,
        "lt": kwarg_definition.lt,
        "max_length": kwarg_definition.max_length,
        "min_length": kwarg_definition.min_length,
        "multiple_of": kwarg_definition.multiple_of,
        "pattern": kwarg_definition.pattern,
        "title": kwarg_definition.title,
    }
    return {name: value for name, value in kwargs.items() if value is not None}


def _create_struct_for_field_definitions(
    *,
    model_name: str,
    module: str,
    field_definitions: tuple[TransferDTOFieldDefinition, ...],
    rename_strategy: RenameStrategy | dict[str, str] | None,
    forbid_unknown_fields: bool,
    is_data_field: bool,
) -> type[Struct]:
    struct_fields: list[tuple[str, type] | tuple[str, type, type]] = []

    for field_definition in field_definitions:
        if field_definition.is_excluded:
            continue

        field_type = _create_transfer_model_type_annotation(
            field_definition.transfer_type, field_definition.passthrough_constraints, is_data_field
        )
        if field_definition.is_partial:
            field_type = Union[field_type, UnsetType]

        if not field_definition.passthrough_constraints and field_definition.kwarg_definition:
            field_type = Annotated[field_type, field_definition.kwarg_definition]

        struct_fields.append(
            (  # pyright: ignore[reportArgumentType]
                field_definition.name,
                field_type,
                _create_msgspec_field(field_definition),
            )
        )
    return defstruct(
        model_name,
        struct_fields,
        module=module,
        frozen=True,
        kw_only=True,
        rename=rename_strategy,
        forbid_unknown_fields=forbid_unknown_fields,
    )


def _unbuilt_transfer(is_data_field: bool) -> Callable[[Any], Any]:
    def transfer(data: Any) -> Any:
        raise DTOFactoryException(
            f"This DTO backend was created for {'request' if is_data_field else 'return'} data "
            f"(is_data_field={is_data_field}) and does not build the transfer function this call needs"
        )

    return transfer


def build_annotation_for_backend(
    model_type: type[Any], field_definition: FieldDefinition, transfer_model: type[Struct]
) -> Any:
    """A helper to re-build a generic outer type with new inner type.

    Args:
        model_type: The original model type.
        field_definition: The parsed type that represents the handler annotation for which the DTO is being applied.
        transfer_model: The transfer model generated to represent the model type.

    Returns:
        Annotation with new inner type if applicable.
    """
    if not field_definition.inner_types:
        if field_definition.is_subclass_of(model_type):
            return transfer_model
        return field_definition.annotation

    inner_types = tuple(
        build_annotation_for_backend(model_type, inner_type, transfer_model)
        for inner_type in field_definition.inner_types
    )

    return field_definition.safe_generic_origin[inner_types]


def _should_mark_private(field_definition: DTOFieldDefinition, underscore_fields_private: bool) -> bool:
    """Returns ``True`` where a field should be marked as private.

    Fields should be marked as private when:
    - the ``underscore_fields_private`` flag is set.
    - the field is not already marked.
    - the field name is prefixed with an underscore

    Args:
        field_definition: defined DTO field
        underscore_fields_private: whether fields prefixed with an underscore should be marked as private.
    """
    return bool(
        underscore_fields_private and field_definition.dto_field.mark is None and field_definition.name.startswith("_")
    )


def _should_exclude_field(
    field_definition: DTOFieldDefinition, exclude: Set[str], include: Set[str], is_data_field: bool
) -> bool:
    """Returns ``True`` where a field should be excluded from data transfer.

    Args:
        field_definition: defined DTO field
        exclude: names of fields to exclude
        include: names of fields to exclude
        is_data_field: whether the field is a data field

    Returns:
        ``True`` if the field should not be included in any data transfer.
    """
    field_name = field_definition.name
    if field_name in exclude:
        return True
    if include and field_name not in include and not (any(f.startswith(f"{field_name}.") for f in include)):
        return True
    if field_definition.dto_field.mark is Mark.PRIVATE:
        return True
    if is_data_field and field_definition.dto_field.mark is Mark.READ_ONLY:
        return True
    return not is_data_field and field_definition.dto_field.mark is Mark.WRITE_ONLY


_SCHEMA_META_ATTRIBUTES: Final = ("title", "description", "examples", "extra_json_schema", "extra")


def _msgspec_accepts(annotation: Any, own: tuple[msgspec.Meta, ...], constraint_kwargs: dict[str, Any]) -> bool:
    try:
        msgspec.json.Decoder(Annotated[(annotation, *own, msgspec.Meta(**constraint_kwargs))])
    except (TypeError, ValueError):
        return False
    return True


def _constraints_for_field_definition(field_definition: FieldDefinition, annotation: Any) -> tuple[msgspec.Meta, ...]:
    own = tuple(m for m in field_definition.metadata if isinstance(m, msgspec.Meta))
    derived = {
        name: value
        for name, value in _derived_constraint_kwargs(field_definition).items()
        if all(getattr(m, name) is None for m in own)
    }
    if derived and not _msgspec_accepts(annotation, own, derived):
        derived = {
            name: value
            for name, value in derived.items()
            if name in _SCHEMA_META_ATTRIBUTES or _msgspec_accepts(annotation, own, {name: value})
        }
        if not _msgspec_accepts(annotation, own, derived):
            derived = {name: value for name, value in derived.items() if name in _SCHEMA_META_ATTRIBUTES}
    return (*own, msgspec.Meta(**derived)) if derived else own


def _schema_only_constraints(constraints: tuple[msgspec.Meta, ...]) -> tuple[msgspec.Meta, ...]:
    return tuple(
        msgspec.Meta(**schema_attributes)
        for meta in constraints
        if (
            schema_attributes := {
                name: value for name in _SCHEMA_META_ATTRIBUTES if (value := getattr(meta, name)) is not None
            }
        )
    )


def _create_transfer_model_type_annotation(
    transfer_type: TransferType, passthrough_constraints: bool = True, is_data_field: bool = True
) -> Any:
    """Create a type annotation for a transfer model.

    Uses the parsed type that originates from the data model and the transfer model generated to represent a nested
    type to reconstruct the type annotation for the transfer model.
    """
    annotation = _create_bare_transfer_model_type_annotation(transfer_type, passthrough_constraints, is_data_field)
    if not passthrough_constraints or not (
        constraints := _constraints_for_field_definition(transfer_type.field_definition, annotation)
    ):
        return annotation
    constrained: Any = Annotated[(annotation, *constraints)]
    if is_data_field:
        return constrained
    try:
        msgspec.json.Decoder(constrained)
    except TypeError:
        schema_only = _schema_only_constraints(constraints)
        return Annotated[(annotation, *schema_only)] if schema_only else annotation
    return constrained


def _create_bare_transfer_model_type_annotation(
    transfer_type: TransferType, passthrough_constraints: bool, is_data_field: bool
) -> Any:
    if isinstance(transfer_type, SimpleType):
        if transfer_type.nested_field_info:
            return transfer_type.nested_field_info.model
        return transfer_type.field_definition.annotation

    if isinstance(transfer_type, CollectionType):
        return _create_transfer_model_collection_type(transfer_type, passthrough_constraints, is_data_field)

    if isinstance(transfer_type, MappingType):
        return _create_transfer_model_mapping_type(transfer_type, passthrough_constraints, is_data_field)

    if isinstance(transfer_type, TupleType):
        return _create_transfer_model_tuple_type(transfer_type, passthrough_constraints, is_data_field)

    if isinstance(transfer_type, UnionType):
        return _create_transfer_model_union_type(transfer_type, passthrough_constraints, is_data_field)

    raise RuntimeError(f"Unexpected transfer type: {type(transfer_type)}")


def _create_transfer_model_collection_type(
    transfer_type: CollectionType, passthrough_constraints: bool, is_data_field: bool
) -> Any:
    generic_collection_type = transfer_type.field_definition.safe_generic_origin
    inner_type = _create_transfer_model_type_annotation(
        transfer_type.inner_type, passthrough_constraints, is_data_field
    )
    if transfer_type.field_definition.origin is tuple:
        return generic_collection_type[inner_type, ...]
    return generic_collection_type[inner_type]


def _create_transfer_model_tuple_type(
    transfer_type: TupleType, passthrough_constraints: bool, is_data_field: bool
) -> Any:
    inner_types = tuple(
        _create_transfer_model_type_annotation(t, passthrough_constraints, is_data_field)
        for t in transfer_type.inner_types
    )
    return transfer_type.field_definition.safe_generic_origin[inner_types]


def _create_transfer_model_union_type(
    transfer_type: UnionType, passthrough_constraints: bool, is_data_field: bool
) -> Any:
    inner_types = tuple(
        _create_transfer_model_type_annotation(t, passthrough_constraints, is_data_field)
        for t in transfer_type.inner_types
    )
    return transfer_type.field_definition.safe_generic_origin[inner_types]


def _create_transfer_model_mapping_type(
    transfer_type: MappingType, passthrough_constraints: bool, is_data_field: bool
) -> Any:
    key_type = _create_transfer_model_type_annotation(transfer_type.key_type, passthrough_constraints, is_data_field)
    value_type = _create_transfer_model_type_annotation(
        transfer_type.value_type, passthrough_constraints, is_data_field
    )
    return transfer_type.field_definition.safe_generic_origin[key_type, value_type]
