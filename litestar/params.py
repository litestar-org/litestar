from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import asdict, dataclass, field
from functools import cached_property
from reprlib import recursive_repr
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, NewType, TypeAlias, TypeVar

from msgspec import Meta

from litestar.datastructures.multi_dicts import MultiDict
from litestar.enums import ParamType, RequestEncodingType
from litestar.types import Empty
from litestar.utils.dataclass import repr_without_defaults, simple_asdict

__all__ = (
    "Body",
    "BodyKwarg",
    "CookieParameter",
    "FromCookie",
    "FromHeader",
    "FromPath",
    "FromQuery",
    "HeaderParameter",
    "JSONBody",
    "KwargDefinition",
    "MsgPackBody",
    "MultipartBody",
    "ParameterKwarg",
    "ParameterMarker",
    "PathParameter",
    "QueryParameter",
    "QueryParams",
    "RawBody",
    "RequestBody",
    "RequestCookies",
    "SkipValidation",
    "SkipValidationMarker",
    "URLEncodedBody",
)

if TYPE_CHECKING:
    from litestar.openapi.spec.example import Example
    from litestar.openapi.spec.external_documentation import (
        ExternalDocumentation,
    )


T = TypeVar("T")


class ParameterMarker:
    """Base class of the annotation metadata that marks how Litestar handles a parameter:
    parameter and body kwargs such as :class:`QueryParameter` and :class:`BodyKwarg`, and
    :class:`SkipValidationMarker`.
    """


