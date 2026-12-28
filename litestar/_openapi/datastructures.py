from __future__ import annotations

import re
import warnings
from collections import defaultdict
from enum import Enum
from itertools import chain
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias, _GenericAlias, cast  # type: ignore[attr-defined]

from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.openapi.spec import Discriminator, Reference, Schema
from litestar.params import KwargDefinition
from litestar.plugins import TypePlugin
from litestar.typing import FieldDefinition
from litestar.utils.helpers import get_name

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from litestar._openapi.schema_generation.schema import SchemaCreator
    from litestar.openapi import OpenAPIConfig
    from litestar.openapi.spec import Parameter
    from litestar.plugins import OpenAPISchemaPlugin, PluginConfig, SerializationMode


_MODE_SUFFIXES: dict[SerializationMode, str] = {"decode": "-Input", "encode": "-Output"}
_MSGSPEC = "msgspec"
_Owner: TypeAlias = "tuple[FieldDefinition, TypePlugin[Any] | str | None, Any]"
"""What a key of the registry is for: a type on its own, the schema that only msgspec documents for a type, with
:data:`_MSGSPEC`, or a definition of a type plugin, with the plugin and the name of the definition
"""
_DEFINITION_PREFIX = "#/$defs/"
_NO_TYPE = FieldDefinition.from_annotation(None)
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

    def __init__(self, key: tuple[str, ...], schema: Schema, references: list[Reference]) -> None:
        """Create a new RegisteredSchema object.

        Args:
            key: The key used to register the schema.
            schema: The schema object.
            references: A list of references to the schema.
        """
        self.key = key
        self.schema = schema
        self.references = references


class _MsgspecSchemaRequest(NamedTuple):
    """A schema that msgspec has to generate"""

    registered_schema: RegisteredSchema
    field: FieldDefinition
    creator: SchemaCreator
    """Documents the types in the schema that msgspec cannot"""
    fallback: Callable[[], Schema] | None
    """Returns the schema of the type if msgspec cannot document it"""

    @property
    def batch(self) -> tuple[SerializationMode, int]:
        """What the requests have in common whose schemas are generated together"""
        return self.creator.schema_mode, self.creator.plugin_configs_number


