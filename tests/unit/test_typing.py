from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar, Final, ForwardRef, Generic, List, Literal, NewType, Optional, Tuple, TypeVar, Union

import annotated_types
import msgspec
import pytest
from typing_extensions import (
    Annotated,
    NotRequired,
    Required,
    TypedDict,
    get_type_hints,
)
from typing_extensions import TypeAliasType as TeTypeAliasType
from typing_extensions import TypeVar as TeTypeVar

from litestar.exceptions import ImproperlyConfiguredException

try:
    from typing import TypeAliasType  # type: ignore[attr-defined]
except ImportError:
    TypeAliasType = TeTypeAliasType

from litestar.openapi.spec import Example
from litestar.params import KwargDefinition, ParameterKwarg, QueryParameter, SkipValidation
from litestar.typing import FieldDefinition
from tests.unit.test_utils.test_signature import T, _check_field_definition, field_definition_int, test_type_hints


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (
            int,
            {
                "raw": int,
                "annotation": int,
                "origin": None,
                "args": (),
                "metadata": (),
                "safe_generic_origin": None,
                "inner_types": (),
            },
        ),
        (
            List[int],
            {
                "raw": List[int],
                "annotation": List[int],
                "origin": list,
                "args": (int,),
                "metadata": (),
                "safe_generic_origin": list,
                "inner_types": (field_definition_int,),
            },
        ),
        (
            Annotated[int, "foo"],
            {
                "raw": Annotated[int, "foo"],
                "annotation": int,
                "origin": None,
                "args": (),
                "metadata": ("foo",),
                "safe_generic_origin": None,
                "inner_types": (),
            },
        ),
        (
            Annotated[List[int], "foo"],
            {
                "raw": Annotated[List[int], "foo"],
                "annotation": List[int],
                "origin": list,
                "args": (int,),
                "metadata": ("foo",),
                "safe_generic_origin": list,
                "inner_types": (field_definition_int,),
            },
        ),
        (
            test_type_hints["req_int"],
            {
                "raw": test_type_hints["req_int"],
                "annotation": int,
                "origin": None,
                "args": (),
                "metadata": (),
                "safe_generic_origin": None,
                "inner_types": (),
            },
        ),
        (
            test_type_hints["req_list_int"],
            {
                "raw": test_type_hints["req_list_int"],
                "annotation": list[int],
                "origin": list,
                "args": (int,),
                "metadata": (),
                "safe_generic_origin": list,
                "inner_types": (field_definition_int,),
            },
        ),
        (
            test_type_hints["not_req_int"],
            {
                "raw": test_type_hints["not_req_int"],
                "annotation": int,
                "origin": None,
                "args": (),
                "metadata": (),
                "safe_generic_origin": None,
                "inner_types": (),
            },
        ),
        (
            test_type_hints["not_req_list_int"],
            {
                "raw": test_type_hints["not_req_list_int"],
                "annotation": list[int],
                "origin": list,
                "args": (int,),
                "metadata": (),
                "safe_generic_origin": list,
                "inner_types": (field_definition_int,),
            },
        ),
        (
            test_type_hints["ann_req_int"],
            {
                "raw": test_type_hints["ann_req_int"],
                "annotation": int,
                "origin": None,
                "args": (),
                "metadata": ("foo",),
                "safe_generic_origin": None,
                "inner_types": (),
            },
        ),
        (
            test_type_hints["ann_req_list_int"],
            {
                "raw": test_type_hints["ann_req_list_int"],
                "annotation": list[int],
                "origin": list,
                "args": (int,),
                "metadata": ("foo",),
                "safe_generic_origin": list,
                "inner_types": (field_definition_int,),
            },
        ),
    ],
)
def test_field_definition_from_annotation(annotation: Any, expected: dict[str, Any]) -> None:
    """Test FieldDefinition.from_annotation."""
    _check_field_definition(FieldDefinition.from_annotation(annotation), expected)


