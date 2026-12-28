from __future__ import annotations

import binascii
import contextlib
import time
from base64 import b64decode, b64encode
from dataclasses import dataclass, field, fields
from os import urandom
from typing import TYPE_CHECKING, Any, Final, Literal

from litestar.datastructures import MutableScopeHeaders
from litestar.datastructures.cookie import Cookie
from litestar.enums import ScopeType
from litestar.exceptions import (
    ImproperlyConfiguredException,
    LitestarException,
    MissingDependencyException,
)
from litestar.serialization import decode_json, encode_json
from litestar.types import Empty, Scopes
from litestar.utils.dataclass import extract_dataclass_items

from .base import ONE_DAY_IN_SECONDS, BaseBackendConfig, BaseSessionBackend

__all__ = ("ClientSideSessionBackend", "CookieBackendConfig")


try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError as e:
    raise MissingDependencyException("cryptography") from e

if TYPE_CHECKING:
    from collections.abc import Mapping

    from litestar.connection import ASGIConnection
    from litestar.types import Message, Scope, ScopeSession

NONCE_SIZE = 12
MAX_COOKIE_SIZE: Final = 4096
"""The size of a cookie, including its name and attributes, that :rfc:`6265` requires browsers to support."""
AAD = b"additional_authenticated_data="
SET_COOKIE_INCLUDE = {f.name for f in fields(Cookie) if f.name not in {"key", "secret"}}
CLEAR_COOKIE_INCLUDE = {f.name for f in fields(Cookie) if f.name not in {"key", "secret", "max_age"}}


class ClientSideSessionBackend(BaseSessionBackend["CookieBackendConfig"]):
    """Cookie backend for SessionMiddleware."""

    __slots__ = (
        "_clear_cookie_params",
        "_set_cookie_params",
        "aesgcm",
    )

    def __init__(self, config: CookieBackendConfig) -> None:
        """Initialize ``ClientSideSessionBackend``.

        Args:
            config: SessionCookieConfig instance.
        """
        super().__init__(config)
        self.aesgcm = AESGCM(config.secret)
        self._set_cookie_params: Final[Mapping[str, Any]] = dict(
            extract_dataclass_items(config, exclude_none=True, include=SET_COOKIE_INCLUDE)
        )
        self._clear_cookie_params: Final[Mapping[str, Any]] = dict(
            extract_dataclass_items(config, exclude_none=True, include=CLEAR_COOKIE_INCLUDE)
        )

    def dump_data(self, data: Any, scope: Scope | None = None) -> bytes:
        """Given serializable data, including pydantic models and numpy types, dump it into a bytes string, encrypt
        and encode it.

        Args:
            data: Data to serialize, encrypt and encode.
            scope: The ASGI connection scope.

        Returns:
            A base64 encoded bytes string, encrypted using AES-GCM.
        """
        serialized = self.serialize_data(data, scope)
        associated_data = encode_json({"expires_at": round(time.time()) + self.config.max_age})
        nonce = urandom(NONCE_SIZE)
        encrypted = self.aesgcm.encrypt(nonce, serialized, associated_data=associated_data)
        return b64encode(nonce + encrypted + AAD + associated_data)

    def load_data(self, data: bytes) -> dict[str, Any]:
        """Decode the value of a session cookie into the session object.

        Args:
            data: The value of the request's session cookie.

        Returns:
            A deserialized session value.
        """
        decoded = b64decode(data)
        nonce = decoded[:NONCE_SIZE]
        aad_starts_from = decoded.find(AAD)
        associated_data = decoded[aad_starts_from:].replace(AAD, b"") if aad_starts_from != -1 else None
        if associated_data and decode_json(value=associated_data)["expires_at"] > round(time.time()):
            encrypted_session = decoded[NONCE_SIZE:aad_starts_from]
            decrypted = self.aesgcm.decrypt(nonce, encrypted_session, associated_data=associated_data)
            return self.deserialize_data(decrypted)
        return {}

    async def store_in_message(self, scope_session: ScopeSession, message: Message, connection: ASGIConnection) -> None:
        """Store data from ``scope_session`` in ``Message`` in the form of a cookie. If the session is empty, the
        cookie will be cleared by setting its value to ``"null"``, as will any ``<key>-<n>`` cookie sent by the
        client.

        Args:
            scope_session: Current session to store
            message: Outgoing send-message
            connection: Originating ASGIConnection containing the scope

        Raises:
            LitestarException: If the cookie, including its name and attributes, exceeds
                ``MAX_COOKIE_SIZE`` bytes.

        Returns:
            None
        """
        headers = MutableScopeHeaders.from_message(message)
        key = self.config.key

        if scope_session and scope_session is not Empty:
            data = self.dump_data(scope_session, scope=connection.scope)
            header = Cookie(value=data.decode("utf-8"), key=key, **self._set_cookie_params).to_header(header="")
            if len(header) > MAX_COOKIE_SIZE:
                raise LitestarException(
                    f"The {key!r} session cookie is {len(header)} bytes, over the {MAX_COOKIE_SIZE} bytes "
                    "browsers are required to support. Store less data in the session, or use server-side sessions "
                    "(ServerSideSessionConfig)."
                )
            headers.add("Set-Cookie", header)
            cookies_to_clear = []
        else:
            cookies_to_clear = [key] if key in connection.cookies else []

        prefix = f"{key}-"
        cookies_to_clear.extend(
            name for name in connection.cookies if name.startswith(prefix) and name[len(prefix) :].isdecimal()
        )
        for name in cookies_to_clear:
            headers.add(
                "Set-Cookie",
                Cookie(value="null", key=name, expires=0, **self._clear_cookie_params).to_header(header=""),
            )

    async def load_from_connection(self, connection: ASGIConnection) -> dict[str, Any]:
        """Load session data from a connection's session-cookies and return it as a dictionary.

        Args:
            connection: Originating ASGIConnection

        Returns:
            The session data
        """
        if (value := connection.cookies.get(self.config.key)) is not None:
            # If these exceptions occur, the session must remain empty so do nothing.
            with contextlib.suppress(InvalidTag, binascii.Error):
                return self.load_data(value.encode("utf-8"))
        return {}

    def get_session_id(self, connection: ASGIConnection) -> str | None:
        return None


