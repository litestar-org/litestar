import os
import secrets
import time
from base64 import b64decode, b64encode
from typing import Any
from unittest import mock

import pytest
from cryptography.exceptions import InvalidTag

from litestar import Request, get, post
from litestar.datastructures.headers import MutableScopeHeaders
from litestar.exceptions import ImproperlyConfiguredException, LitestarException
from litestar.middleware.session import SessionMiddleware
from litestar.middleware.session.client_side import (
    AAD,
    MAX_COOKIE_SIZE,
    ClientSideSessionBackend,
    CookieBackendConfig,
)
from litestar.serialization import encode_json
from litestar.testing import RequestFactory, create_test_client
from litestar.types.asgi_types import HTTPResponseStartEvent
from tests.helpers import RANDOM


@pytest.mark.parametrize(
    "secret, should_raise",
    [
        [RANDOM.randbytes(16), False],
        [RANDOM.randbytes(24), False],
        [RANDOM.randbytes(32), False],
        [RANDOM.randbytes(17), True],
        [RANDOM.randbytes(4), True],
        [RANDOM.randbytes(100), True],
        [b"", True],
    ],
)
def test_secret_validation(secret: bytes, should_raise: bool) -> None:
    if should_raise:
        with pytest.raises(ImproperlyConfiguredException):
            CookieBackendConfig(secret=secret)
    else:
        CookieBackendConfig(secret=secret)


@pytest.mark.parametrize(
    "key, should_raise",
    [
        ["", True],
        ["a", False],
        ["a" * 256, False],
        ["a" * 257, True],
    ],
)
def test_key_validation(key: str, should_raise: bool) -> None:
    if should_raise:
        with pytest.raises(ImproperlyConfiguredException):
            CookieBackendConfig(secret=os.urandom(16), key=key)
    else:
        CookieBackendConfig(secret=os.urandom(16), key=key)


@pytest.mark.parametrize(
    "max_age, should_raise",
    [
        [0, True],
        [-1, True],
        [1, False],
        [100, False],
    ],
)
def test_max_age_validation(max_age: int, should_raise: bool) -> None:
    if should_raise:
        with pytest.raises(ImproperlyConfiguredException):
            CookieBackendConfig(secret=os.urandom(16), key="a", max_age=max_age)
    else:
        CookieBackendConfig(secret=os.urandom(16), key="a", max_age=max_age)


def create_session(size: int = 16) -> dict[str, str]:
    return {"key": secrets.token_hex(size)}


@pytest.mark.parametrize("session", [create_session(), create_session(size=1000)])
def test_dump_and_load_data(session: dict, cookie_session_backend: ClientSideSessionBackend) -> None:
    ciphertext = cookie_session_backend.dump_data(session)
    assert isinstance(ciphertext, bytes)

    plain_text = cookie_session_backend.load_data(ciphertext)
    assert plain_text == session


@mock.patch("time.time", return_value=round(time.time()))
def test_load_data_should_return_empty_if_session_expired(
    time_mock: mock.MagicMock, cookie_session_backend: ClientSideSessionBackend
) -> None:
    """Should return empty dict if session is expired."""
    ciphertext = cookie_session_backend.dump_data(create_session())
    time_mock.return_value = round(time.time()) + cookie_session_backend.config.max_age + 1
    plaintext = cookie_session_backend.load_data(data=ciphertext)
    assert plaintext == {}


def test_set_session_cookie(cookie_session_backend_config: "CookieBackendConfig") -> None:
    @get(path="/test")
    def handler(request: Request) -> None:
        request.session.update(create_session())

    with create_test_client(
        route_handlers=[handler],
        middleware=[cookie_session_backend_config.middleware],
    ) as client:
        response = client.get("/test")

    assert list(response.cookies) == ["session"]


def test_session_cookie_over_limit_returns_500(cookie_session_backend_config: "CookieBackendConfig") -> None:
    @get(path="/test")
    def handler(request: Request) -> None:
        request.session.update(create_session(size=4096))

    with create_test_client(
        route_handlers=[handler],
        middleware=[cookie_session_backend_config.middleware],
    ) as client:
        response = client.get("/test")

    assert response.status_code == 500
    assert "set-cookie" not in response.headers