def test_field_definition_kwarg_definition_from_extras() -> None:
    kwarg_definition = KwargDefinition()
    assert (
        FieldDefinition.from_annotation(int, extra={"kwarg_definition": kwarg_definition}).kwarg_definition
        is kwarg_definition
    )


def test_field_definition_kwarg_definition_from_kwargs() -> None:
    kwarg_definition = KwargDefinition()
    assert FieldDefinition.from_annotation(int, kwarg_definition=kwarg_definition).kwarg_definition is kwarg_definition


def test_field_definition_with_annotated_kwarg_definition() -> None:
    kwarg_definition = KwargDefinition()
    fd = FieldDefinition.from_annotation(Annotated[str, kwarg_definition])
    assert fd.kwarg_definition is kwarg_definition


@pytest.mark.parametrize(
    "constraint",
    [
        pytest.param(annotated_types.Gt(0), id="annotated-types"),
        pytest.param(msgspec.Meta(gt=0), id="msgspec-meta"),
    ],
)
def test_constraint_metadata_on_data_is_plain_kwarg_definition(constraint: Any) -> None:
    field_definition = FieldDefinition.from_kwarg(annotation=Annotated[int, constraint], name="data")
    assert type(field_definition.kwarg_definition) is KwargDefinition
    assert field_definition.kwarg_definition.gt == 0


def test_msgspec_meta_is_extracted() -> None:
    meta = msgspec.Meta(min_length=1, max_length=3, title="title", description="description", examples=["ab"])

    assert FieldDefinition.from_annotation(Annotated[str, meta]).kwarg_definition == KwargDefinition(
        min_length=1, max_length=3, title="title", description="description", examples=[Example(value="ab")]
    )
    assert FieldDefinition.from_annotation(Annotated[list[int], msgspec.Meta(min_length=1)]).kwarg_definition == (
        KwargDefinition(min_items=1)
    )


_positive = Annotated[int, msgspec.Meta(gt=0)]
_aware = Annotated[datetime, msgspec.Meta(tz=True)]
_described = Annotated[str, msgspec.Meta(title="t", description="d", examples=["e"])]
_UserIdForMsgspec = NewType("_UserIdForMsgspec", int)


@pytest.mark.parametrize(
    "annotation, expected",
    [
        pytest.param(Annotated[int, msgspec.Meta(gt=0)], _positive, id="msgspec-meta"),
        pytest.param(Annotated[int, annotated_types.Gt(0)], _positive, id="annotated-types"),
        pytest.param(Annotated[int, KwargDefinition(gt=0)], _positive, id="kwarg-definition"),
        pytest.param(Annotated[int, QueryParameter(gt=0)], _positive, id="parameter-marker"),
        pytest.param(Optional[Annotated[int, annotated_types.Gt(0)]], Optional[_positive], id="member-of-union"),
        pytest.param(Annotated[Optional[int], annotated_types.Gt(0)], Optional[_positive], id="on-union"),
        pytest.param(
            Annotated[Union[str, bytes, None], annotated_types.MinLen(2)],
            Union[Annotated[str, msgspec.Meta(min_length=2)], Annotated[bytes, msgspec.Meta(min_length=2)], None],
            id="on-union-of-two-types",
        ),
        pytest.param(list[Annotated[int, annotated_types.Gt(0)]], list[_positive], id="in-list"),
        pytest.param(dict[str, Annotated[int, annotated_types.Gt(0)]], dict[str, _positive], id="in-dict"),
        pytest.param(
            Annotated[list[int], annotated_types.MinLen(2)],
            Annotated[list[int], msgspec.Meta(min_length=2)],
            id="on-list",
        ),
        pytest.param(
            Annotated[list[int], KwargDefinition(min_items=2, max_items=3)],
            Annotated[list[int], msgspec.Meta(min_length=2, max_length=3)],
            id="items-on-list",
        ),
        pytest.param(
            Annotated[tuple[int, ...], annotated_types.MinLen(2)],
            Annotated[tuple[int, ...], msgspec.Meta(min_length=2)],
            id="on-tuple-of-any-length",
        ),
        pytest.param(
            Annotated[Decimal, annotated_types.Gt(0)],
            Annotated[Decimal, msgspec.Meta(gt=0)],
            id="not-supported-by-msgspec",
        ),
        pytest.param(Annotated[int, QueryParameter(gt=0, documentation_only=True)], int, id="documentation-only"),
        pytest.param(_aware, _aware, id="timezone"),
        pytest.param(list[_aware], list[_aware], id="timezone-in-list"),
        pytest.param(Optional[_described], Optional[_described], id="documentation-on-member-of-union"),
        pytest.param(
            list[Annotated[Optional[int], KwargDefinition(gt=0, title="t", examples=[Example(value=1)])]],
            list[Annotated[Optional[_positive], msgspec.Meta(title="t", examples=[1])]],
            id="documentation-on-union-in-list",
        ),
        pytest.param(Annotated[int, KwargDefinition(gt=0, title="t")], _positive, id="documentation-on-type-itself"),
        pytest.param(SkipValidation[Annotated[int, annotated_types.Gt(0)]], Any, id="skip-validation"),
        pytest.param(list[_UserIdForMsgspec], list[int], id="new-type-in-list"),
    ],
)
def test_to_msgspec_annotation(annotation: Any, expected: Any) -> None:
    assert FieldDefinition.from_annotation(annotation).to_msgspec_annotation() == expected


