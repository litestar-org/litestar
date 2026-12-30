# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

import dataclasses
from collections import abc
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, is_dataclass
from enum import Enum
from inspect import Parameter, Signature
from typing import Annotated as te_Annotated
from typing import Any, AnyStr, ForwardRef, Literal, TypeVar, cast

from litestar.utils.errors import raise_for_kwarg_as_default

try:
    from typing import Annotated  # pyright: ignore

    _ANNOTATED_TYPE_FORMS = (Annotated, te_Annotated)
except ImportError:
    _ANNOTATED_TYPE_FORMS = (te_Annotated,)  # type: ignore[assignment]


from litestar.types import Empty

try:
    import annotated_types
except ImportError:
    annotated_types = Empty  # type: ignore[assignment]

from typing import NewType, NotRequired, Required, get_args, get_origin, get_type_hints

from msgspec import Meta, UnsetType
from typing_extensions import (
    is_typeddict,
)

from litestar.exceptions import ImproperlyConfiguredException
from litestar.params import KwargDefinition, ParameterKwarg, ParameterMarker, SkipValidationMarker
from litestar.types.builtin_types import NoneType, UnionTypes
from litestar.utils.predicates import (
    is_any,
    is_class_and_subclass,
    is_generic,
    is_non_string_iterable,
    is_non_string_sequence,
    is_union,
)
from litestar.utils.typing import (
    TypeAliasTypes,
    get_instantiable_origin,
    get_safe_generic_origin,
    get_type_hints_with_generics_resolved,
    make_non_optional_union,
    resolve_aliases,
    safe_generic_origin_map,
    unwrap_annotation,
)

__all__ = ("FieldDefinition",)

T = TypeVar("T", bound=KwargDefinition)


def _kwarg_definition_args(meta: Any, annotation: Any) -> dict[str, Any]:  # noqa: C901
    """Return the arguments for a ``KwargDefinition`` that ``meta`` declares on ``annotation``: a ``msgspec.Meta`` or
    a constraint of ``annotated_types``.
    """
    kwargs: dict[str, Any] = {}
    if isinstance(meta, Meta):
        from litestar.openapi.spec import Example

        is_sequence_container = is_non_string_sequence(annotation)
        kwargs = {
            "gt": meta.gt,
            "ge": meta.ge,
            "lt": meta.lt,
            "le": meta.le,
            "multiple_of": meta.multiple_of,
            "pattern": meta.pattern,
            "min_items" if is_sequence_container else "min_length": meta.min_length,
            "max_items" if is_sequence_container else "max_length": meta.max_length,
            "title": meta.title,
            "description": meta.description,
            "examples": [Example(value=value) for value in meta.examples] if meta.examples else None,
        }
        return {name: value for name, value in kwargs.items() if value is not None}

    if annotated_types is Empty:  # type: ignore[comparison-overlap]  # pragma: no branch
        return {}  # type: ignore[unreachable]  # pragma: no cover

    if isinstance(meta, annotated_types.GroupedMetadata):
        for sub_meta in meta:
            kwargs.update(_kwarg_definition_args(sub_meta, annotation))
        return kwargs
    if isinstance(meta, annotated_types.Gt):
        kwargs["gt"] = meta.gt
    elif isinstance(meta, annotated_types.Ge):
        kwargs["ge"] = meta.ge
    elif isinstance(meta, annotated_types.Lt):
        kwargs["lt"] = meta.lt
    elif isinstance(meta, annotated_types.Le):
        kwargs["le"] = meta.le
    elif isinstance(meta, annotated_types.MultipleOf):
        kwargs["multiple_of"] = meta.multiple_of
    elif isinstance(meta, annotated_types.MinLen):
        kwargs["min_items" if is_non_string_sequence(annotation) else "min_length"] = meta.min_length
    elif isinstance(meta, annotated_types.MaxLen):
        kwargs["max_items" if is_non_string_sequence(annotation) else "max_length"] = meta.max_length
    elif isinstance(meta, annotated_types.Predicate):
        if meta.func == str.islower:
            kwargs["lower_case"] = True
        elif meta.func == str.isupper:
            kwargs["upper_case"] = True
        elif meta.func == str.isascii:
            kwargs["pattern"] = "[[:ascii:]]"
        elif meta.func == str.isdigit:  # pragma: no cover  # coverage quirk: It expects a jump here for branch coverage
            kwargs["pattern"] = "[[:digit:]]"
    return kwargs