@dataclass(frozen=True)
class KwargDefinition:
    """Data container representing a constrained kwarg."""

    examples: list[Example] | None = field(default=None)
    """A list of Example models."""
    external_docs: ExternalDocumentation | None = field(default=None)
    """A url pointing at external documentation for the given parameter."""
    content_encoding: str | None = field(default=None)
    """The content encoding of the value.

    Applicable on to string values. See OpenAPI 3.1 for details.
    """
    title: str | None = field(default=None)
    """String value used in the title section of the OpenAPI schema for the given parameter."""
    description: str | None = field(default=None)
    """String value used in the description section of the OpenAPI schema for the given parameter."""
    const: bool | None = field(default=None)
    """A boolean flag dictating whether this parameter is a constant.

    If True, the OpenAPI const field is populated with the default value. Only documented in the OpenAPI
    schema, not validated. Use :data:`typing.Literal` to validate the value.
    """
    gt: float | None = field(default=None)
    """Constrict value to be greater than a given float or int.

    Equivalent to exclusiveMinimum in the OpenAPI specification.
    """
    ge: float | None = field(default=None)
    """Constrict value to be greater or equal to a given float or int.

    Equivalent to minimum in the OpenAPI specification.
    """
    lt: float | None = field(default=None)
    """Constrict value to be less than a given float or int.

    Equivalent to exclusiveMaximum in the OpenAPI specification.
    """
    le: float | None = field(default=None)
    """Constrict value to be less or equal to a given float or int.

    Equivalent to maximum in the OpenAPI specification.
    """
    multiple_of: float | None = field(default=None)
    """Constrict value to a multiple of a given float or int.

    Equivalent to multipleOf in the OpenAPI specification.
    """
    min_items: int | None = field(default=None)
    """Constrict a set or a list to have a minimum number of items.

    Equivalent to minItems in the OpenAPI specification.
    """
    max_items: int | None = field(default=None)
    """Constrict a set or a list to have a maximum number of items.

    Equivalent to maxItems in the OpenAPI specification.
    """
    min_length: int | None = field(default=None)
    """Constrict a string or bytes value to have a minimum length.

    Equivalent to minLength in the OpenAPI specification.
    """
    max_length: int | None = field(default=None)
    """Constrict a string or bytes value to have a maximum length.

    Equivalent to maxLength in the OpenAPI specification.
    """
    pattern: str | None = field(default=None)
    """A string representing a regex against which the given string will be matched.

    Equivalent to pattern in the OpenAPI specification.
    """
    lower_case: bool | None = field(default=None)
    """Whether a string value is expected to be lower case.

    Only documented in the OpenAPI schema, not validated. Use ``pattern`` to validate the value.
    """
    upper_case: bool | None = field(default=None)
    """Whether a string value is expected to be upper case.

    Only documented in the OpenAPI schema, not validated. Use ``pattern`` to validate the value.
    """
    format: str | None = field(default=None)
    """The format of a string value.

    Only documented in the OpenAPI schema, not validated. Use a type such as :class:`datetime.date` to validate
    the value.
    """
    enum: Sequence[Any] | None = field(default=None)
    """A sequence of the expected values.

    Only documented in the OpenAPI schema, not validated. Use :data:`typing.Literal` or an
    :class:`~enum.Enum` to validate the value.
    """
    read_only: bool | None = field(default=None)
    """A boolean flag dictating whether this parameter is read only."""
    schema_extra: dict[str, Any] | None = field(default=None)
    """Extensions to the generated schema.

    If set, will overwrite the matching fields in the generated schema.

    .. versionadded:: 2.8.0
    """
    schema_component_key: str | None = None
    """
    Use as the key for the reference when creating a component for this type

    .. versionadded:: 2.12.0
    """
    include_in_schema: bool = True
    """
    A boolean flag dictating whether this parameter should be included in the schema.

    .. versionadded:: 2.17.0
    """

    @property
    def is_constrained(self) -> bool:
        """Return True if any of the constraints are set."""
        return any(
            attr is not None
            for attr in (
                self.gt,
                self.ge,
                self.lt,
                self.le,
                self.multiple_of,
                self.min_items,
                self.max_items,
                self.min_length,
                self.max_length,
                self.pattern,
                self.const,
                self.lower_case,
                self.upper_case,
            )
        )

    @cached_property
    def _msgspec_meta(self) -> Meta:
        """Create the msgspec ``Meta`` holding the constraints and documentation of ``kwarg_definition``"""
        # performance: building a corresponding 'Meta' is expensive, and many
        # definitions result in the exact equal meta, e.g. plain 'FromQuery[...]'
        meta_kwargs: dict[str, Any] = {"extra": {}}

        values = simple_asdict(self, exclude_empty=True)
        if min_items := values.pop("min_items", None):
            meta_kwargs["min_length"] = min_items
        if max_items := values.pop("max_items", None):
            meta_kwargs["max_length"] = max_items

        for k, v in values.items():
            if hasattr(Meta, k) and v is not None:
                meta_kwargs[k] = v
            else:
                meta_kwargs["extra"][k] = v

        return Meta(**meta_kwargs)

    def __getstate__(self) -> object:
        # not safe for deepcopy or pickle, so remove it here
        self.__dict__.pop("_msgspec_meta", None)
        return super().__getstate__()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Store the inherited ``__repr__`` on the subclass itself, so that ``@dataclass``
        on the subclass keeps it instead of generating one.
        """
        super().__init_subclass__(**kwargs)
        setattr(cls, "__repr__", cls.__repr__)

    @recursive_repr()
    def __repr__(self) -> str:
        return repr_without_defaults(self)


@dataclass(frozen=True)
class ParameterKwarg(KwargDefinition, ParameterMarker):
    """Data container representing a parameter."""

    param_type: ClassVar[ParamType]
    """Type of the parameter"""

    name: str | None = None
    """
    Name of the parameter. If 'None', and used in a function annotation, the name
    will be inferred from the annotated parameter's name.
    """
    annotation: Any = field(default=Empty)
    """The field value - `Empty` by default."""
    required: bool | None = field(default=None)
    """A boolean flag dictating whether this parameter is required.

    If set to False, a function parameter receiving it must declare a default, which it receives when the
    parameter is missing from the request. Defaults to True.
    """
    documentation_only: bool = False
    """A boolean flag dictating whether the constraints are only documented in the OpenAPI schema, without being
    applied to the value of the request.

    .. versionadded:: 3.0
    """

    def __hash__(self) -> int:  # pragma: no cover
        """Hash the dataclass in a safe way.

        Returns:
            A hash
        """
        return sum(hash(v) for v in asdict(self).values() if isinstance(v, Hashable))


class QueryParameter(ParameterKwarg):
    """Describes a query parameter.

    In the OpenAPI, this maps to a parameter ``in: query``.
    """

    param_type = ParamType.QUERY


class HeaderParameter(ParameterKwarg):
    """Describes a header parameter.

    In the OpenAPI, this maps to a parameter ``in: header``.
    """

    param_type = ParamType.HEADER


class CookieParameter(ParameterKwarg):
    """Describes a cookie parameter.

    In the OpenAPI, this maps to a parameter ``in: cookie``.
    """

    param_type = ParamType.COOKIE


class PathParameter(ParameterKwarg):
    """Describes a path parameter.

    In the OpenAPI, this maps to a parameter ``in: path``.
    """

    param_type = ParamType.PATH


FromQuery: TypeAlias = Annotated[T, QueryParameter()]
"""Declare a query parameter"""

FromHeader: TypeAlias = Annotated[T, HeaderParameter()]
"""Declare a header parameter"""

FromCookie: TypeAlias = Annotated[T, CookieParameter()]
"""Declare a cookie parameter"""

FromPath: TypeAlias = Annotated[T, PathParameter()]
"""Declare a path parameter"""


@dataclass(frozen=True)
class BodyKwarg(KwargDefinition, ParameterMarker):
    """Data container representing a request body."""

    media_type: str | RequestEncodingType = field(default=RequestEncodingType.JSON)
    """Media-Type of the body."""

    multipart_form_part_limit: int | None = field(default=None)
    """The maximal number of allowed parts in a multipart/formdata request. This limit is intended to protect from DoS attacks."""

    def __hash__(self) -> int:  # pragma: no cover
        """Hash the dataclass in a safe way.

        Returns:
            A hash
        """
        return sum(hash(v) for v in asdict(self).values() if isinstance(v, Hashable))


JSONBody: TypeAlias = Annotated[T, BodyKwarg(media_type=RequestEncodingType.JSON)]
"""Declare a 'application/json request body"""

MsgPackBody: TypeAlias = Annotated[T, BodyKwarg(media_type=RequestEncodingType.MESSAGEPACK)]
"""Declare a 'application/vnd.msgpack' request body"""