_le_ten = Annotated[int, annotated_types.Le(10)]
_LeTen: Any = TeTypeAliasType("_LeTen", _le_ten)  # pyright: ignore[reportGeneralTypeIssues]


@pytest.mark.parametrize(
    "annotation, expected",
    [
        pytest.param(Annotated[_le_ten, QueryParameter(le=5)], 5, id="marker-after"),
        pytest.param(Annotated[_LeTen, QueryParameter(le=5)], 5, id="marker-after-alias"),
        pytest.param(Annotated[int, QueryParameter(le=5), annotated_types.Le(10)], 10, id="marker-before"),
        pytest.param(Annotated[_le_ten, QueryParameter(gt=0)], 10, id="marker-without-the-constraint"),
        pytest.param(Annotated[_le_ten, annotated_types.Le(5)], 5, id="two-constraints"),
        pytest.param(Annotated[_le_ten, msgspec.Meta(le=5)], 5, id="two-notations"),
    ],
)
def test_later_constraint_replaces_earlier_one(annotation: Any, expected: int) -> None:
    kwarg_definition = FieldDefinition.from_annotation(annotation).kwarg_definition
    assert kwarg_definition is not None
    assert kwarg_definition.le == expected


@pytest.mark.parametrize("annotation", [int, Optional[int], list[int], dict[str, list[int]], Literal[1, 2]])
def test_to_msgspec_annotation_without_constraints_is_the_annotation(annotation: Any) -> None:
    assert FieldDefinition.from_annotation(annotation).to_msgspec_annotation() is annotation


def test_to_msgspec_annotation_without_constrain() -> None:
    annotation = Annotated[list[Union[_positive, _aware, _described]], annotated_types.MinLen(1)]

    assert (
        FieldDefinition.from_annotation(annotation).to_msgspec_annotation(apply_constraints=False)
        == (list[Union[int, datetime, str]])
    )


def test_field_definition_from_union_annotation() -> None:
    """Test FieldDefinition.from_annotation for Union."""
    annotation = Union[int, List[int]]
    expected = {
        "raw": annotation,
        "annotation": annotation,
        "origin": Union,
        "args": (int, List[int]),
        "metadata": (),
        "safe_generic_origin": Union,
        "inner_types": (FieldDefinition.from_annotation(int), FieldDefinition.from_annotation(List[int])),
    }
    _check_field_definition(FieldDefinition.from_annotation(annotation), expected)


