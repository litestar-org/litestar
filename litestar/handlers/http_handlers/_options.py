from __future__ import annotations

from inspect import Signature
from typing import TYPE_CHECKING

from litestar.enums import HttpMethod, MediaType
from litestar.handlers import HTTPRouteHandler
from litestar.response import Response
from litestar.status_codes import HTTP_204_NO_CONTENT
from litestar.utils.signature import ParsedSignature

if TYPE_CHECKING:
    from collections.abc import Iterable

    from litestar.router import Router
    from litestar.types import Method

# the signature is the same for every OPTIONS handler, so skip resolving the closure's type hints for each route
_OPTIONS_HANDLER_SIGNATURE = ParsedSignature.from_signature(Signature(), {"return": Response})


def create_options_handler(path: str, allow_methods: Iterable[Method], root: Router) -> HTTPRouteHandler:
    """Args:
        path: The route path

    Returns:
        An HTTP route handler for OPTIONS requests.
    """

    def options_handler() -> Response:
        """Handler function for OPTIONS requests.

        Returns:
            Response
        """
        return Response(
            content=None,
            status_code=HTTP_204_NO_CONTENT,
            headers={"Allow": ", ".join(sorted(allow_methods))},
            media_type=MediaType.TEXT,
        )

    # merging prepends the root's path, which 'path' already starts with
    handler = HTTPRouteHandler(
        path=path, http_method=[HttpMethod.OPTIONS], include_in_schema=False, sync_to_thread=False, fn=options_handler
    ).merge(root, changes={"path": path})
    handler._parsed_fn_signature = _OPTIONS_HANDLER_SIGNATURE
    return handler