class SchemaRegistry:
    """A registry for object schemas.

    This class is used to store schemas that we reference from other parts of the spec.

    Its main purpose is to allow us to generate the components/schemas section of the spec once we have
    collected all the schemas that should be included.

    This allows us to determine a path to the schema in the components/schemas section of the spec that
    is unique and as short as possible.

    A type has a schema for each mode and for each set of plugin configurations that it
    is used with. Those that are the same are one component.
    """

    def __init__(self) -> None:
        self._schema_key_map: dict[tuple[tuple[str, ...], SerializationMode, int], RegisteredSchema] = {}
        # schemas by key, mode, and the number of the plugin configurations that they are generated with
        self._type_plugin_configs: list[Mapping[TypePlugin[Any], PluginConfig]] = [{}]
        # configurations of the type plugins that route handlers have, by their number
        self._plugin_configs_numbers: dict[frozenset[tuple[TypePlugin[Any], int]], int] = {frozenset(): 0}
        # their numbers, by the identities of the configuration objects
        self._schema_reference_map: dict[int, RegisteredSchema] = {}
        self._component_type_map: dict[tuple[str, ...], _Owner] = {}
        self._msgspec_requests: dict[int, _MsgspecSchemaRequest] = {}
        # the schemas that msgspec has yet to generate, by the id of the registered schema
        self._msgspec_schemas: dict[Any, tuple[dict[str, Any], Mapping[str, Any]] | None] = {}
        # what msgspec generated for a class: its JSON schema, and the classes of the same call by the value of a
        # ``$ref`` to their schema. ``None`` if it cannot document the class.
        self._discriminators: list[Discriminator] = []
        self._dropped_keys: dict[tuple[Any, str | None], set[str]] = {}
        self._type_plugin_uses: defaultdict[
            TypePlugin[Any], list[tuple[FieldDefinition, SerializationMode, int, Reference]]
        ] = defaultdict(list)
        # the uses of the types that a type plugin generates the schemas of, each with the reference that stands for it
        self.qualifiers: dict[Any, str] = {}
        self.schema_names: dict[str, Any] = {}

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
            name: The name of the schema, if only msgspec documents it. The key has that name, and stays the same if
                the name differs in another call of msgspec.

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
            *path, _ = _get_normalized_schema_key(field)
            key_name, is_override = name, False
        return self._number((*path, key_name), owner, is_override)

    def _number(self, key: tuple[str, ...], owner: _Owner, is_override: bool = False) -> tuple[str, ...]:
        *path, key_name = key
        number = 1
        while (existing := self._component_type_map.get(key, owner)) != owner:
            if is_override and existing[0] != owner[0]:
                raise ImproperlyConfiguredException(
                    f"Schema component keys must be unique: {key_name!r} is the 'schema_component_key' or "
                    f"'__schema_name__' of both {existing[0].raw!r} and {owner[0].raw!r}"
                )
            number += 1
            key = (*path, f"{key_name}_{number}")
        return key

    def get_plugin_configs_number(self, type_plugin_configs: Mapping[TypePlugin[Any], PluginConfig]) -> int:
        """Return the number of ``type_plugin_configs``, which is the same one for the same configuration objects"""
        identity = frozenset((plugin, id(config)) for plugin, config in type_plugin_configs.items())
        if identity not in self._plugin_configs_numbers:
            self._plugin_configs_numbers[identity] = len(self._type_plugin_configs)
            self._type_plugin_configs.append(type_plugin_configs)
        return self._plugin_configs_numbers[identity]

    def get_schema_for_field_definition(
        self, field: FieldDefinition, mode: SerializationMode = "decode", plugin_configs_number: int = 0
    ) -> Schema:
        """Get a registered schema by its key.

        Args:
            field: The field definition to get the schema for
            mode: Whether the schema is for requests or for responses
            plugin_configs_number: The number of the plugin configurations that the schema is generated with

        Returns:
            A RegisteredSchema object.
        """
        owner = (field, None, None)
        key = self._get_key(owner)
        self._component_type_map[key] = owner
        variant = (key, mode, plugin_configs_number)
        return self._schema_key_map.setdefault(variant, RegisteredSchema(key, Schema(), [])).schema

    def get_reference_for_field_definition(
        self, field: FieldDefinition, mode: SerializationMode = "decode", plugin_configs_number: int = 0
    ) -> Reference | None:
        """Get a reference to a registered schema by its key.

        Args:
            field: The field definition to get the reference for
            mode: Whether the schema is for requests or for responses
            plugin_configs_number: The number of the plugin configurations that the schema is generated with

        Returns:
            A Reference object.
        """
        key = self._get_key((field, None, None))
        registered_schema = self._schema_key_map.get((key, mode, plugin_configs_number))
        return None if registered_schema is None else self._create_reference(registered_schema)

    def get_reference_for_schema(
        self, field: FieldDefinition, schema: Schema, mode: SerializationMode, plugin_configs_number: int = 0
    ) -> Reference | None:
        """Get a reference to ``schema``, if it is the registered schema of ``field``.

        Args:
            field: The field definition that ``schema`` was created for
            schema: The schema to get the reference for
            mode: Whether the schema is for requests or for responses
            plugin_configs_number: The number of the plugin configurations that the schema is generated with

        Returns:
            A Reference object.
        """
        key = self._get_key((field, None, None))
        registered_schema = self._schema_key_map.get((key, mode, plugin_configs_number))
        if registered_schema is None or registered_schema.schema is not schema:
            return None
        return self._create_reference(registered_schema)

    def get_msgspec_reference(
        self,
        field: FieldDefinition,
        creator: SchemaCreator,
        fallback: Callable[[], Schema] | None = None,
        name: str | None = None,
    ) -> Reference:
        """Get a reference to the schema that msgspec generates for ``field``, in the mode of ``creator``.
        :meth:`generate_msgspec_schemas` generates it.

        Args:
            field: The field definition to get the reference for
            creator: Documents the types in the schema that msgspec cannot
            fallback: Returns the schema of ``field``, if msgspec cannot document the type
            name: The name that msgspec gives the schema, if only msgspec documents the type

        Returns:
            A Reference object.
        """
        # a type has one key on its own, whether msgspec or its schema plugin generates the schema
        owner = (field, _MSGSPEC if name else None, None)
        key = self._get_key(owner, name)
        variant = (key, creator.schema_mode, creator.plugin_configs_number)
        if (registered_schema := self._schema_key_map.get(variant)) is None:
            self._component_type_map[key] = owner
            registered_schema = self._schema_key_map[variant] = RegisteredSchema(key, Schema(), [])
            self._msgspec_requests[id(registered_schema)] = _MsgspecSchemaRequest(
                registered_schema, field, creator, fallback
            )
        return self._create_reference(registered_schema)

    def get_type_plugin_schema(
        self, field: FieldDefinition, plugin: TypePlugin[Any], mode: SerializationMode, plugin_configs_number: int = 0
    ) -> Schema | Reference | None:
        """Get the schema that ``plugin`` generates for ``field``, or a reference that stands for it until
        :meth:`generate_components_schemas` generates it.

        Args:
            field: The field definition to get the schema for
            plugin: The type plugin that supports the type
            mode: Whether the schema is for requests or for responses
            plugin_configs_number: The number of the plugin configurations that the schema is generated with

        Returns:
            The schema or a reference, or ``None`` if the plugin generates no schemas.

        Raises:
            ImproperlyConfiguredException: If the schema that the plugin returns for the type alone has a reference.
        """
        type_ = field.annotation
        config = self._type_plugin_configs[plugin_configs_number].get(plugin)
        json_schema = plugin.get_json_schema(type_, mode, config)
        if json_schema is not None:

            def lookup(ref: str) -> Reference:
                raise ImproperlyConfiguredException(
                    f"{get_name(plugin)} returned a JSON schema with the reference {ref!r} for {type_!r}. Only the "
                    "schemas of 'get_json_schemas()' can refer to definitions"
                )

            return self._convert_json_schema(json_schema, lookup, plugin, get_name(type_))
        if type(plugin).get_json_schemas is TypePlugin.get_json_schemas:
            return None
        if (kwarg_definition := field.kwarg_definition) is not None and kwarg_definition.schema_component_key:
            # this use names its component: it takes the key now, before a definition gets that name
            owner = (field, None, None)
            self._component_type_map[self._get_key(owner)] = owner
        reference = Reference("")
        self._type_plugin_uses[plugin].append((field, mode, plugin_configs_number, reference))
        return reference

    def _create_reference(self, registered_schema: RegisteredSchema) -> Reference:
        reference = Reference("")
        self._add_reference(registered_schema, reference)
        return reference

    def _add_reference(self, registered_schema: RegisteredSchema, reference: Reference) -> None:
        reference.ref = f"#/components/schemas/{'_'.join(registered_schema.key)}"
        registered_schema.references.append(reference)
        self._schema_reference_map[id(reference)] = registered_schema

    def _generate_type_plugin_schemas(self) -> None:
        """Generate the schemas that :meth:`get_type_plugin_schema` has references to, with one call for all types of
        a type plugin, mode and configuration. A definition is a schema with its name as the key. The schema of a type
        that is no reference to a definition has the key of the type.
        """
        uses_by_plugin, self._type_plugin_uses = self._type_plugin_uses, defaultdict(list)
        for plugin, uses in uses_by_plugin.items():
            uses_by_config: defaultdict[
                tuple[SerializationMode, int], list[tuple[FieldDefinition, SerializationMode, int, Reference]]
            ] = defaultdict(list)
            for use in uses:
                uses_by_config[use[1], id(self._type_plugin_configs[use[2]].get(plugin))].append(use)
            for call, ((call_mode, _), call_uses) in enumerate(uses_by_config.items()):
                config = self._type_plugin_configs[call_uses[0][2]].get(plugin)
                types = list(dict.fromkeys(field.annotation for field, _, _, _ in call_uses))
                json_schemas, definitions = plugin.get_json_schemas(types, call_mode, config)
                json_schema_by_type = dict(zip(types, json_schemas, strict=True))
                for field, mode, plugin_configs_number, reference in call_uses:
                    json_schema = json_schema_by_type[field.annotation]
                    definition_ref = json_schema["$ref"] if json_schema.keys() == {"$ref"} else None
                    if definition_ref and not getattr(field.kwarg_definition, "schema_component_key", None):
                        registered_schema = self._get_definition(plugin, definitions, definition_ref, call_mode, call)
                    else:
                        owner = (field, None, None)
                        key = self._get_key(owner)
                        variant = (key, mode, plugin_configs_number)
                        if variant in self._schema_key_map:
                            registered_schema = self._schema_key_map[variant]
                        else:
                            self._component_type_map[key] = owner
                            registered_schema = self._schema_key_map[variant] = RegisteredSchema(key, Schema(), [])
                            if definition_ref:
                                # this use names the component, not the plugin
                                json_schema = definitions[definition_ref.removeprefix(_DEFINITION_PREFIX)]
                            registered_schema.schema = self._convert_type_plugin_schema(
                                json_schema, plugin, definitions, get_name(field.annotation), call_mode, call
                            )
                    self._add_reference(registered_schema, reference)

    def _get_definition(
        self,
        plugin: TypePlugin[Any],
        definitions: Mapping[str, dict[str, Any]],
        ref: str,
        mode: SerializationMode,
        call: int,
    ) -> RegisteredSchema:
        """Return the schema of the one of ``definitions`` that ``ref`` refers to. ``plugin`` returned them in its call
        with the number ``call``.
        """
        name = ref.removeprefix(_DEFINITION_PREFIX)
        owner = (_NO_TYPE, plugin, name)
        key = self._number((re.sub(INVALID_KEY_CHARACTER_PATTERN, "_", name),), owner)
        if (key, mode, call) not in self._schema_key_map:
            self._component_type_map[key] = owner
            self._schema_key_map[key, mode, call] = registered_schema = RegisteredSchema(key, Schema(), [])
            registered_schema.schema = self._convert_type_plugin_schema(
                definitions[name], plugin, definitions, name, mode, call
            )
        return self._schema_key_map[key, mode, call]

    def _convert_type_plugin_schema(
        self,
        json_schema: dict[str, Any],
        plugin: TypePlugin[Any],
        definitions: Mapping[str, dict[str, Any]],
        name: str,
        mode: SerializationMode,
        call: int,
    ) -> Schema:
        schema = self._convert_json_schema(
            json_schema,
            lambda ref: self._create_reference(self._get_definition(plugin, definitions, ref, mode, call)),
            plugin,
            name,
        )
        return schema if isinstance(schema, Schema) else Schema(all_of=[schema])

    def _convert_json_schema(
        self, json_schema: dict[str, Any], lookup: Callable[[Any], Schema | Reference], source: Any, name: str | None
    ) -> Schema | Reference:
        from litestar._openapi.schema_generation.json_schema import json_schema_to_spec

        dropped: set[str] = set()
        schema = json_schema_to_spec(json_schema, lookup, dropped, self._discriminators)
        # once for a type that has a schema for requests and one for responses
        for key in sorted(dropped - self._dropped_keys.setdefault((source, name), set())):
            self._dropped_keys[source, name].add(key)
            warnings.warn(
                f"The JSON schema key {key!r} of {name!r} cannot be represented in the OpenAPI document and is dropped",
                category=LitestarWarning,
                stacklevel=1,
            )
        return schema

    def generate_msgspec_schemas(self) -> None:
        """Generate the schemas that :meth:`get_msgspec_reference` has references to, with one call of msgspec for all
        types that have no schema of it yet. As the types in a schema get a reference as well, this repeats until all
        have a schema.
        A schema refers to the schemas for the plugin configurations of its request.
        """
        from litestar._openapi.schema_generation.msgspec_schemas import generate_schemas

        while self._msgspec_requests:
            requests = self._msgspec_requests.values()
            first = min(requests, key=lambda request: request.batch)
            batch = [request for request in requests if request.batch == first.batch]
            creator = first.creator.replace(generate_examples=False, signature_namespace={})
            types = {
                request.field.annotation: None
                for request in batch
                if request.field.annotation not in self._msgspec_schemas
            }
            if types:
                generated = generate_schemas(list(types), creator)
                self._msgspec_schemas.update({type_: generated.get(type_) for type_ in {*types, *generated}})
            for request in batch:
                if self._msgspec_requests.pop(id(request.registered_schema), None) is None:
                    # generated for a schema plugin that read a schema of the batch with :meth:`from_reference`
                    continue
                if generated_schema := self._msgspec_schemas[request.field.annotation]:
                    request.registered_schema.schema = self._convert_msgspec_schema(
                        request.field.annotation, *generated_schema, creator
                    )
                elif request.fallback:
                    request.registered_schema.schema = request.fallback()

    def _convert_msgspec_schema(
        self, type_: Any, json_schema: dict[str, Any], classes: Mapping[str, Any], creator: SchemaCreator
    ) -> Schema:
        def lookup(ref: Any) -> Schema | Reference:
            # the name of a class that msgspec documents, or a class that it handed to its schema hook
            field = FieldDefinition.from_annotation(classes[ref] if isinstance(ref, str) else ref)
            is_documented_alone = (
                not isinstance(ref, str)
                or field.is_subclass_of(Enum)
                or creator.get_plugin_for(field) is not None
                # msgspec's schema of the class is not used
                or self._msgspec_schemas.get(field.annotation) is None
            )
            if is_documented_alone:
                return creator.for_field_definition(field)
            return self.get_msgspec_reference(field, creator, name=ref)

        schema = cast(
            "Schema", self._convert_json_schema(json_schema, lookup, _MSGSPEC, getattr(type_, "__name__", None))
        )
        if isinstance(type_, type) and schema.title == type_.__name__:
            schema.title = vars(type_).get("__schema_name__", schema.title)
        return schema

    def from_reference(self, reference: Reference) -> RegisteredSchema:
        """Get a registered schema by its reference.

        Args:
            reference: The reference to the schema to get.

        Returns:
            A RegisteredSchema object.

        Raises:
            ImproperlyConfiguredException: If the reference is to a type of a type plugin and
                :meth:`generate_components_schemas` has not generated its schema.
        """
        if id(reference) not in self._schema_reference_map:
            for plugin, uses in self._type_plugin_uses.items():
                for field, _, _, plugin_reference in uses:
                    if plugin_reference is reference:
                        raise ImproperlyConfiguredException(
                            f"The schema of {field.annotation!r} cannot be read yet: {get_name(plugin)} generates "
                            "the schemas of its types when all route handlers are documented"
                        )
        registered_schema = self._schema_reference_map[id(reference)]
        if id(registered_schema) in self._msgspec_requests:
            self.generate_msgspec_schemas()
        return registered_schema

    def __iter__(self) -> Iterator[RegisteredSchema]:
        """Iterate over the registered schemas."""
        return iter(self._schema_key_map.values())

    def generate_components_schemas(self) -> dict[str, Schema]:
        """Generate the components/schemas section of the spec.

        A key is one component if all its schemas are equal. If not, each group of equal ones is a component: with the
        suffix of its mode if it is for one mode and the key has schemas for both, and numbered if that name is taken.

        Returns:
            A dictionary of schemas.
        """
        self.generate_msgspec_schemas()
        # after the schemas of msgspec, which can have types of type plugins
        self._generate_type_plugin_schemas()
        groups = _group_equal_schemas(self._schema_key_map.values(), self._schema_reference_map)
        modes: dict[int, SerializationMode] = {
            id(schema): mode for (_, mode, _), schema in self._schema_key_map.items()
        }
        keys_by_name: defaultdict[str, list[tuple[str, ...]]] = defaultdict(list)
        for key in groups:
            keys_by_name[key[-1]].append(key)

        components_schemas: dict[str, Schema] = {}
        for keys in keys_by_name.values():
            prefix_length = len(_longest_common_prefix(keys)) if len(keys) > 1 else len(keys[0]) - 1
            for key in keys:
                modes_of_key = {modes[id(schema)] for schema in chain.from_iterable(groups[key])}
                for group in groups[key]:
                    base_name = "_".join(key[prefix_length:])
                    if len({modes[id(schema)] for schema in group}) < len(modes_of_key):
                        base_name += _MODE_SUFFIXES[modes[id(group[0])]]
                    component_name, number = base_name, 1
                    while component_name in components_schemas:
                        # a class can have the name of another one with the suffix of a mode
                        number += 1
                        component_name = f"{base_name}_{number}"
                    components_schemas[component_name] = group[0].schema
                    for reference in chain.from_iterable(schema.references for schema in group):
                        reference.ref = f"#/components/schemas/{component_name}"
        for discriminator in self._discriminators:
            if discriminator.mapping:
                discriminator.mapping = {value: target.ref for value, target in discriminator.mapping.items()}  # type: ignore[attr-defined]

        # Sort them by name to ensure they're always generated in the same order.
        return dict(sorted(components_schemas.items()))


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