@pytest.mark.parametrize("value", ["int", ForwardRef("int")])
def test_field_definition_is_forward_ref_predicate(value: Any) -> None:
    """Test FieldDefinition with ForwardRef."""
    field_definition = FieldDefinition.from_annotation(value)
    assert field_definition.is_forward_ref is True
    assert field_definition.annotation == value
    assert field_definition.origin is None
    assert field_definition.args == ()
    assert field_definition.metadata == ()
    assert field_definition.is_annotated is False
    assert field_definition.is_required is True
    assert field_definition.safe_generic_origin is None
    assert field_definition.inner_types == ()


def test_field_definition_is_type_var_predicate() -> None:
    """Test FieldDefinition.is_type_var."""
    assert FieldDefinition.from_annotation(int).is_type_var is False
    assert FieldDefinition.from_annotation(T).is_type_var is True
    assert FieldDefinition.from_annotation(Union[int, T]).is_type_var is False  # pyright: ignore[reportGeneralTypeIssues]


def test_field_definition_is_union_predicate() -> None:
    """Test FieldDefinition.is_union."""
    assert FieldDefinition.from_annotation(int).is_union is False
    assert FieldDefinition.from_annotation(Optional[int]).is_union is True
    assert FieldDefinition.from_annotation(Union[int, None]).is_union is True
    assert FieldDefinition.from_annotation(Union[int, str]).is_union is True


def test_field_definition_is_optional_predicate() -> None:
    """Test FieldDefinition.is_optional."""
    assert FieldDefinition.from_annotation(int).is_optional is False
    assert FieldDefinition.from_annotation(Optional[int]).is_optional is True
    assert FieldDefinition.from_annotation(Union[int, None]).is_optional is True
    assert FieldDefinition.from_annotation(Union[int, None, str]).is_optional is True
    assert FieldDefinition.from_annotation(Union[int, str]).is_optional is False


def test_field_definition_is_dataclass_predicate() -> None:
    """Test FieldDefinition.is_dataclass."""

    class NormalClass: ...

    @dataclass
    class NormalDataclass: ...

    @dataclass
    class GenericDataclass(Generic[T]): ...

    assert FieldDefinition.from_annotation(NormalDataclass).is_dataclass_type is True
    assert FieldDefinition.from_annotation(GenericDataclass).is_dataclass_type is True
    assert FieldDefinition.from_annotation(GenericDataclass[int]).is_dataclass_type is True
    assert FieldDefinition.from_annotation(GenericDataclass[T]).is_dataclass_type is True  # type: ignore[valid-type]
    assert FieldDefinition.from_annotation(NormalClass).is_dataclass_type is False


def test_field_definition_is_typeddict_predicate() -> None:
    """Test FieldDefinition.is_typeddict."""

    class NormalClass: ...

    class TypedDictClass(TypedDict): ...

    assert FieldDefinition.from_annotation(NormalClass).is_typeddict_type is False
    assert FieldDefinition.from_annotation(TypedDictClass).is_typeddict_type is True

    class GenericTypedDictClass(TypedDict, Generic[T]): ...

    assert FieldDefinition.from_annotation(GenericTypedDictClass).is_typeddict_type is True
    assert FieldDefinition.from_annotation(GenericTypedDictClass[int]).is_typeddict_type is True
    assert FieldDefinition.from_annotation(GenericTypedDictClass[T]).is_typeddict_type is True  # type: ignore[valid-type]


def test_field_definition_is_subclass_of() -> None:
    """Test FieldDefinition.is_type_of."""
    assert FieldDefinition.from_annotation(bool).is_subclass_of(int) is True
    assert FieldDefinition.from_annotation(bool).is_subclass_of(str) is False
    assert FieldDefinition.from_annotation(Union[int, str]).is_subclass_of(int) is False
    assert FieldDefinition.from_annotation(List[int]).is_subclass_of(list) is True
    assert FieldDefinition.from_annotation(List[int]).is_subclass_of(int) is False
    assert FieldDefinition.from_annotation(Optional[int]).is_subclass_of(int) is False
    assert FieldDefinition.from_annotation(Union[bool, int]).is_subclass_of(int) is True


