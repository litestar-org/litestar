from __future__ import annotations

from typing import TYPE_CHECKING, Any

from litestar.constants import (
    HTTP_RESPONSE_BODY,
    HTTP_RESPONSE_START,
)
from litestar.data_extractors import (
    ConnectionDataExtractor,
    RequestExtractorField,
    ResponseDataExtractor,
    ResponseExtractorField,
)
from litestar.enums import ScopeType
from litestar.exceptions import HTTPException
from litestar.middleware._utils import build_exclude_bypass
from litestar.middleware.base import ASGIMiddleware
from litestar.serialization import encode_json
from litestar.status_codes import HTTP_500_INTERNAL_SERVER_ERROR
from litestar.utils.empty import value_or_default
from litestar.utils.scope import get_serializer_from_scope
from litestar.utils.scope.state import ScopeState

__all__ = ("LoggingMiddleware",)


if TYPE_CHECKING:
    import logging
    from collections.abc import Callable, Iterable, Sequence

    from litestar.connection import Request
    from litestar.types import (
        ASGIApp,
        Logger,
        Message,
        Receive,
        Scope,
        Send,
        Serializer,
    )


class LoggingMiddleware(ASGIMiddleware):
    """Logging middleware."""

    scopes = (ScopeType.HTTP,)

    def __init__(
        self,
        logger: logging.Logger | Logger | str | Callable[[], Logger],
        *,
        exclude: str | list[str] | None = None,
        exclude_path_pattern: str | list[str] | None = None,
        exclude_opt_key: str | None = None,
        include_compressed_body: bool = False,
        request_cookies_to_obfuscate: Iterable[str] = ("session",),
        request_headers_to_obfuscate: Iterable[str] = ("Authorization", "X-API-KEY"),
        response_cookies_to_obfuscate: Iterable[str] = ("session",),
        response_headers_to_obfuscate: Iterable[str] = ("Authorization", "X-API-KEY"),
        request_log_message: str = "HTTP Request",
        response_log_message: str = "HTTP Response",
        request_log_fields: Sequence[RequestExtractorField] = (
            "path",
            "method",
            "content_type",
            "query",
            "path_params",
        ),
        response_log_fields: Sequence[ResponseExtractorField] = ("status_code",),
        parse_body: bool = False,
        parse_query: bool = True,
        log_structured: bool = False,
    ) -> None:
        """Initialize ``LoggingMiddleware``.

        Args:
            logger: The logger to use, its name, or a callable returning it.
            exclude: A pattern or list of patterns to skip in the logging middleware, matched against the request path.
            exclude_path_pattern: A pattern or list of patterns to skip in the logging middleware, matched against the
                handler path at startup. See :attr:`~litestar.middleware.ASGIMiddleware.exclude_path_pattern`.
            exclude_opt_key: An identifier to use on routes to disable logging for a particular route.
            include_compressed_body: Whether to log the body of a compressed response.
            request_cookies_to_obfuscate: Request cookies whose values are obfuscated. Replaces the default,
                ``session``.
            request_headers_to_obfuscate: Request headers whose values are obfuscated. Replaces the default,
                ``Authorization`` and ``X-API-KEY``.
            response_cookies_to_obfuscate: Response cookies whose values are obfuscated. Replaces the default,
                ``session``.
            response_headers_to_obfuscate: Response headers whose values are obfuscated. Replaces the default,
                ``Authorization`` and ``X-API-KEY``.
            request_log_message: The message of the request log entry.
            response_log_message: The message of the response log entry.
            request_log_fields: The values of the request to log. If empty, requests are not logged. See
                :data:`~litestar.data_extractors.RequestExtractorField`.
            response_log_fields: The values of the response to log. If empty, responses are not logged. See
                :data:`~litestar.data_extractors.ResponseExtractorField`.
            parse_body: Whether to log the parsed request body instead of the raw body.
            parse_query: Whether to log the parsed query parameters instead of the raw query string.
            log_structured: Whether to pass the values to the logger as keyword arguments instead of formatting them
                into the message. Requires a logger that supports this, such as one from structlog.
        """
        self.exclude_opt_key = exclude_opt_key
        self.exclude_path_pattern = (
            tuple(exclude_path_pattern) if isinstance(exclude_path_pattern, list) else exclude_path_pattern
        )
        self.should_bypass_for_scope = build_exclude_bypass(
            exclude, middleware_cls=type(self), also=self.should_bypass_for_scope
        )
        self.include_compressed_body = include_compressed_body
        self.request_cookies_to_obfuscate = frozenset(request_cookies_to_obfuscate)
        self.request_headers_to_obfuscate = frozenset(request_headers_to_obfuscate)
        self.response_cookies_to_obfuscate = frozenset(response_cookies_to_obfuscate)
        self.response_headers_to_obfuscate = frozenset(response_headers_to_obfuscate)
        self.request_log_message = request_log_message
        self.response_log_message = response_log_message
        self.request_log_fields = request_log_fields
        self._request_log_fields_set = frozenset(request_log_fields)
        self.response_log_fields = response_log_fields
        self.log_structured = log_structured

        if isinstance(logger, str):
            import logging

            self.logger: Logger | logging.Logger = logging.getLogger(logger)
        elif callable(logger):
            self.logger = logger()
        else:
            self.logger = logger

        self.request_extractor = ConnectionDataExtractor(
            extract_body="body" in self.request_log_fields,
            extract_client="client" in self.request_log_fields,
            extract_content_type="content_type" in self.request_log_fields,
            extract_cookies="cookies" in self.request_log_fields,
            extract_headers="headers" in self.request_log_fields,
            extract_method="method" in self.request_log_fields,
            extract_path="path" in self.request_log_fields,
            extract_path_params="path_params" in self.request_log_fields,
            extract_query="query" in self.request_log_fields,
            extract_scheme="scheme" in self.request_log_fields,
            obfuscate_cookies=self.request_cookies_to_obfuscate,
            obfuscate_headers=self.request_headers_to_obfuscate,
            parse_body=parse_body,
            parse_query=parse_query,
            skip_parse_malformed_body=True,
        )
        self.response_extractor = ResponseDataExtractor(
            extract_body="body" in self.response_log_fields,
            extract_headers="headers" in self.response_log_fields,
            extract_status_code="status_code" in self.response_log_fields,
            obfuscate_cookies=self.response_cookies_to_obfuscate,
            obfuscate_headers=self.response_headers_to_obfuscate,
        )

    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        if self.response_log_fields:
            send = self.create_send_wrapper(scope=scope, send=send)

        if self.request_log_fields:
            await self.log_request(scope=scope, receive=receive)

        try:
            await next_app(scope, receive, send)
        except HTTPException as exc:
            # Log response with the correct status code from the exception
            if self.response_log_fields:
                scope_state = ScopeState.from_scope(scope)
                scope_state.log_context[HTTP_RESPONSE_START] = {"status": exc.status_code}
                self.log_response(scope=scope)
            raise
        except Exception:
            # Log response with 500 status for unhandled exceptions
            if self.response_log_fields:
                scope_state = ScopeState.from_scope(scope)
                scope_state.log_context[HTTP_RESPONSE_START] = {"status": HTTP_500_INTERNAL_SERVER_ERROR}
                self.log_response(scope=scope)
            raise

    async def log_request(self, scope: Scope, receive: Receive) -> None:
        """Extract request data and log the message.

        Args:
            scope: The ASGI connection scope.
            receive: ASGI receive callable

        Returns:
            None
        """
        extracted_data = await self.extract_request_data(request=scope["litestar_app"].request_class(scope, receive))
        self.log_message(values=extracted_data)

    def log_response(self, scope: Scope) -> None:
        """Extract the response data and log the message.

        Args:
            scope: The ASGI connection scope.

        Returns:
            None
        """
        extracted_data = self.extract_response_data(scope=scope)
        self.log_message(values=extracted_data)

    def log_message(self, values: dict[str, Any]) -> None:
        """Log a message.

        Args:
            values: Extract values to log.

        Returns:
            None
        """
        message = values.pop("message")
        if self.log_structured:
            self.logger.info(message, **values)
        else:
            extra_str = ", ".join(f"{k}={v}" for k, v in values.items())
            self.logger.info(f"{message}: {extra_str}")  # noqa: G004

    def _serialize_value(self, serializer: Serializer | None, value: Any) -> Any:
        if not self.log_structured and isinstance(value, (dict, list, tuple, set)):
            value = encode_json(value, serializer)
        return value.decode("utf-8", errors="backslashreplace") if isinstance(value, bytes) else value

    async def extract_request_data(self, request: Request) -> dict[str, Any]:
        """Create a dictionary of values for the message.

        Args:
            request: A :class:`Request <litestar.connection.Request>` instance.

        Returns:
            An dict.
        """

        data: dict[str, Any] = {"message": self.request_log_message}
        serializer = get_serializer_from_scope(request.scope)

        extracted_data = await self.request_extractor.extract(connection=request, fields=self._request_log_fields_set)

        for key in self.request_log_fields:
            data[key] = self._serialize_value(serializer, extracted_data.get(key))
        return data

    def extract_response_data(self, scope: Scope) -> dict[str, Any]:
        """Extract data from the response.

        Args:
            scope: The ASGI connection scope.

        Returns:
            An dict.
        """
        data: dict[str, Any] = {"message": self.response_log_message}
        serializer = get_serializer_from_scope(scope)
        connection_state = ScopeState.from_scope(scope)
        extracted_data = self.response_extractor(
            messages=(
                # NOTE: we don't pop the start message from the logging context in case
                #   there are multiple body messages to be logged
                connection_state.log_context[HTTP_RESPONSE_START],
                connection_state.log_context.pop(HTTP_RESPONSE_BODY),
            ),
        )
        response_body_compressed = value_or_default(connection_state.response_compressed, False)
        for key in self.response_log_fields:
            value: Any
            value = extracted_data.get(key)
            if key == "body" and response_body_compressed:
                if self.include_compressed_body:
                    data[key] = value
                continue
            data[key] = self._serialize_value(serializer, value)
        return data

    def create_send_wrapper(self, scope: Scope, send: Send) -> Send:
        """Create a ``send`` wrapper, which handles logging response data.

        Args:
            scope: The ASGI connection scope.
            send: The ASGI send function.

        Returns:
            An ASGI send function.
        """
        connection_state = ScopeState.from_scope(scope)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == HTTP_RESPONSE_START:
                connection_state.log_context[HTTP_RESPONSE_START] = message
            elif message["type"] == HTTP_RESPONSE_BODY:
                connection_state.log_context[HTTP_RESPONSE_BODY] = message
                self.log_response(scope=scope)

                if not message.get("more_body"):
                    connection_state.log_context.clear()

            await send(message)

        return send_wrapper
