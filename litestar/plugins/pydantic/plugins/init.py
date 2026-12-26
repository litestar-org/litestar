from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

import pydantic

from litestar.plugins.pydantic import PydanticPlugin, _create_type_encoders
from litestar.plugins.pydantic.utils import is_pydantic_model_class
from litestar.utils.deprecation import warn_deprecation

if TYPE_CHECKING:
    from collections.abc import Callable

    from litestar.plugins.pydantic.types import PydanticV2FieldsListType


class PydanticInitPlugin(PydanticPlugin):
    """A :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>`.

    .. deprecated:: 3.0
        Use :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>` instead.
    """

    def __init__(
        self,
        exclude: PydanticV2FieldsListType | None = None,
        exclude_defaults: bool = False,
        exclude_none: bool = False,
        exclude_unset: bool = False,
        include: PydanticV2FieldsListType | None = None,
        prefer_alias: bool = False,
        validate_strict: bool = False,
        round_trip: bool = False,
    ) -> None:
        warn_deprecation(
            version="3.0",
            deprecated_name="PydanticInitPlugin",
            kind="class",
            removal_in="4.0",
            alternative="PydanticPlugin",
        )
        super().__init__(
            exclude=exclude,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            exclude_unset=exclude_unset,
            include=include,
            prefer_alias=prefer_alias,
            validate_strict=validate_strict,
            round_trip=round_trip,
        )

    @classmethod
    def encoders(
        cls,
        exclude: PydanticV2FieldsListType | None = None,
        exclude_defaults: bool = False,
        exclude_none: bool = False,
        exclude_unset: bool = False,
        include: PydanticV2FieldsListType | None = None,
        prefer_alias: bool = False,
        round_trip: bool = False,
    ) -> dict[Any, Callable[[Any], Any]]:
        plugin = PydanticPlugin(
            exclude=exclude,
            exclude_defaults=exclude_defaults,
            exclude_none=exclude_none,
            exclude_unset=exclude_unset,
            include=include,
            prefer_alias=prefer_alias,
            round_trip=round_trip,
        )
        return {**_create_type_encoders(), pydantic.BaseModel: partial(plugin.encode, config=None)}

    @classmethod
    def decoders(cls, validate_strict: bool = False) -> list[tuple[Callable[[Any], bool], Callable[[Any, Any], Any]]]:
        return [(is_pydantic_model_class, partial(PydanticPlugin(validate_strict=validate_strict).decode, config=None))]