def test_field_definition_has_inner_subclass_of() -> None:
    """Test FieldDefinition.has_type_of."""
    assert FieldDefinition.from_annotation(List[int]).has_inner_subclass_of(int) is True
    assert FieldDefinition.from_annotation(List[int]).has_inner_subclass_of(str) is False
    assert FieldDefinition.from_annotation(List[Union[int, str]]).has_inner_subclass_of(int) is False


def test_field_definition_equality() -> None:
    assert FieldDefinition.from_annotation(int) == FieldDefinition.from_annotation(int)
    assert FieldDefinition.from_annotation(int) == FieldDefinition.from_annotation(Annotated[int, "meta"])
    assert FieldDefinition.from_annotation(int) != int
    assert FieldDefinition.from_annotation(List[int]) == FieldDefinition.from_annotation(List[int])
    assert FieldDefinition.from_annotation(List[int]) != FieldDefinition.from_annotation(List[str])
    assert FieldDefinition.from_annotation(List[str]) != FieldDefinition.from_annotation(Tuple[str])
    assert FieldDefinition.from_annotation(Optional[str]) == FieldDefinition.from_annotation(Union[str, None])


def test_field_definition_hash() -> None:
    assert hash(FieldDefinition.from_annotation(int)) == hash(FieldDefinition.from_annotation(int))
    assert hash(FieldDefinition.from_annotation(Annotated[int, False])) == hash(
        FieldDefinition.from_annotation(Annotated[int, False])
    )
    assert hash(FieldDefinition.from_annotation(int)) == hash(FieldDefinition.from_annotation(Annotated[int, "meta"]))
    assert hash(FieldDefinition.from_kwarg(int, name="a")) == hash(FieldDefinition.from_kwarg(int, name="b"))
    assert hash(FieldDefinition.from_annotation(Union[str, int])) != hash(
        FieldDefinition.from_annotation(Union[int, str])
    )


def test_is_required() -> None:
    class Foo(TypedDict):
        required: Required[str]
        not_required: NotRequired[str]

    class Bar(msgspec.Struct):
        unset: Union[str, msgspec.UnsetType] = msgspec.UNSET
        with_default: str = ""
        with_none_default: Union[str, None] = None

    assert FieldDefinition.from_annotation(get_type_hints(Foo, include_extras=True)["required"]).is_required is True
    assert (
        FieldDefinition.from_annotation(get_type_hints(Foo, include_extras=True)["not_required"]).is_required is False
    )
    assert FieldDefinition.from_annotation(get_type_hints(Bar, include_extras=True)["unset"]).is_required is False

    assert (
        FieldDefinition.from_kwarg(
            name="foo", kwarg_definition=ParameterKwarg(required=False), annotation=str
        ).is_required
        is False
    )
    assert (
        FieldDefinition.from_kwarg(
            name="foo", kwarg_definition=ParameterKwarg(required=True), annotation=str
        ).is_required
        is True
    )
    assert (
        FieldDefinition.from_kwarg(
            name="foo",
            kwarg_definition=ParameterKwarg(required=None),
            annotation=str,
            default=None,
        ).is_required
        is False
    )
    assert (
        FieldDefinition.from_kwarg(
            name="foo", kwarg_definition=ParameterKwarg(required=None), annotation=str
        ).is_required
        is True
    )

    # Nullable type without a default is required (nullability != optionality)
    nullable_field = FieldDefinition.from_annotation(Optional[str])
    assert nullable_field.is_required is True
    assert nullable_field.is_optional is True
    assert FieldDefinition.from_annotation(str).is_required is True

    assert FieldDefinition.from_annotation(Any).is_required is True

    # from_annotation only sees the type, not the default value from the struct definition
    assert FieldDefinition.from_annotation(get_type_hints(Bar)["with_default"]).is_required is True
    assert FieldDefinition.from_annotation(get_type_hints(Bar)["with_none_default"]).is_required is True


