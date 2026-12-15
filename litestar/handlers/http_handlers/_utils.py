from __future__ import annotations

from functools import lru_cache
from inspect import isawaitable
from typing import TYPE_CHECKING, Any, cast

from litestar.datastructures import UploadFile
from litestar.enums import HttpMethod, RequestEncodingType
from litestar.exceptions import ClientException, HTTPException, ValidationException
from litestar.response import Response
from litestar.status_codes import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_204_NO_CONTENT,
    HTTP_415_UNSUPPORTED_MEDIA_TYPE,
)
from litestar.types.builtin_types import NoneType

if TYPE_CHECKING:
    from collections.abc import Sequence

    from litestar.background_tasks import BackgroundTask, BackgroundTasks
    from litestar.connection import Request
    from litestar.datastructures import Cookie, ResponseHeader
    from litestar.types import AfterRequestHookHandler, ASGIApp, AsyncAnyCallable, Method, TypeEncodersMap
    from litestar.types.asgi_types import HttpMethodName
    from litestar.typing import FieldDefinition

__all__ = (
    "create_data_handler",
    "create_generic_asgi_response_handler",
    "create_response_handler",
    "get_default_status_code",
    "is_empty_response_annotation",
    "normalize_headers",
    "normalize_http_method",
    "validate_content_type",
)

_MEDIA_TYPE_ALIASES: dict[str, frozenset[str]] = {
    RequestEncodingType.MESSAGEPACK: frozenset(
        {RequestEncodingType.MESSAGEPACK, "application/msgpack", "application/x-msgpack"}
    ),
}


def create_data_handler(
    after_request: AfterRequestHookHandler | None,
    background: BackgroundTask | BackgroundTasks | None,
    cookies: frozenset[Cookie],
    headers: frozenset[ResponseHeader],
    media_type: str,
    response_class: type[Response],
    status_code: int,
    type_encoders: TypeEncodersMap | None,
) -> AsyncAnyCallable:
    """Create a handler function for arbitrary data.

    Args:
        after_request: An after request handler.
        background: A background task or background tasks.
        cookies: A set of pre-defined cookies.
        headers: A set of response headers.
        media_type: The response media type.
        response_class: The response class to use.
        status_code: The response status code.
        type_encoders: A mapping of types to encoder functions.

    Returns:
        A handler function.

    """

    async def handler(
        data: Any,
        request: Request[Any, Any, Any],
        **kwargs: Any,
    ) -> ASGIApp:
        if isawaitable(data):
            data = await data

        response = response_class(
            background=background,
            content=data,
            media_type=media_type,
            status_code=status_code,
            type_encoders=type_encoders,
        )

        if after_request:
            response = await after_request(response)  # type: ignore[arg-type,misc]

        return response.to_asgi_response(request=request, headers=normalize_headers(headers), cookies=cookies)  # pyright: ignore[reportFunctionMemberAccess]

    return handler


def create_generic_asgi_response_handler(after_request: AfterRequestHookHandler | None) -> AsyncAnyCallable:
    """Create a handler function for Responses.

    Args:
        after_request: An after request handler.

    Returns:
        A handler function.
    """

    async def handler(data: ASGIApp, **kwargs: Any) -> ASGIApp:
        return await after_request(data) if after_request else data  # type: ignore[arg-type, misc, no-any-return]

    return handler


@lru_cache(1024)
def normalize_headers(headers: frozenset[ResponseHeader]) -> dict[str, str]:
    """Given a dictionary of ResponseHeader, filter them and return a dictionary of values.

    Args:
        headers: A dictionary of :class:`ResponseHeader <litestar.datastructures.ResponseHeader>` values

    Returns:
        A string keyed dictionary of normalized values
    """
    return {
        header.name: cast("str", header.value)  # we know value to be a string at this point because we validate it
        # that it's not None when initializing a header with documentation_only=True
        for header in headers
        if not header.documentation_only
    }


