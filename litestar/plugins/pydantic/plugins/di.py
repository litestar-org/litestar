from __future__ import annotations

from litestar.plugins.pydantic import PydanticPlugin
from litestar.utils.deprecation import warn_deprecation


class PydanticDIPlugin(PydanticPlugin):
    """A :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>`.

    .. deprecated:: 3.0
        Use :class:`PydanticPlugin <litestar.plugins.pydantic.PydanticPlugin>` instead.
    """

    def __init__(self) -> None:
        warn_deprecation(
            version="3.0",
            deprecated_name="PydanticDIPlugin",
            kind="class",
            removal_in="4.0",
            alternative="PydanticPlugin",
        )
        super().__init__()
