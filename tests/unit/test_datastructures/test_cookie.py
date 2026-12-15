from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import pytest
from time_machine import travel

from litestar.datastructures import Cookie


def test_basic_cookie_as_header() -> None:
    cookie = Cookie(key="key")
    assert cookie.to_header() == 'Set-Cookie: key=""; Path=/; SameSite=lax'


@travel(datetime.utcnow, tick=False)
def test_cookie_as_header() -> None:
    expires_sec = 123
    cookie = Cookie(
        key="key",
        value="value",
        path="/path",
        expires=expires_sec,
        domain="domain.com",
        secure=True,
        httponly=True,
        samesite="strict",
    )

    now = datetime.utcnow()
    expected_expired = (now + timedelta(seconds=expires_sec)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert cookie.to_header() == (
        f"Set-Cookie: key=value; Domain=domain.com; expires={expected_expired}; HttpOnly; Path=/path; SameSite=strict; Secure"
    )


def test_cookie_with_max_age_as_header() -> None:
    cookie = Cookie(key="key", max_age=10)
    assert cookie.to_header() == 'Set-Cookie: key=""; Max-Age=10; Path=/; SameSite=lax'


def test_cookie_as_header_without_header_name() -> None:
    cookie = Cookie(key="key")
    assert cookie.to_header(header="") == 'key=""; Path=/; SameSite=lax'


def test_equality() -> None:
    assert Cookie(key="key") == Cookie(key="key")
    assert Cookie(key="key") != Cookie(key="key", path="/test")
    assert Cookie(key="key", path="/test") != Cookie(key="key", path="/test", domain="localhost")
    assert Cookie(key="key", path="/test", domain="localhost") == Cookie(key="key", path="/test", domain="localhost")
    assert Cookie(key="key") != "key"


@travel(datetime(2023, 11, 14, 22, 13, 20), tick=False)
@pytest.mark.parametrize(
    "cookie, expected",
    [
        (Cookie(key="k", value=""), 'k=""; Path=/; SameSite=lax'),
        (Cookie(key="k", value='a "quoted"; value'), r'k="a \"quoted\"\073 value"; Path=/; SameSite=lax'),
        (Cookie(key="k", value="v", secure=True), "k=v; Path=/; SameSite=lax; Secure"),
        (Cookie(key="k", value="v", httponly=True), "k=v; HttpOnly; Path=/; SameSite=lax"),
        (Cookie(key="k", value="v", secure=False, httponly=False), "k=v; Path=/; SameSite=lax"),
        (Cookie(key="k", value="v", expires=0), "k=v; expires=Tue, 14 Nov 2023 22:13:20 GMT; Path=/; SameSite=lax"),
        (Cookie(key="k", value="v", max_age=0), "k=v; Max-Age=0; Path=/; SameSite=lax"),
        (
            Cookie(key="k", value="v", domain="example.com", path="/p", samesite="strict"),
            "k=v; Domain=example.com; Path=/p; SameSite=strict",
        ),
        (Cookie(key="k", value="v", description="d", documentation_only=True), "k=v; Path=/; SameSite=lax"),
        (
            Cookie(key="k", value="v", path="/x", max_age=10, expires=20, domain="d.com", secure=True, httponly=True),
            "k=v; Domain=d.com; expires=Tue, 14 Nov 2023 22:13:40 GMT; HttpOnly; Max-Age=10; Path=/x; SameSite=lax; Secure",
        ),
    ],
)
def test_cookie_header_output(cookie: Cookie, expected: str) -> None:
    assert cookie.to_header(header="") == expected
    assert cookie.to_header() == f"Set-Cookie: {expected}"
    assert cookie.to_encoded_header() == (b"set-cookie", expected.encode("latin-1"))


def test_cookie_dict() -> None:
    cookie = Cookie(key="k", value="v", max_age=1, secure=True, description="d", documentation_only=True)
    assert list(cookie.dict.items()) == [
        ("key", "k"),
        ("path", "/"),
        ("value", "v"),
        ("max_age", 1),
        ("expires", None),
        ("domain", None),
        ("secure", True),
        ("httponly", None),
        ("samesite", "lax"),
    ]


def test_cookie_subclass_header_output() -> None:
    @dataclass
    class CommentCookie(Cookie):
        comment: str | None = None

    class ForcedPathCookie(Cookie):
        @property
        def dict(self) -> dict[str, Any]:
            return {**super().dict, "path": "/forced"}

    assert CommentCookie(key="k", value="v", comment="c").to_header(header="") == "k=v; Comment=c; Path=/; SameSite=lax"
    assert ForcedPathCookie(key="k", value="v").to_header(header="") == "k=v; Path=/forced; SameSite=lax"