def test_field_definition_bound_type() -> None:
    class Foo:
        pass

    class Bar:
        pass

    bound = TypeVar("bound", bound=Foo)
    multiple_bounds = TypeVar("multiple_bounds", bound=Union[Foo, Bar])

    assert FieldDefinition.from_annotation(str).bound_types is None
    assert FieldDefinition.from_annotation(T).bound_types is None

    bound_types = FieldDefinition.from_annotation(bound).bound_types

    assert bound_types
    assert len(bound_types) == 1
    assert isinstance(bound_types[0], FieldDefinition)
    assert bound_types[0].raw is Foo

    bound_types_union = FieldDefinition.from_annotation(multiple_bounds).bound_types
    assert bound_types_union
    assert len(bound_types_union) == 2
    assert bound_types_union[0].raw is Foo
    assert bound_types_union[1].raw is Bar


def test_nested_generic_types() -> None:
    V = TypeVar("V")

    class Foo(Generic[T]):
        pass

    class Bar(Generic[T, V]):
        pass

    class Baz(Generic[T], Bar[T, str]):
        pass

    fd_simple = FieldDefinition.from_annotation(Foo)
    assert fd_simple.generic_types
    assert len(fd_simple.generic_types) == 1
    assert fd_simple.generic_types[0].raw == T

    fd_union = FieldDefinition.from_annotation(Bar)
    assert fd_union.generic_types
    assert len(fd_union.generic_types) == 2
    assert fd_union.generic_types[0].raw == T
    assert fd_union.generic_types[1].raw == V

    fd_nested = FieldDefinition.from_annotation(Baz)
    assert fd_nested.generic_types
    assert len(fd_nested.generic_types) == 3
    assert fd_nested.generic_types[0].raw == T
    assert fd_nested.generic_types[1].raw == T
    assert fd_nested.generic_types[2].raw == str


@dataclass
class GenericDataclass(Generic[T]):
    foo: T


@dataclass
class NormalDataclass:
    foo: int


@pytest.mark.parametrize(
    ("annotation", "expected_type_hints"),
    ((GenericDataclass[str], {"foo": str}), (GenericDataclass, {"foo": T}), (NormalDataclass, {"foo": int})),
)
def test_field_definition_get_type_hints(annotation: Any, expected_type_hints: dict[str, Any]) -> None:
    assert (
        FieldDefinition.from_annotation(annotation).get_type_hints(include_extras=True, resolve_generics=True)
        == expected_type_hints
    )


@pytest.mark.parametrize(
    ("annotation", "expected_type_hints"),
    ((GenericDataclass[str], {"foo": T}), (GenericDataclass, {"foo": T}), (NormalDataclass, {"foo": int})),
)
def test_field_definition_get_type_hints_dont_resolve_generics(
    annotation: Any, expected_type_hints: dict[str, Any]
) -> None:
    assert (
        FieldDefinition.from_annotation(annotation).get_type_hints(include_extras=True, resolve_generics=False)
        == expected_type_hints
    )


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(TypeAliasType("IntAlias", int), id="typing.TypeAliasType"),  # pyright: ignore[reportGeneralTypeIssues]
        pytest.param(TeTypeAliasType("IntAlias", int), id="typing_extensions.TypeAliasType"),  # pyright: ignore[reportGeneralTypeIssues]
    ],
)
def test_type_alias_is_replaced_with_its_value(annotation: Any) -> None:
    field_definition = FieldDefinition.from_annotation(annotation)
    assert field_definition.annotation is int
    assert field_definition.raw is annotation
    assert not field_definition.is_type_alias_type