@dataclass(frozen=True)
class FieldDefinition:
    """Represents a function parameter or type annotation."""

    __slots__ = (
        "annotation",
        "args",
        "default",
        "extra",
        "inner_types",
        "instantiable_origin",
        "kwarg_definition",
        "metadata",
        "name",
        "origin",
        "raw",
        "safe_generic_origin",
        "type_wrappers",
    )

    raw: Any
    """The annotation exactly as received."""
    annotation: Any
    """The annotation with any "wrapper" types removed, e.g. Annotated, each type alias in it replaced with its value,
    and a ``NewType`` replaced with its supertype. A ``NewType`` in a type argument is replaced in ``inner_types``."""
    type_wrappers: tuple[type, ...]
    """A set of all "wrapper" types, e.g. Annotated."""
    origin: Any
    """The result of calling ``get_origin(annotation)`` after unwrapping Annotated, e.g. list."""
    args: tuple[Any, ...]
    """The result of calling ``get_args(annotation)`` after unwrapping Annotated, e.g. (int,)."""
    metadata: tuple[Any, ...]
    """Any metadata associated with the annotation via ``Annotated``."""
    instantiable_origin: Any
    """An equivalent type to ``origin`` that can be safely instantiated. E.g., ``Sequence`` -> ``list``."""
    safe_generic_origin: Any
    """An equivalent type to ``origin`` that can be safely used as a generic type across all supported Python versions.

    This is to serve safely rebuilding a generic outer type with different args at runtime.
    """
    inner_types: tuple[FieldDefinition, ...]
    """The type's generic args parsed as ``FieldDefinition``, if applicable."""
    default: Any
    """Default value of the field."""
    extra: dict[str, Any]
    """A mapping of extra values."""
    kwarg_definition: KwargDefinition | None
    """Kwarg Parameter."""
    name: str
    """Field name."""

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, FieldDefinition):
            return False

        if self.origin:
            return self.origin == other.origin and self.inner_types == other.inner_types

        return self.annotation == other.annotation  # type: ignore[no-any-return]

    def __hash__(self) -> int:
        return hash((self.origin, self.inner_types) if self.origin else self.annotation)

    def get_from_metadata(self, type_: type[T]) -> T | None:
        """Return the next instance of ``type_`` in the field's metadata"""
        return next((m for m in self.metadata if isinstance(m, type_)), None)

    def has_metadata(self, type_: Any) -> bool:
        """Whether the field has any ``type_`` in its metadata"""
        return self.get_from_metadata(type_) is not None

    @property
    def declared_type(self) -> Any:
        """The declared annotation with any "wrapper" types removed, and each type alias in it replaced with its
        value. A ``NewType`` is kept.
        """
        return unwrap_annotation(resolve_aliases(self.raw))[0]

    def to_msgspec_annotation(self, *, apply_constraints: bool = True) -> Any:
        """Return the annotation for msgspec to validate a value of this type with.

        Args:
            apply_constraints: Add the constraints on each part of the type as :class:`msgspec.Meta`, and with them the
                title, description and examples on each type argument and member of a union. A constraint on a union
                is on each of its members, except ``None``.
        """
        return self._to_msgspec_annotation({}, apply_constraints, document=False)

    def _to_msgspec_annotation(self, union_constraints: dict[str, Any], constrain: bool, document: bool) -> Any:
        if self.has_metadata(SkipValidationMarker):
            return Any

        constraints = {**self._msgspec_constraints(), **union_constraints} if constrain else {}
        annotation = self.annotation
        if self.origin in safe_generic_origin_map:
            inner = tuple(
                # msgspec takes a constraint on the members of a union, not on the union
                inner_type._to_msgspec_annotation(
                    constraints if self.is_union and not inner_type.is_none_type else {}, constrain, document=constrain
                )
                for inner_type in self.inner_types
            )
            if len(inner) != len(self.args) or any(new is not old for new, old in zip(inner, self.args, strict=True)):
                annotation = self.safe_generic_origin[inner]
        meta_args = self._msgspec_documentation() if document else {}
        if not self.is_union:
            meta_args.update(constraints)
        return Annotated[annotation, Meta(**meta_args)] if meta_args else annotation

    def _msgspec_constraints(self) -> dict[str, Any]:
        """Return the constraints on this type as arguments of ``msgspec.Meta``, without those on its type arguments"""
        constraints: dict[str, Any] = {}
        kwarg_definition = self.kwarg_definition
        if kwarg_definition is not None and not (
            isinstance(kwarg_definition, ParameterKwarg) and kwarg_definition.documentation_only
        ):
            min_length = (
                kwarg_definition.min_length if kwarg_definition.min_items is None else kwarg_definition.min_items
            )
            max_length = (
                kwarg_definition.max_length if kwarg_definition.max_items is None else kwarg_definition.max_items
            )
            constraints = {
                "gt": kwarg_definition.gt,
                "ge": kwarg_definition.ge,
                "lt": kwarg_definition.lt,
                "le": kwarg_definition.le,
                "multiple_of": kwarg_definition.multiple_of,
                "pattern": kwarg_definition.pattern,
                "min_length": min_length,
                "max_length": max_length,
            }
        for meta in self.metadata:
            # 'KwargDefinition' has no field for it
            if isinstance(meta, Meta) and meta.tz is not None:
                constraints["tz"] = meta.tz
        return {name: value for name, value in constraints.items() if value is not None}

    def _msgspec_documentation(self) -> dict[str, Any]:
        """Return the title, description and examples of this type as arguments of ``msgspec.Meta``"""
        kwarg_definition = self.kwarg_definition
        if kwarg_definition is None:
            return {}
        documentation = {
            "title": kwarg_definition.title,
            "description": kwarg_definition.description,
            "examples": [example.value for example in kwarg_definition.examples] if kwarg_definition.examples else None,
        }
        return {name: value for name, value in documentation.items() if value is not None}

    @property
    def is_di_field(self) -> bool:
        from litestar.di import Dependency

        return self.has_metadata(Dependency)

    @property
    def has_default(self) -> bool:
        """Check if the field has a default value.

        Returns:
            True if the default is not Empty or Ellipsis otherwise False.
        """
        return self.default is not Empty and self.default is not Ellipsis

    @property
    def is_non_string_iterable(self) -> bool:
        """Check if the field type is an Iterable.

        If ``self.annotation`` is an optional union, only the non-optional members of the union are evaluated.

        See: https://github.com/litestar-org/litestar/issues/1106
        """
        annotation = self.annotation
        if self.is_optional:
            annotation = make_non_optional_union(annotation)
        return is_non_string_iterable(annotation)

    @property
    def is_non_string_sequence(self) -> bool:
        """Check if the field type is a non-string Sequence.

        If ``self.annotation`` is an optional union, only the non-optional members of the union are evaluated.

        See: https://github.com/litestar-org/litestar/issues/1106
        """
        annotation = self.annotation
        if self.is_optional:
            annotation = make_non_optional_union(annotation)
        return is_non_string_sequence(annotation)

    @property
    def is_any(self) -> bool:
        """Check if the field type is Any."""
        return is_any(self.annotation)

    @property
    def is_generic(self) -> bool:
        """Check if the field type is a custom class extending Generic."""
        return is_generic(self.annotation)

    @property
    def is_simple_type(self) -> bool:
        """Check if the field type is a singleton value (e.g. int, str etc.)."""
        return not (
            self.is_generic or self.is_optional or self.is_union or self.is_mapping or self.is_non_string_iterable
        )

    @property
    def is_marker_field(self) -> bool:
        """Check if the field declares its source explicitly, either via a parameter /
        body marker ('FromQuery[]', 'Body(...)', etc.) or a dependency marker
        ('NamedDependency[]').
        """
        return isinstance(self.kwarg_definition, ParameterMarker) or self.is_di_field

    @property
    def is_const(self) -> bool:
        """Check if the field is defined as constant value."""
        return bool(self.kwarg_definition and getattr(self.kwarg_definition, "const", False))

    @property
    def is_required(self) -> bool:
        """Check if the field should be marked as a required parameter."""
        if Required in self.type_wrappers:  # type: ignore[comparison-overlap]
            return True

        if NotRequired in self.type_wrappers or UnsetType in self.args:  # type: ignore[comparison-overlap]
            return False

        if isinstance(self.kwarg_definition, ParameterKwarg) and self.kwarg_definition.required is not None:
            return self.kwarg_definition.required

        return not self.has_default

    @property
    def is_annotated(self) -> bool:
        """Check if the field type is Annotated."""
        return any(a in self.type_wrappers for a in _ANNOTATED_TYPE_FORMS)  # type: ignore[comparison-overlap]

    @property
    def is_literal(self) -> bool:
        """Check if the field type is Literal."""
        return self.origin is Literal

    @property
    def is_forward_ref(self) -> bool:
        """Whether the annotation is a forward reference or not."""
        return isinstance(self.annotation, (str, ForwardRef))

    @property
    def is_mapping(self) -> bool:
        """Whether the annotation is a mapping or not."""
        return self.is_subclass_of(Mapping)

    @property
    def is_tuple(self) -> bool:
        """Whether the annotation is a ``tuple`` or not."""
        return self.is_subclass_of(tuple)

    @property
    def is_new_type(self) -> bool:
        """Whether the declared type is a ``NewType``."""
        return isinstance(self.declared_type, NewType)

    @property
    def is_type_alias_type(self) -> bool:
        """Whether the annotation is a ``TypeAliasType``"""
        return isinstance(self.annotation, TypeAliasTypes)

    @property
    def is_type_var(self) -> bool:
        """Whether the annotation is a TypeVar or not."""
        return isinstance(self.annotation, TypeVar)

    @property
    def is_union(self) -> bool:
        """Whether the annotation is a union type or not."""
        return self.origin in UnionTypes

    @property
    def is_optional(self) -> bool:
        """Whether the annotation is Optional or not."""
        return bool(self.is_union and NoneType in self.args)

    @property
    def is_builtin_constant_type(self) -> bool:
        return self.annotation in (NoneType, True, False, Ellipsis)

    @property
    def is_none_type(self) -> bool:
        """Whether the annotation is NoneType or not."""
        return self.annotation is NoneType

    @property
    def is_collection(self) -> bool:
        """Whether the annotation is a collection type or not."""
        return self.is_subclass_of(Collection)

    @property
    def is_non_string_collection(self) -> bool:
        """Whether the annotation is a non-string collection type or not."""
        return self.is_collection and not self.is_subclass_of((str, bytes))

    @property
    def bound_types(self) -> tuple[FieldDefinition, ...] | None:
        """A tuple of bound types - if the annotation is a TypeVar with bound types, otherwise None."""
        if self.is_type_var and (bound := getattr(self.annotation, "__bound__", None)):
            if is_union(bound):
                return tuple(FieldDefinition.from_annotation(t) for t in get_args(bound))
            return (FieldDefinition.from_annotation(bound),)
        return None

    @property
    def generic_types(self) -> tuple[FieldDefinition, ...] | None:
        """A tuple of generic types passed into the annotation - if its generic."""
        if not (bases := getattr(self.annotation, "__orig_bases__", None)):
            return None
        args: list[FieldDefinition] = []
        for base_args in [getattr(base, "__args__", ()) for base in bases]:
            for arg in base_args:
                field_definition = FieldDefinition.from_annotation(arg)
                if field_definition.generic_types:
                    args.extend(field_definition.generic_types)
                else:
                    args.append(field_definition)
        return tuple(args)

    @property
    def is_dataclass_type(self) -> bool:
        """Whether the annotation is a dataclass type or not."""

        return is_dataclass(cast("type", self.origin or self.annotation))

    @property
    def is_typeddict_type(self) -> bool:
        """Whether the type is TypedDict or not."""

        return is_typeddict(self.origin or self.annotation)

    @property
    def is_enum(self) -> bool:
        return self.is_subclass_of(Enum)

    @property
    def type_(self) -> Any:
        """The type of the annotation with all the wrappers removed, including the generic types."""

        return self.origin or self.annotation

    def is_subclass_of(self, cl: type[Any] | tuple[type[Any], ...]) -> bool:
        """Whether the annotation is a subclass of the given type.

        Where ``self.annotation`` is a union type, this method will return ``True`` when all members of the union are
        a subtype of ``cl``, otherwise, ``False``.

        Args:
            cl: The type to check, or tuple of types. Passed as 2nd argument to ``issubclass()``.

        Returns:
            Whether the annotation is a subtype of the given type(s).
        """
        if self.origin:
            if self.origin in UnionTypes:
                return all(t.is_subclass_of(cl) for t in self.inner_types)

            return self.origin not in UnionTypes and is_class_and_subclass(self.origin, cl)

        if self.annotation is AnyStr:
            return is_class_and_subclass(str, cl) or is_class_and_subclass(bytes, cl)

        return self.annotation is not Any and not self.is_type_var and is_class_and_subclass(self.annotation, cl)

    def has_inner_subclass_of(self, cl: type[Any] | tuple[type[Any], ...]) -> bool:
        """Whether any generic args are a subclass of the given type.

        Args:
            cl: The type to check, or tuple of types. Passed as 2nd argument to ``issubclass()``.

        Returns:
            Whether any of the type's generic args are a subclass of the given type.
        """
        return any(t.is_subclass_of(cl) for t in self.inner_types)

    def get_type_hints(
        self, *, include_extras: bool = False, resolve_generics: bool = False, namespace: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Get the type hints for the annotation.

        Args:
            include_extras: Flag to indicate whether to include ``Annotated[T, ...]`` or not.
            resolve_generics: Flag to indicate whether to resolve the generic types in the type hints or not.
            namespace: Additional names to use when resolving forward references.

        Returns:
            The type hints.
        """

        # an empty dict must become None: get_type_hints only merges class-body
        # locals (vars of each base) when localns is None
        localns = namespace or None
        if self.origin is not None or self.is_generic:
            if resolve_generics:
                return get_type_hints_with_generics_resolved(
                    self.annotation, include_extras=include_extras, localns=localns
                )
            return get_type_hints(self.origin or self.annotation, include_extras=include_extras, localns=localns)

        return get_type_hints(self.annotation, include_extras=include_extras, localns=localns)

    @classmethod
    def from_annotation(cls, annotation: Any, **kwargs: Any) -> FieldDefinition:
        """Initialize FieldDefinition.

        Args:
            annotation: The type annotation. This should be extracted from the return of
                ``get_type_hints(..., include_extras=True)`` so that forward references are resolved and recursive
                ``Annotated`` types are flattened.
            **kwargs: Additional keyword arguments to pass to the ``FieldDefinition`` constructor.

        Returns:
            FieldDefinition
        """

        return cls._from_alias_free_annotation(
            resolve_aliases(annotation if annotation is not Empty else Any), annotation, kwargs
        )

    @classmethod
    def _from_alias_free_annotation(cls, annotation: Any, raw: Any, kwargs: dict[str, Any]) -> FieldDefinition:
        unwrapped, metadata, wrappers = unwrap_annotation(annotation)
        while isinstance(unwrapped, NewType):
            unwrapped, supertype_metadata, supertype_wrappers = unwrap_annotation(
                resolve_aliases(unwrapped.__supertype__)
            )
            metadata = supertype_metadata + metadata
            wrappers |= supertype_wrappers
        origin = get_origin(unwrapped)

        annotation_args = () if origin is abc.Callable else get_args(unwrapped)

        if isinstance(default := kwargs.get("default"), KwargDefinition):
            # TODO: Remove in 4.0
            raise_for_kwarg_as_default(default)

        declared_kwarg_definition: KwargDefinition | None = None
        if not kwargs.get("kwarg_definition"):
            if declared_kwarg_definition := next((v for v in metadata if isinstance(v, KwargDefinition)), None):
                kwargs["kwarg_definition"] = declared_kwarg_definition
            elif (extra := kwargs.get("extra", {})) and "kwarg_definition" in extra:
                kwargs["kwarg_definition"] = extra.pop("kwarg_definition")

        # the metadata is in the order of its declaration, and a later declaration replaces an earlier one
        kwarg_definition_merge_args: dict[str, Any] = {}
        for meta in metadata:
            if declared_kwarg_definition is not None and meta is declared_kwarg_definition:
                kwarg_definition_merge_args = {
                    name: value for name, value in kwarg_definition_merge_args.items() if getattr(meta, name) is None
                }
            else:
                kwarg_definition_merge_args.update(_kwarg_definition_args(meta, unwrapped))
        if declared_kwarg_definition:
            metadata = tuple(v for v in metadata if not isinstance(v, KwargDefinition))

        if kwarg_definition_merge_args:
            if existing_kwargs_definition := kwargs.get("kwarg_definition"):
                kwargs["kwarg_definition"] = dataclasses.replace(
                    existing_kwargs_definition, **kwarg_definition_merge_args
                )
            else:
                # a parameter or body is only ever declared via an explicit marker, so plain
                # constraint metadata becomes a plain 'KwargDefinition'
                kwargs["kwarg_definition"] = KwargDefinition(**kwarg_definition_merge_args)

        kwargs.setdefault("annotation", unwrapped)
        kwargs.setdefault("args", annotation_args)
        kwargs.setdefault("default", Empty)
        kwargs.setdefault("extra", {})
        kwargs.setdefault(
            "inner_types", tuple(cls._from_alias_free_annotation(arg, arg, {}) for arg in annotation_args)
        )
        kwargs.setdefault("instantiable_origin", get_instantiable_origin(origin, unwrapped))
        kwargs.setdefault("kwarg_definition", None)
        kwargs.setdefault("metadata", metadata)
        kwargs.setdefault("name", "")
        kwargs.setdefault("origin", origin)
        kwargs.setdefault("raw", raw)
        kwargs.setdefault("safe_generic_origin", get_safe_generic_origin(origin, unwrapped))
        kwargs.setdefault("type_wrappers", wrappers)

        return FieldDefinition(**kwargs)

    @classmethod
    def from_kwarg(
        cls,
        annotation: Any,
        name: str,
        default: Any = Empty,
        inner_types: tuple[FieldDefinition, ...] | None = None,
        kwarg_definition: KwargDefinition | None = None,
        extra: dict[str, Any] | None = None,
    ) -> FieldDefinition:
        """Create a new FieldDefinition instance.

        Args:
            annotation: The type of the kwarg.
            name: Field name.
            default: A default value.
            inner_types: A tuple of FieldDefinition instances representing the inner types, if any.
            kwarg_definition: Kwarg Parameter.
            extra: A mapping of extra values.

        Returns:
            FieldDefinition instance.
        """

        return cls.from_annotation(
            annotation,
            name=name,
            default=default,
            **{
                k: v
                for k, v in {
                    "inner_types": inner_types,
                    "kwarg_definition": kwarg_definition,
                    "extra": extra,
                }.items()
                if v is not None
            },
        )

    @classmethod
    def from_parameter(cls, parameter: Parameter, fn_type_hints: dict[str, Any]) -> FieldDefinition:
        """Initialize ParsedSignatureParameter.

        Args:
            parameter: inspect.Parameter
            fn_type_hints: mapping of names to types. Should be result of ``get_type_hints()``, preferably via the
                ``litestar.utils.signature.get_fn_type_hints()`` helper.

        Returns:
            ParsedSignatureParameter.

        """
        try:
            annotation = fn_type_hints[parameter.name]
        except KeyError as e:
            raise ImproperlyConfiguredException(
                f"'{parameter.name}' does not have a type annotation. If it should receive any value, use 'Any'."
            ) from e

        return FieldDefinition.from_kwarg(
            annotation=annotation,
            name=parameter.name,
            default=Empty if parameter.default is Signature.empty else parameter.default,
        )

    def match_predicate_recursively(self, predicate: Callable[[FieldDefinition], bool]) -> bool:
        """Recursively test the passed in predicate against the field and any of its inner fields.

        Args:
            predicate: A callable that receives a field definition instance as an arg and returns a boolean.

        Returns:
            A boolean.
        """
        return predicate(self) or any(t.match_predicate_recursively(predicate) for t in self.inner_types)