@dataclass
class CookieBackendConfig(BaseBackendConfig[ClientSideSessionBackend]):
    """Configuration for [SessionMiddleware] middleware."""

    _backend_class = ClientSideSessionBackend

    secret: bytes
    """A secret key to use for generating an encryption key.

    Must have a length of 16 (128 bits), 24 (192 bits) or 32 (256 bits) characters.
    """
    key: str = field(default="session")
    """Key to use for the cookie inside the header, e.g. ``session=<data>`` where ``session`` is the cookie key and
    ``<data>`` is the session data.
    """
    max_age: int = field(default=ONE_DAY_IN_SECONDS * 14)
    """Maximal age of the cookie before its invalidated."""
    scopes: Scopes = field(default_factory=lambda: {ScopeType.HTTP, ScopeType.WEBSOCKET})
    """Scopes for the middleware - options are ``http`` and ``websocket`` with the default being both"""
    path: str = field(default="/")
    """Path fragment that must exist in the request url for the cookie to be valid.

    Defaults to ``'/'``.
    """
    domain: str | None = field(default=None)
    """Domain for which the cookie is valid."""
    secure: bool = field(default=False)
    """Https is required for the cookie."""
    httponly: bool = field(default=True)
    """Forbids javascript to access the cookie via 'Document.cookie'."""
    samesite: Literal["lax", "strict", "none"] = field(default="lax")
    """Controls whether or not a cookie is sent with cross-site requests.

    Defaults to ``lax``.
    """
    exclude: str | list[str] | None = field(default=None)
    """A pattern or list of patterns to skip in the session middleware, matched against the request path."""
    exclude_path_pattern: str | list[str] | None = field(default=None)
    """A pattern or list of patterns to skip in the session middleware, matched against the handler path at startup.

    See :attr:`~litestar.middleware.ASGIMiddleware.exclude_path_pattern`.
    """
    exclude_opt_key: str = field(default="skip_session")
    """An identifier to use on routes to disable the session middleware for a particular route."""

    def __post_init__(self) -> None:
        if len(self.key) < 1 or len(self.key) > 256:
            raise ImproperlyConfiguredException("key must be a string with a length between 1-256")
        if self.max_age < 1:
            raise ImproperlyConfiguredException("max_age must be greater than 0")
        if len(self.secret) not in {16, 24, 32}:
            raise ImproperlyConfiguredException("secret length must be 16 (128 bit), 24 (192 bit) or 32 (256 bit)")