MultipartBody: TypeAlias = Annotated[T, BodyKwarg(media_type=RequestEncodingType.MULTI_PART)]
"""Declare a 'multipart/form-data' request body"""

URLEncodedBody: TypeAlias = Annotated[T, BodyKwarg(media_type=RequestEncodingType.URL_ENCODED)]
"""Declare a 'application/x-www-form-urlencoded' request body"""

RequestBody: TypeAlias = Annotated[T, BodyKwarg()]
"""Declare a request body of the default media type, 'application/json'

.. versionadded:: 2.25.0
"""

RawBody = NewType("RawBody", bytes)
"""The raw request body, for the ``body`` parameter

.. versionadded:: 2.25.0
"""

QueryParams = NewType("QueryParams", MultiDict[Any])
"""All query parameters of the request, for the ``query`` parameter

.. versionadded:: 2.25.0

.. deprecated:: 3.0
    Use the connection's ``query_params``
"""

RequestCookies = NewType("RequestCookies", dict[str, str])
"""All cookies of the request, for the ``cookies`` parameter

.. versionadded:: 2.25.0

.. deprecated:: 3.0
    Use the connection's ``cookies``
"""


def Body(
    *,
    const: bool | None = None,
    content_encoding: str | None = None,
    description: str | None = None,
    examples: list[Example] | None = None,
    external_docs: ExternalDocumentation | None = None,
    ge: float | None = None,
    gt: float | None = None,
    le: float | None = None,
    lt: float | None = None,
    max_items: int | None = None,
    max_length: int | None = None,
    media_type: str | RequestEncodingType = RequestEncodingType.JSON,
    min_items: int | None = None,
    min_length: int | None = None,
    multipart_form_part_limit: int | None = None,
    multiple_of: float | None = None,
    pattern: str | None = None,
    title: str | None = None,
    schema_extra: dict[str, Any] | None = None,
    schema_component_key: str | None = None,
) -> Any:
    """Create an extended request body kwarg definition.

    Args:
        const: A boolean flag dictating whether this parameter is a constant. If True, the OpenAPI const field
            is populated with the default value. Only documented in the OpenAPI schema, not validated.
            Use :data:`typing.Literal` to validate the value.
        content_encoding: The content encoding of the value. Applicable on to string values.
            See OpenAPI 3.1 for details.
        description: String value used in the description section of the OpenAPI schema for the given parameter.
        examples: A list of Example models.
        external_docs: A url pointing at external documentation for the given parameter.
        ge: Constrict value to be greater or equal to a given float or int.
            Equivalent to minimum in the OpenAPI specification.
        gt: Constrict value to be greater than a given float or int.
            Equivalent to exclusiveMinimum in the OpenAPI specification.
        le: Constrict value to be less or equal to a given float or int.
            Equivalent to maximum in the OpenAPI specification.
        lt: Constrict value to be less than a given float or int.
            Equivalent to exclusiveMaximum in the OpenAPI specification.
        max_items: Constrict a set or a list to have a maximum number of items.
            Equivalent to maxItems in the OpenAPI specification.
        max_length: Constrict a string or bytes value to have a maximum length.
            Equivalent to maxLength in the OpenAPI specification.
        media_type: Defaults to RequestEncodingType.JSON.
        min_items: Constrict a set or a list to have a minimum number of items.
            Equivalent to minItems in the OpenAPI specification.
        min_length: Constrict a string or bytes value to have a minimum length.
            Equivalent to minLength in the OpenAPI specification.
        multipart_form_part_limit: The maximal number of allowed parts in a multipart/formdata request.
            This limit is intended to protect from DoS attacks.
        multiple_of: Constrict value to a multiple of a given float or int.
            Equivalent to multipleOf in the OpenAPI specification.
        pattern: A string representing a regex against which the given string will be matched.
            Equivalent to pattern in the OpenAPI specification.
        title: String value used in the title section of the OpenAPI schema for the given parameter.
        schema_extra: Extensions to the generated schema. If set, will overwrite the matching fields in the generated
            schema.

            .. versionadded:: 2.8.0
        schema_component_key: Use this as the key for the reference when creating a component for this type

            .. versionadded:: 2.12.0
    """
    return BodyKwarg(
        media_type=media_type,
        examples=examples,
        external_docs=external_docs,
        content_encoding=content_encoding,
        title=title,
        description=description,
        const=const,
        gt=gt,
        ge=ge,
        lt=lt,
        le=le,
        multiple_of=multiple_of,
        min_items=min_items,
        max_items=max_items,
        min_length=min_length,
        max_length=max_length,
        pattern=pattern,
        multipart_form_part_limit=multipart_form_part_limit,
        schema_extra=schema_extra,
        schema_component_key=schema_component_key,
    )


class SkipValidationMarker(ParameterMarker):
    """Indicate that a type annotated with this as metadata should be
    treated as 'Any'
    """


SkipValidation: TypeAlias = Annotated[T, SkipValidationMarker()]
"""Exclude 'T' from validation, effectively treating it as 'Any'"""
