from __future__ import annotations

import re
import warnings
from collections import defaultdict
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias, _GenericAlias  # type: ignore[attr-defined]

from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.openapi.spec import Discriminator, Reference, Schema
from litestar.params import KwargDefinition
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from litestar._openapi.schema_generation.library import Definition, Library, SchemaMode
    from litestar._openapi.schema_generation.schema import SchemaCreator
    from litestar.openapi import OpenAPIConfig
    from litestar.plugins import InitPluginProtocol, OpenAPISchemaPlugin
    from litestar.types import TypeEncodersMap


_MODE_SUFFIXES: dict[SchemaMode, str] = {"validation": "-Input", "serialization": "-Output"}
_Owner: TypeAlias = "tuple[FieldDefinition, Library | None, Any]"
"""What a key of the registry is for: a type on its own, or the schema that only a library documents for a type, with
the library and the ``identity`` of the schema's :class:`Definition <.library.Definition>`
"""
INVALID_KEY_CHARACTER_PATTERN = re.compile(r"[^a-zA-Z0-9._-]+")


def _longest_common_prefix(tuples_: list[tuple[str, ...]]) -> tuple[str, ...]:
    """Find the longest common prefix of a list of tuples.

    Args:
        tuples_: A list of tuples to find the longest common prefix of.

    Returns:
        The longest common prefix of the tuples.
    """
    prefix_ = tuples_[0]
    for t in tuples_:
        # Compare the current prefix with each tuple and shorten it
        prefix_ = prefix_[: min(len(prefix_), len(t))]
        for i in range(len(prefix_)):
            if prefix_[i] != t[i]:
                prefix_ = prefix_[:i]
                break
    return prefix_


def get_component_key_override(field: FieldDefinition) -> str | None:
    """Get the explicit component key of a field.

    Args:
        field: The field definition.

    Returns:
        The ``schema_component_key`` of the field's ``KwargDefinition``, else the ``__schema_component_key__`` of its
        type, else the ``__schema_name__`` that its type defines itself, or ``None``.
    """
    if (
        (kwarg_definition := field.kwarg_definition)
        and isinstance(kwarg_definition, KwargDefinition)
        and (schema_key := kwarg_definition.schema_component_key)
    ):
        return schema_key
    key: str | None = getattr(field.annotation, "__schema_component_key__", None)
    if key is None:
        key = getattr(field.annotation, "__dict__", {}).get("__schema_name__")
    return key if isinstance(key, str) else None


def _get_normalized_schema_key(field_definition: FieldDefinition) -> tuple[str, ...]:
    """Create a key for a type annotation.

    The key should be a tuple such as ``("path", "to", "type", "TypeName")``.

    Args:
        field_definition: Field definition

    Returns:
        A tuple of strings.
    """
    if override := get_component_key_override(field_definition):
        return (override,)

    annotation = field_definition.annotation
    module = getattr(annotation, "__module__", "")
    name = str(annotation)[len(module) + 1 :] if isinstance(annotation, _GenericAlias) else annotation.__qualname__
    name = name.replace(".<locals>.", ".")
    return *module.split("."), re.sub(INVALID_KEY_CHARACTER_PATTERN, "_", name)


class RegisteredSchema:
    """Object to store a schema and any references to it."""

    def __init__(
        self, key: tuple[str, ...], schema: Schema, references: list[Reference], library: Library | None = None
    ) -> None:
        """Create a new RegisteredSchema object.

        Args:
            key: The key used to register the schema.
            schema: The schema object.
            references: A list of references to the schema.
            library: The library that generates the schema, if Litestar does not.
        """
        self.key = key
        self.schema = schema
        self.references = references
        self.library = library


class _LibraryRequest(NamedTuple):
    """A schema that a library has to generate."""

    registered_schema: RegisteredSchema
    field: FieldDefinition
    library: Library
    creator: SchemaCreator
    """Documents the types in the schema that the library cannot"""
    definition: Definition | None
    """The definition, if the library generated it with the type it is in"""
    fallback: Callable[[], Any] | None
    """Documents the type if the library cannot"""


