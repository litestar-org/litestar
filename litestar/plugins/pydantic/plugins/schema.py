from __future__ import annotations

import sys
import warnings
from typing import Any

from litestar.exceptions import LitestarWarning
from litestar.plugins.pydantic import PydanticPlugin
from litestar.utils.deprecation import warn_deprecation


class PydanticSchemaPlugin(PydanticPlugin):
    """A :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>`.

    .. deprecated:: 3.0
        Use :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>` instead.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for name in ("for_pydantic_model", "to_openapi_schema"):
            if name in cls.__dict__:
                warnings.warn(
                    f"{cls.__qualname__}.{name} is never called: PydanticSchemaPlugin no longer has this hook. "
                    "Override get_json_schemas_for_mode and return your own schemas instead",
                    category=LitestarWarning,
                    # the class statement: above the metaclasses, of which a protocol has one more since Python 3.12
                    stacklevel=4 if sys.version_info >= (3, 12) else 3,
                )

    def __init__(self, prefer_alias: bool = False) -> None:
        warn_deprecation(
            version="3.0",
            deprecated_name="PydanticSchemaPlugin",
            kind="class",
            removal_in="4.0",
            alternative="PydanticPlugin",
        )
        super().__init__(prefer_alias=prefer_alias)