def _group_equal_schemas(
    registered_schemas: Iterable[RegisteredSchema], targets: Mapping[int, RegisteredSchema]
) -> dict[tuple[str, ...], list[list[RegisteredSchema]]]:
    """Return ``registered_schemas`` by key, in groups of equal ones: those with the same contents
    that refer to schemas of the same groups. ``targets`` has the schema that a reference is to, by its id.
    """
    groups: defaultdict[tuple[str, ...], list[list[RegisteredSchema]]] = defaultdict(list)
    for registered_schema in registered_schemas:
        for group in groups[registered_schema.key]:
            if group[0].schema == registered_schema.schema:
                group.append(registered_schema)
                break
        else:
            groups[registered_schema.key].append([registered_schema])

    # a reference to a key has the same path, so schemas with the same contents can refer to schemas of
    # different groups. A group is identified by its first schema.
    group_ids = {id(schema): id(group[0]) for key_groups in groups.values() for group in key_groups for schema in group}
    referred = {
        id(schema): {id(targets[id(reference)]) for reference in _references(schema.schema) if id(reference) in targets}
        for key_groups in groups.values()
        for group in key_groups
        if len(group) > 1
        for schema in group
    }
    is_split = bool(referred)
    while is_split:
        is_split = False
        # performance: in reverse, as a schema is registered before the ones it refers to. Those are split first then,
        # which takes fewer passes
        for key in reversed(groups):
            split: dict[tuple[int, frozenset[int]], list[RegisteredSchema]] = {}
            for group in groups[key]:
                for schema in group:
                    referred_groups = frozenset(group_ids[target] for target in referred.get(id(schema), ()))
                    split.setdefault((id(group[0]), referred_groups), []).append(schema)
            if len(split) != len(groups[key]):
                is_split = True
                groups[key] = list(split.values())
                group_ids.update((id(schema), id(group[0])) for group in groups[key] for schema in group)
    return groups


class OpenAPIContext:
    def __init__(
        self,
        openapi_config: OpenAPIConfig,
        plugins: Sequence[OpenAPISchemaPlugin],
        type_plugins: Sequence[TypePlugin[Any]] = (),
    ) -> None:
        self.openapi_config = openapi_config
        self.plugins = plugins
        self.type_plugins = type_plugins
        self.operation_ids: set[str] = set()
        self.schema_registry = SchemaRegistry()
        self.parameters_described_by_component: list[tuple[Parameter, Reference]] = []
        """Parameters without a description of their own, with the reference to the component of their type"""

    def generate_components_schemas(self) -> dict[str, Schema]:
        """Generate the components/schemas section of the spec, and describe the parameters that take their
        description from a component.
        """
        components_schemas = self.schema_registry.generate_components_schemas()
        for parameter, reference in self.parameters_described_by_component:
            parameter.description = components_schemas[reference.value].description
        return components_schemas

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