def create_response_handler(
    after_request: AfterRequestHookHandler | None,
    background: BackgroundTask | BackgroundTasks | None,
    cookies: frozenset[Cookie],
    headers: frozenset[ResponseHeader],
    media_type: str,
    status_code: int,
    type_encoders: TypeEncodersMap | None,
) -> AsyncAnyCallable:
    """Create a handler function for Litestar Responses.

    Args:
        after_request: An after request handler.
        background: A background task or background tasks.
        cookies: A set of pre-defined cookies.
        headers: A set of response headers.
        media_type: The response media type.
        status_code: The response status code.
        type_encoders: A mapping of types to encoder functions.

    Returns:
        A handler function.
    """

    normalized_headers = normalize_headers(headers)
    cookie_list = list(cookies)

    async def handler(
        data: Response,
        request: Request,
        **kwargs: Any,  # kwargs is for return dto
    ) -> ASGIApp:
        response = await after_request(data) if after_request else data  # type:ignore[arg-type,misc]
        return response.to_asgi_response(  # type: ignore[no-any-return]
            background=background,
            cookies=cookie_list,
            headers=normalized_headers,
            media_type=media_type,
            request=request,
            status_code=status_code,
            type_encoders=type_encoders,
        )

    return handler


def normalize_http_method(http_methods: Method | Sequence[Method]) -> set[HttpMethodName]:
    """Normalize HTTP method(s) into a set of upper-case method names.

    Args:
        http_methods: A value for http method.

    Returns:
        A normalized set of http methods.
    """
    output: set[str] = set()

    if isinstance(http_methods, str):
        http_methods = [http_methods]
    for method in http_methods:
        method_name = method.value.upper() if isinstance(method, HttpMethod) else method.upper()
        if method_name not in HTTP_METHOD_NAMES:
            raise ValidationException(f"Invalid HTTP method: {method_name}")
        output.add(method_name)

    return cast("set[HttpMethodName]", output)


def get_default_status_code(http_methods: set[HttpMethodName]) -> int:
    """Return the default status code for a given set of HTTP methods.

    Args:
        http_methods: A set of method strings

    Returns:
        A status code
    """
    if HttpMethod.POST in http_methods:
        return HTTP_201_CREATED
    if HttpMethod.DELETE in http_methods:
        return HTTP_204_NO_CONTENT
    return HTTP_200_OK


def is_empty_response_annotation(return_annotation: FieldDefinition) -> bool:
    """Return whether the return annotation is an empty response.

    Args:
        return_annotation: A return annotation.

    Returns:
        Whether the return annotation is an empty response.
    """
    return return_annotation.is_subclass_of(NoneType) or (
        return_annotation.is_subclass_of(Response) and return_annotation.has_inner_subclass_of(NoneType)
    )


HTTP_METHOD_NAMES = {m.value for m in HttpMethod}


async def cleanup_temporary_files(form_data: dict[str, Any]) -> None:
    for v in form_data.values():
        if isinstance(v, UploadFile) and not v.file.closed:
            await v.close()


def validate_content_type(request: Request[Any, Any, Any], media_type: str | None) -> None:
    """Fail a request whose ``Content-Type`` is missing, or does not match ``media_type``, as :rfc:`10008` requires
    of ``QUERY`` requests.

    Args:
        request: The request.
        media_type: The media type the handler decodes the request content as, if it declares one.

    Raises:
        ClientException: If the request has no ``Content-Type``.
        HTTPException: With status ``415`` and an ``Accept-Query`` header, if the ``Content-Type`` does not match
            ``media_type``.
    """
    received = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if not received:
        raise ClientException(
            f"A {request.method} request must declare the media type of its content in 'Content-Type'"
        )
    if media_type is None:
        return
    expected = media_type.split(";", 1)[0].strip().lower()
    if received in _MEDIA_TYPE_ALIASES.get(expected, (expected,)):
        return
    if expected == RequestEncodingType.JSON and received.endswith("+json"):
        return
    raise HTTPException(
        status_code=HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail=f"Unsupported media type {received!r} for this {request.method} request, expected {media_type!r}",
        headers={"Accept-Query": expected},
    )