async def test_store_in_message_counts_cookie_attributes_towards_limit() -> None:
    session = {"payload": "x" * 2700}
    secret = os.urandom(16)
    message: HTTPResponseStartEvent = {"type": "http.response.start", "status": 200, "headers": []}

    backend = ClientSideSessionBackend(CookieBackendConfig(secret=secret))
    await backend.store_in_message(session, message, RequestFactory().get("/"))
    ((_, value),) = MutableScopeHeaders.from_message(message).headers
    assert len(value) <= MAX_COOKIE_SIZE

    backend = ClientSideSessionBackend(CookieBackendConfig(secret=secret, path="/" + "p" * 400))
    with pytest.raises(LitestarException, match="use server-side sessions"):
        await backend.store_in_message(session, message, RequestFactory().get("/"))


@pytest.mark.parametrize("session", [create_session(), {}])
async def test_store_in_message_clears_split_session_cookies(
    session: dict[str, Any], cookie_session_backend: ClientSideSessionBackend
) -> None:
    connection = RequestFactory().get("/", headers={"Cookie": "session-0=foo; session-1=bar; session-x=baz"})
    message: HTTPResponseStartEvent = {"type": "http.response.start", "status": 200, "headers": []}

    await cookie_session_backend.store_in_message(session, message, connection)

    cookies = [value.split(b";")[0] for _, value in MutableScopeHeaders.from_message(message).headers]
    assert sorted(cookie for cookie in cookies if cookie.endswith(b"=null")) == [b"session-0=null", b"session-1=null"]


def test_session_cookie_name_matching(cookie_session_backend_config: "CookieBackendConfig") -> None:
    session_data = {"foo": "bar"}

    @get("/")
    def handler(request: Request) -> dict[str, Any]:
        return request.session

    @post("/")
    def set_session_data(request: Request) -> None:
        request.set_session(session_data)

    with create_test_client(
        route_handlers=[handler, set_session_data],
        middleware=[cookie_session_backend_config.middleware],
    ) as client:
        client.post("/")
        client.cookies[f"thisisnnota{cookie_session_backend_config.key}cookie"] = "foo"
        client.cookies[f"{cookie_session_backend_config.key}-0"] = "foo"
        response = client.get("/")
        assert response.json() == session_data


@pytest.mark.parametrize("mutate", [False, True])
def test_load_session_cookie_and_overwrite_it(
    mutate: bool, cookie_session_middleware: SessionMiddleware[ClientSideSessionBackend]
) -> None:
    """Should load the session from the request's cookie and overwrite that cookie with the response."""
    _session = create_session(size=1000)

    @get(path="/test")
    def handler(request: Request) -> dict:
        nonlocal _session
        if mutate:
            request.session.update(create_session())
            _session = request.session
        return request.session

    backend = cookie_session_middleware.backend

    with create_test_client(route_handlers=[handler], middleware=[backend.config.middleware]) as client:
        client.cookies = {backend.config.key: backend.dump_data(_session).decode("utf-8")}
        response = client.get("/test")

    assert response.json() == _session
    assert response.headers["set-cookie"].startswith(f"{backend.config.key}=")


async def test_store_in_message_clears_cookie_when_session_is_empty(
    cookie_session_backend: ClientSideSessionBackend,
) -> None:
    connection = RequestFactory().get("/", headers={"Cookie": "session=foo"})
    message: HTTPResponseStartEvent = {"type": "http.response.start", "status": 200, "headers": []}

    await cookie_session_backend.store_in_message({}, message, connection)

    ((name, value),) = MutableScopeHeaders.from_message(message).headers
    assert name == b"set-cookie"
    assert value.startswith(b"session=null;")


def test_load_data_should_raise_invalid_tag_if_tampered_aad(cookie_session_backend: ClientSideSessionBackend) -> None:
    """If AAD has been tampered with, the integrity of the data cannot be verified and InvalidTag exception is
    raised.
    """
    encrypted_session = cookie_session_backend.dump_data(create_session())
    # The attacker will tamper with the AAD to increase the expiry time of the cookie.
    attacker_chosen_time = 300  # In seconds
    fraudulent_associated_data = encode_json(
        {"expires_at": round(time.time()) + cookie_session_backend.config.max_age + attacker_chosen_time}
    )
    decoded = b64decode(encrypted_session)
    aad_starts_from = decoded.find(AAD)
    # The attacker removes the original AAD and attaches its own.
    ciphertext = b64encode(decoded[:aad_starts_from] + AAD + fraudulent_associated_data)

    with pytest.raises(InvalidTag):
        cookie_session_backend.load_data(ciphertext)
