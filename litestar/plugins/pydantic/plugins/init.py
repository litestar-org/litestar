from __future__ import annotations

from functools import partial
from inspect import getattr_static
from typing import TYPE_CHECKING, Any

import pydantic

from litestar.plugins.pydantic import PydanticPlugin, _create_type_encoders
from litestar.plugins.pydantic.utils import is_pydantic_model_class
from litestar.utils.deprecation import warn_deprecation

if TYPE_CHECKING:
    from collections.abc import Callable

    from litestar.config.app import AppConfig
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

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        config = self._config
        if getattr_static(type(self), "encoders") is not getattr_static(PydanticInitPlugin, "encoders"):
            app_config.type_encoders = {
                **self.encoders(
                    exclude=config.exclude,
                    exclude_defaults=config.exclude_defaults,
                    exclude_none=config.exclude_none,
                    exclude_unset=config.exclude_unset,
                    include=config.include,
                    prefer_alias=config.by_alias,
                    round_trip=config.round_trip,
                ),
                **(app_config.type_encoders or {}),
            }
        if getattr_static(type(self), "decoders") is not getattr_static(PydanticInitPlugin, "decoders"):
            app_config.type_decoders = [
                *self.decoders(validate_strict=config.validate_strict),
                *(app_config.type_decoders or ()),
            ]
        return super().on_app_init(app_config)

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