@pytest.mark.skipif(sys.version_info < (3, 12), reason="type keyword not available before 3.12")
def test_type_alias_of_type_keyword_is_replaced_with_its_value() -> None:
    ctx: dict[str, Any] = {}
    exec("type IntAlias = int", ctx, None)
    annotation = ctx["IntAlias"]
    field_definition = FieldDefinition.from_annotation(annotation)
    assert field_definition.annotation is int
    assert not field_definition.is_type_alias_type


class _ReferencedInAlias: ...


_IntAlias: Any = TeTypeAliasType("_IntAlias", int)  # pyright: ignore[reportGeneralTypeIssues]
_T = TeTypeVar("_T")
_D = TeTypeVar("_D", default=str)
_Page: Any = TeTypeAliasType("_Page", list[_T], type_params=(_T,))  # type: ignore[arg-type]
_Letters: Any = TeTypeAliasType("_Letters", Literal["a", "b"])  # pyright: ignore[reportGeneralTypeIssues]


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        pytest.param(list[_IntAlias], list[int], id="type-argument"),
        pytest.param(Optional[_IntAlias], Optional[int], id="optional"),
        pytest.param(Annotated[_IntAlias, "meta"], int, id="annotated"),
        pytest.param(NotRequired[_IntAlias], int, id="not-required"),
        pytest.param(Final[_IntAlias], int, id="final"),
        pytest.param(ClassVar[_IntAlias], ClassVar[int], id="class-var"),
        pytest.param(Literal[_Letters, "c"], Literal["a", "b", "c"], id="in-literal"),
        pytest.param(TeTypeAliasType("Nested", list[_IntAlias]), list[int], id="alias-in-alias"),  # pyright: ignore[reportGeneralTypeIssues]
        pytest.param(_Page[int], list[int], id="generic"),
        pytest.param(_Page[_IntAlias], list[int], id="generic-with-alias-as-argument"),
        pytest.param(
            TeTypeAliasType("Defaulted", dict[str, _D], type_params=(_D,)),  # type: ignore[arg-type]
            dict[str, str],
            id="default-of-type-parameter",
        ),
        pytest.param(
            TeTypeAliasType("Forward", list["_ReferencedInAlias"]),  # pyright: ignore[reportGeneralTypeIssues]
            list[_ReferencedInAlias],
            id="forward-reference",
        ),
        pytest.param(
            TeTypeAliasType("ForwardGeneric", list["_T"], type_params=(_T,))[int],  # type: ignore[arg-type]
            list[int],
            id="forward-reference-to-type-parameter",
        ),
    ],
)
def test_type_alias_in_annotation(annotation: Any, expected: Any) -> None:
    assert FieldDefinition.from_annotation(annotation).annotation == expected


def test_type_alias_in_union_keeps_kind_of_union() -> None:
    # 'X | Y' is of another type than 'Union[X, Y]' before Python 3.14
    assert type(FieldDefinition.from_annotation(list[_IntAlias] | None).annotation) is type(int | None)
    assert type(FieldDefinition.from_annotation(Optional[_IntAlias]).annotation) is type(Optional[int])


def test_type_alias_with_metadata() -> None:
    positive: Any = TeTypeAliasType("positive", Annotated[int, annotated_types.Gt(0)])  # pyright: ignore[reportGeneralTypeIssues]

    field_definition = FieldDefinition.from_annotation(Annotated[positive, annotated_types.Lt(5)])

    assert field_definition.annotation is int
    assert field_definition.kwarg_definition == KwargDefinition(gt=0, lt=5)


_Json: Any = TeTypeAliasType("_Json", Union[dict[str, "_Json"], int])  # type: ignore[misc]


