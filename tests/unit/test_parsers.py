import random
from typing import Any
from urllib.parse import parse_qsl, urlencode

import pytest

from litestar import HttpMethod
from litestar._parsers import (
    parse_cookie_string,
    parse_query_string,
    parse_url_encoded_form_data,
)
from litestar.datastructures import Cookie, MultiDict
from litestar.testing import RequestFactory, create_test_client


def test_parse_form_data() -> None:
    result = parse_url_encoded_form_data(
        encoded_data=urlencode(
            [
                ("value", "10"),
                ("value", "12"),
                ("veggies", '["tomato", "potato", "aubergine"]'),
                ("nested", '{"some_key": "some_value"}'),
                ("calories", "122.53"),
                ("healthy", "true"),
                ("polluting", "false"),
            ]
        ).encode(),
    )
    assert result == {
        "value": ["10", "12"],
        "veggies": '["tomato", "potato", "aubergine"]',
        "nested": '{"some_key": "some_value"}',
        "calories": "122.53",
        "healthy": "true",
        "polluting": "false",
    }


def test_parse_utf8_form_data() -> None:
    result = parse_url_encoded_form_data(
        encoded_data=urlencode(
            [
                ("value", "äüß"),
            ]
        ).encode(),
    )
    assert result == {"value": "äüß"}


def test_parse_form_data_does_not_retain_body() -> None:
    body = b"value=" + b"x" * 1024
    assert parse_url_encoded_form_data(body) is not parse_url_encoded_form_data(body)


@pytest.mark.parametrize(
    "cookie_string, expected",
    (
        ("ABC    = 123;   efg  =   456", {"ABC": "123", "efg": "456"}),
        ("foo= ; bar=", {"foo": "", "bar": ""}),
        ('foo="bar=123456789&name=moisheZuchmir"', {"foo": "bar=123456789&name=moisheZuchmir"}),
        ("email=%20%22%2c%3b%2f", {"email": ' ",;/'}),
        ("foo=%1;bar=bar", {"foo": "%1", "bar": "bar"}),
        ("foo=bar;fizz  ; buzz", {"": "fizz", "foo": "bar"}),
        ("  fizz; foo=  bar", {"": "fizz", "foo": "bar"}),
        ("foo=false;bar=bar;foo=true", {"bar": "bar", "foo": "false"}),
        ("foo=;bar=bar;foo=boo", {"bar": "bar", "foo": ""}),
        (
            Cookie(key="abc", value="123", path="/head", domain="localhost").to_header(header=""),
            {"Domain": "localhost", "Path": "/head", "SameSite": "lax", "abc": "123"},
        ),
    ),
)
def test_parse_cookie_string(cookie_string: str, expected: dict[str, str]) -> None:
    assert parse_cookie_string(cookie_string) == expected


def test_parse_query_string() -> None:
    query: dict[str, Any] = {
        "value": "10",
        "veggies": ["tomato", "potato", "aubergine"],
        "calories": "122.53",
        "healthy": True,
        "polluting": False,
    }
    request = RequestFactory().get(query_params=query)
    result = MultiDict(parse_query_string(request.scope.get("query_string", b"")))

    assert result.dict() == {
        "value": ["10"],
        "veggies": ["tomato", "potato", "aubergine"],
        "calories": ["122.53"],
        "healthy": ["True"],
        "polluting": ["False"],
    }


def _parse_query_string_with_urllib(query_string: bytes) -> tuple[tuple[str, str], ...]:
    return tuple(parse_qsl(query_string.decode("latin-1"), keep_blank_values=True, separator="&"))


@pytest.mark.parametrize(
    "query_string",
    (
        b"",
        b"a",
        b"a=",
        b"=b",
        b"=",
        b"a=b=c",
        b"a=b&&c=d",
        b"&a=b&",
        b"&&&",
        b"a=b;c=d",
        b"page=2&tags=alpha&tags=beta",
        b"id=3f2b8c1e-9a4d-4e6b-8f7a-2c1d0e9b8a7f",
        b"cursor=eyJpZCI6MTIzNDU2Nzg5MCwiY3JlYXRlZCI6MTcwMDAwMDAwMH0&fields=id,name,mail",
        b"a b=c d&e=f g",
        b" a = b ",
        b"a\x00=b\x00",
        b"caf\xe9=cr\xe8me&\xff=\x80",
        b"a=b%20c",
        b"a+b=c+d",
        b"a+b=&c",
        b"a=%E4%B8%AD&b=%zz",
        b"a=&b=%20&c",
    ),
)
def test_parse_query_string_matches_urllib(query_string: bytes) -> None:
    assert parse_query_string(query_string) == _parse_query_string_with_urllib(query_string)


def test_parse_query_string_matches_urllib_fuzz() -> None:
    rng = random.Random(0)
    alphabet = b"=&; \t\r\n\x00%+09azAZ\x80\xe9\xff"
    for _ in range(20_000):
        query_string = bytes(rng.choices(alphabet, k=rng.randint(0, 16)))
        assert parse_query_string(query_string) == _parse_query_string_with_urllib(query_string), query_string


@pytest.mark.parametrize(
    "values",
    (
        (("first", "x@test.com"), ("second", "aaa")),
        (("first", "&@A.ac"), ("second", "aaa")),
        (("first", "a@A.ac&"), ("second", "aaa")),
        (("first", "a@A&.ac"), ("second", "aaa")),
    ),
)
def test_query_parsing_of_escaped_values(values: tuple[tuple[str, str], tuple[str, str]]) -> None:
    # https://github.com/litestar-org/litestar/issues/915
    with create_test_client([]) as client:
        request = client.build_request(method=HttpMethod.GET, url="http://www.example.com", params=dict(values))
        parsed_query = parse_query_string(request.url.query)
        assert parsed_query == values