class SchemaRegistry:
    """A registry for object schemas.

    This class is used to store schemas that we reference from other parts of the spec.

    Its main purpose is to allow us to generate the components/schemas section of the spec once we have
    collected all the schemas that should be included.

    This allows us to determine a path to the schema in the components/schemas section of the spec that
    is unique and as short as possible.

    A type has a schema for requests and one for responses. If they are the same, they are one component.
    """

    def __init__(self) -> None:
        self._schema_key_map: dict[tuple[tuple[str, ...], SchemaMode], RegisteredSchema] = {}
        self._schema_reference_map: dict[int, RegisteredSchema] = {}
        self._component_type_map: dict[tuple[str, ...], _Owner] = {}
        self._library_requests: list[_LibraryRequest] = []
        self._definitions: dict[tuple[Library, SchemaMode, Any], Definition | None] = {}
        """What a library generated for a type. ``None`` if it cannot document the type."""
        self._discriminators: list[Discriminator] = []
        self._dropped_keys: dict[tuple[Library, str | None], set[str]] = {}
        self.qualifiers: dict[Any, str] = {}
        """Dotted paths by ``__schema_group__``: what to name the types after that have it as an attribute"""
        self.schema_names: dict[str, Any] = {}
        """The DTOs by their ``__schema_name__``"""

    def get_qualifier(self, field: FieldDefinition) -> str | None:
        """Return the qualifier of the type of ``field``, or of its first type argument that has one"""
        return self.qualifiers.get(getattr(field.annotation, "__schema_group__", None)) or next(
            filter(None, map(self.get_qualifier, field.inner_types)), None
        )

    def _get_key(self, owner: _Owner, name: str | None = None) -> tuple[str, ...]:
        """Return the key of ``owner``: the normalized schema key of its type, after its qualifier if it has one, and
        numbered if another owner has the same key.

        Args:
            owner: What the key is for
            name: The name of the schema, if only a library documents it. The key has that name, and stays the same if
                the name differs in another call of the library.

        Raises:
            ImproperlyConfiguredException: If the key was set by the user and another type has the same one.
        """
        field = owner[0]
        if name is None:
            *path, key_name = _get_normalized_schema_key(field)
            is_override = get_component_key_override(field) is not None
            if not is_override and (qualifier := self.get_qualifier(field)):
                *path, prefix = qualifier.replace(".<locals>", "").split(".")
                key_name = re.sub(INVALID_KEY_CHARACTER_PATTERN, "_", f"{prefix}_{key_name}")
        else:
            for key, existing in self._component_type_map.items():
                if existing == owner:
                    return key
            # a schema that is not for a class, such as that of a type alias, only has the name
            *path, _ = (name,) if field.annotation is None else _get_normalized_schema_key(field)
            key_name, is_override = name, False
        key, number = (*path, key_name), 1
        while (existing := self._component_type_map.get(key, owner)) != owner:
            if is_override and existing[0] != field:
                raise ImproperlyConfiguredException(
                    f"Schema component keys must be unique: {key_name!r} is the 'schema_component_key' or "
                    f"'__schema_name__' of both {existing[0].raw!r} and {field.raw!r}"
                )
            number += 1
            key = (*path, f"{key_name}_{number}")
        return key

    def get_schema_for_field_definition(self, field: FieldDefinition, mode: SchemaMode = "validation") -> Schema:
        """Get a registered schema by its key.

        Args:
            field: The field definition to get the schema for
            mode: Whether the schema is for requests or for responses

        Returns:
            A RegisteredSchema object.
        """
        owner = (field, None, None)
        key = self._get_key(owner)
        self._component_type_map[key] = owner
        return self._schema_key_map.setdefault((key, mode), RegisteredSchema(key, Schema(), [])).schema

    def get_reference_for_field_definition(
        self, field: FieldDefinition, mode: SchemaMode = "validation"
    ) -> Reference | None:
        """Get a reference to a registered schema by its key.

        Args:
            field: The field definition to get the reference for
            mode: Whether the schema is for requests or for responses

        Returns:
            A Reference object.
        """
        registered_schema = self._schema_key_map.get((self._get_key((field, None, None)), mode))
        return None if registered_schema is None else self._create_reference(registered_schema)

    def get_reference_for_schema(self, field: FieldDefinition, schema: Schema, mode: SchemaMode) -> Reference | None:
        """Get a reference to ``schema``, if it is the registered schema of ``field``.

        Args:
            field: The field definition that ``schema`` was created for
            schema: The schema to get the reference for
            mode: Whether the schema is for requests or for responses

        Returns:
            A Reference object.
        """
        registered_schema = self._schema_key_map.get((self._get_key((field, None, None)), mode))
        if registered_schema is None or registered_schema.schema is not schema:
            return None
        return self._create_reference(registered_schema)

    def get_library_reference(
        self,
        field: FieldDefinition,
        library: Library,
        creator: SchemaCreator,
        definition: Definition | None = None,
        fallback: Callable[[], Any] | None = None,
    ) -> Reference:
        """Get a reference to the schema that ``library`` generates for ``field``, in the mode of ``creator``. The
        library generates it with :meth:`generate_library_schemas`.

        Args:
            field: The field definition to get the reference for
            library: The library that generates the schema
            creator: Documents the types in the schema that the library cannot
            definition: The definition, if the library generated it with the type it is in
            fallback: Fills the schema :meth:`get_schema_for_field_definition` returns for ``field``, if the library cannot
                document the type

        Returns:
            A Reference object.
        """
        # a type has one key on its own, whether a library or its schema plugin generates the schema
        owner = (field, library, definition.identity) if definition else (field, None, None)
        key = self._get_key(owner, definition.name if definition else None)
        if (registered_schema := self._schema_key_map.get((key, creator.schema_mode))) is None:
            self._component_type_map[key] = owner
            registered_schema = RegisteredSchema(key, Schema(), [], library)
            self._schema_key_map[key, creator.schema_mode] = registered_schema
            request = _LibraryRequest(registered_schema, field, library, creator, definition, fallback)
            self._library_requests.append(request)
        return self._create_reference(registered_schema)

    def _create_reference(self, registered_schema: RegisteredSchema) -> Reference:
        reference = Reference(f"#/components/schemas/{'_'.join(registered_schema.key)}")
        registered_schema.references.append(reference)
        self._schema_reference_map[id(reference)] = registered_schema
        return reference

    def generate_library_schemas(self) -> None:
        """Generate the schemas that :meth:`get_library_reference` has references to, with one call for all types of a
        library and mode. As the types in a schema get a reference as well, this repeats until all have a schema.

        Raises:
            ImproperlyConfiguredException: If a library exceeds the recursion limit.
        """
        while self._library_requests:
            first = min(self._library_requests, key=lambda request: (request.library.name, request.creator.schema_mode))
            library, mode = first.library, first.creator.schema_mode
            batch: list[_LibraryRequest] = []
            others: list[_LibraryRequest] = []
            for request in self._library_requests:
                is_in_batch = request.library is library and request.creator.schema_mode == mode
                (batch if is_in_batch else others).append(request)
            self._library_requests = others
            creator = batch[0].creator.replace(
                generate_examples=False, prefer_alias=mode == "validation", signature_namespace={}
            )
            types = {
                request.field.annotation: None
                for request in batch
                if request.definition is None and (library, mode, request.field.annotation) not in self._definitions
            }
            if types:
                try:
                    generated = library.generate(list(types), creator)
                except RecursionError as exc:
                    raise ImproperlyConfiguredException(
                        f"{library.name} exceeded the maximum recursion depth while generating schemas"
                    ) from exc
                self._definitions.update(
                    {(library, mode, type_): generated.get(type_) for type_ in {*types, *generated}}
                )
            for request in batch:
                registered_schema = request.registered_schema
                if definition := request.definition or self._definitions[library, mode, request.field.annotation]:
                    registered_schema.schema = self._convert(definition, library, creator)
                elif request.fallback is not None:
                    registered_schema.library = None
                    request.fallback()
                else:
                    raise ImproperlyConfiguredException(f"{library.name} cannot document {request.field.raw!r}")

    def _convert(self, definition: Definition, library: Library, creator: SchemaCreator) -> Schema:
        from litestar._openapi.schema_generation.library import TYPE_KEY
        from litestar._openapi.schema_generation.library.converter import json_schema_to_spec

        def lookup(ref: Any) -> Schema | Reference:
            if isinstance(ref, str):
                target = definition.definitions[ref]
                if target.schema.keys() == {TYPE_KEY}:
                    # an alias of a type that Litestar documents
                    return lookup(target.schema[TYPE_KEY])
                if target.name is not None:
                    field = FieldDefinition.from_annotation(target.type)
                    return self.get_library_reference(field, library, creator, target)
                ref = target.type
            return creator.for_field_definition(FieldDefinition.from_annotation(ref))

        dropped: set[str] = set()
        schema = json_schema_to_spec(definition.schema, lookup, dropped, self._discriminators)
        if isinstance(schema, Reference):
            schema = Schema(all_of=[schema])
        type_ = definition.type
        if isinstance(type_, type) and schema.title == type_.__name__:
            schema.title = vars(type_).get("__schema_name__", schema.title)
        name = getattr(type_, "__name__", definition.name)
        # once for a type that has a schema for requests and one for responses
        for key in sorted(dropped - self._dropped_keys.setdefault((library, name), set())):
            self._dropped_keys[library, name].add(key)
            warnings.warn(
                f"The JSON schema key {key!r} of {name!r} cannot be represented in the OpenAPI document and is dropped",
                category=LitestarWarning,
                stacklevel=1,
            )
        return schema

    def is_library_reference(self, reference: Reference) -> bool:
        """Return whether ``reference`` is to a schema that a library generates"""
        registered_schema = self._schema_reference_map.get(id(reference))
        return registered_schema is not None and registered_schema.library is not None

    def from_reference(self, reference: Reference) -> RegisteredSchema:
        """Get a registered schema by its reference.

        Args:
            reference: The reference to the schema to get.

        Returns:
            A RegisteredSchema object.
        """
        if self.is_library_reference(reference):
            self.generate_library_schemas()
        return self._schema_reference_map[id(reference)]

    def __iter__(self) -> Iterator[RegisteredSchema]:
        """Iterate over the registered schemas."""
        return iter(self._schema_key_map.values())

    @staticmethod
    def set_reference_paths(name: str, registered_schema: RegisteredSchema) -> None:
        """Set the reference paths for a registered schema."""
        for reference in registered_schema.references:
            reference.ref = f"#/components/schemas/{name}"

    @staticmethod
    def remove_common_prefix(tuples: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
        """Remove the common prefix from a list of tuples.

        Args:
            tuples: A list of tuples to remove the common prefix from.

        Returns:
            A list of tuples with the common prefix removed.
        """

        prefix = _longest_common_prefix(tuples)
        prefix_length = len(prefix)
        return [t[prefix_length:] for t in tuples]

    def _get_split_keys(self) -> set[tuple[str, ...]]:
        """Return the keys of the types with one component for requests and another one for responses: those with two
        different schemas, and those that refer to one of them.
        """
        pairs = {
            key: (self._schema_key_map[key, "validation"], self._schema_key_map[key, "serialization"])
            for key, mode in self._schema_key_map
            if mode == "validation" and (key, "serialization") in self._schema_key_map
        }
        referred_keys = {
            key: {
                self._schema_reference_map[id(reference)].key
                for reference in _references([request.schema, response.schema])
                if id(reference) in self._schema_reference_map
            }
            for key, (request, response) in pairs.items()
        }
        split: set[tuple[str, ...]] = set()
        added = {key for key, (request, response) in pairs.items() if request.schema != response.schema}
        while added:
            split |= added
            added = {key for key in pairs if key not in split and referred_keys[key] & split}
        return split

    def generate_components_schemas(self) -> dict[str, Schema]:
        """Generate the components/schemas section of the spec.

        Returns:
            A dictionary of schemas.
        """
        self.generate_library_schemas()
        split = self._get_split_keys()
        name_groups: defaultdict[str, dict[tuple[str, ...], None]] = defaultdict(dict)
        for key, _ in self._schema_key_map:
            name_groups[key[-1]][key] = None

        components_schemas: dict[str, Schema] = {}
        for name, keys in name_groups.items():
            names = [name] if len(keys) == 1 else ["_".join(k) for k in self.remove_common_prefix(list(keys))]
            for key_name, key in zip(names, keys, strict=True):
                # the schemas for requests and for responses, which are one component unless the type is split
                component_names: list[str] = []
                for mode, suffix in _MODE_SUFFIXES.items():
                    if (registered_schema := self._schema_key_map.get((key, mode))) is None:
                        continue
                    if key in split or not component_names:
                        component_name, number = f"{key_name}{suffix}" if key in split else key_name, 1
                        while component_name in components_schemas:
                            # a class can have the name of another one with the suffix of a mode
                            number += 1
                            component_name = f"{key_name}{suffix if key in split else ''}_{number}"
                        components_schemas[component_name] = registered_schema.schema
                        component_names.append(component_name)
                    self.set_reference_paths(component_names[-1], registered_schema)
        for discriminator in self._discriminators:
            if discriminator.mapping:
                discriminator.mapping = {value: target.ref for value, target in discriminator.mapping.items()}  # type: ignore[attr-defined]

        # Sort them by name to ensure they're always generated in the same order.
        return {name: components_schemas[name] for name in sorted(components_schemas.keys())}


def _references(node: Any) -> Iterator[Reference]:
    if isinstance(node, Reference):
        yield node
    elif isinstance(node, (Schema, Discriminator)):
        for value in vars(node).values():
            if value is not None:
                yield from _references(value)
    elif isinstance(node, (list, dict)):
        for value in node.values() if isinstance(node, dict) else node:
            yield from _references(value)


class OpenAPIContext:
    def __init__(
        self,
        openapi_config: OpenAPIConfig,
        plugins: Sequence[OpenAPISchemaPlugin],
        type_encoders: TypeEncodersMap | None = None,
        init_plugins: Sequence[InitPluginProtocol] = (),
    ) -> None:
        self.openapi_config = openapi_config
        self.plugins = plugins
        self.type_encoders = type_encoders
        self.init_plugins = init_plugins
        self.operation_ids: set[str] = set()
        self.schema_registry = SchemaRegistry()

    def add_operation_id(self, operation_id: str) -> None:
        """Add an operation ID to the context.

        Args:
            operation_id: Operation ID to add.
        """
        if operation_id in self.operation_ids:
            raise ImproperlyConfiguredException(
                "operation_ids must be unique, "
                f"please ensure the value of 'operation_id' is either not set or unique for {operation_id!r}"
            )
        self.operation_ids.add(operation_id)