def test_type_alias_inside_its_own_value_is_kept() -> None:
    field_definition = FieldDefinition.from_annotation(_Json)

    assert field_definition.annotation == Union[dict[str, _Json], int]
    kept = field_definition.inner_types[0].inner_types[1]
    assert kept.annotation is _Json
    assert kept.is_type_alias_type


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(TeTypeAliasType("Missing", list["NotDefined"]), id="undefined-name"),  # type: ignore[name-defined]  # noqa: F821
        pytest.param(_Page, id="generic-without-argument"),
    ],
)
def test_type_alias_that_cannot_be_resolved_is_kept(annotation: Any) -> None:
    field_definition = FieldDefinition.from_annotation(annotation)
    assert field_definition.annotation is annotation
    assert field_definition.is_type_alias_type


def test_type_alias_deeper_than_the_recursion_limit_raises() -> None:
    annotation: Any = int
    for index in range(sys.getrecursionlimit()):
        annotation = TeTypeAliasType(f"Nested{index}", list[annotation])  # type: ignore[misc]

    with pytest.raises(RecursionError):
        FieldDefinition.from_annotation(annotation)


_UserId = NewType("_UserId", int)


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(_UserId, id="new-type"),
        pytest.param(NewType("AdminId", _UserId), id="new-type-of-new-type"),
        pytest.param(NewType("AliasedId", _IntAlias), id="new-type-of-alias"),  # pyright: ignore[reportGeneralTypeIssues]
        pytest.param(Annotated[_UserId, "meta"], id="annotated"),
    ],
)
def test_new_type_is_replaced_with_its_supertype(annotation: Any) -> None:
    field_definition = FieldDefinition.from_annotation(annotation)
    assert field_definition.annotation is int
    assert field_definition.raw is annotation
    assert field_definition.is_new_type


def test_new_type_as_type_argument() -> None:
    field_definition = FieldDefinition.from_annotation(list[_UserId])

    assert field_definition.annotation == list[_UserId]
    assert field_definition.inner_types[0].annotation is int
    assert field_definition.inner_types[0].raw is _UserId


def test_metadata_order_with_nested_annotated() -> None:
    field_definition = FieldDefinition.from_annotation(Annotated[Required[Annotated[int, "inner"]], "outer"])

    assert field_definition.metadata == ("inner", "outer")


def test_final_is_unwrapped() -> None:
    _check_field_definition(FieldDefinition.from_annotation(Final[int]), {"annotation": int, "type_wrappers": {Final}})


def test_new_type_with_metadata() -> None:
    positive_ids = NewType("positive_ids", Annotated[list[int], annotated_types.MinLen(1)])  # pyright: ignore[reportGeneralTypeIssues]

    field_definition = FieldDefinition.from_annotation(Annotated[positive_ids, annotated_types.MaxLen(5)])

    assert field_definition.annotation == list[int]
    assert field_definition.kwarg_definition == KwargDefinition(min_items=1, max_items=5)


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        pytest.param(int, int, id="type"),
        pytest.param(Annotated[int, "meta"], int, id="annotated"),
        pytest.param(_IntAlias, int, id="alias"),
        pytest.param(_UserId, _UserId, id="new-type"),
        pytest.param(Annotated[_UserId, "meta"], _UserId, id="annotated-new-type"),
        pytest.param(TeTypeAliasType("UserIdAlias", _UserId), _UserId, id="alias-of-new-type"),  # pyright: ignore[reportGeneralTypeIssues]
        pytest.param(list[_UserId], list[_UserId], id="new-type-as-type-argument"),
        pytest.param(_Page[_UserId], list[_UserId], id="new-type-as-argument-of-alias"),
    ],
)
def test_declared_type(annotation: Any, expected: Any) -> None:
    assert FieldDefinition.from_annotation(annotation).declared_type == expected


def test_declared_type_of_inner_type() -> None:
    field_definition = FieldDefinition.from_annotation(Optional[_UserId])

    assert field_definition.inner_types[0].declared_type is _UserId


def test_kwarg_definition_as_default_raises() -> None:
    with pytest.raises(
        ImproperlyConfiguredException, match="Usage of parameter defaults to declare metadata is no longer supported."
    ):
        FieldDefinition.from_annotation(int, default=ParameterKwarg())
