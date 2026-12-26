from __future__ import annotations

import asyncio
import math
import shutil
import string
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, Mock, patch

import pytest
from _pytest.fixtures import FixtureRequest
from pytest_mock import MockerFixture
from time_machine import Traveller

from litestar import Litestar, get
from litestar.config.response_cache import ResponseCacheConfig
from litestar.exceptions import ImproperlyConfiguredException
from litestar.stores.file import FileStore
from litestar.stores.memory import MemoryStore
from litestar.stores.redis import RedisStore
from litestar.stores.registry import StoreRegistry
from litestar.stores.valkey import ValkeyStore
from litestar.testing import create_test_client

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from valkey.asyncio import Valkey

    from litestar.stores.base import NamespacedStore, Store


@pytest.fixture()
def mock_redis() -> None:
    patch("litestar.Store.redis_backend.Redis")


@pytest.fixture()
def mock_valkey() -> None:
    patch("litestar.Store.valkey_backend.Valkey")


async def test_get(store: Store) -> None:
    key = "key"
    value = b"value"
    assert await store.get("foo") is None

    await store.set(key, value, 60)

    stored_value = await store.get(key)
    assert stored_value == value


async def test_set(store: Store) -> None:
    values: dict[str, bytes | str] = {"key_1": b"value_1", "key_2": "value_2"}

    for key, value in values.items():
        await store.set(key, value)

    for key, value in values.items():
        stored_value = await store.get(key)
        assert stored_value == value if isinstance(value, bytes) else value.encode("utf-8")


@pytest.mark.parametrize("key", [*list(string.punctuation), "foo\xc3\xbc", ".."])
async def test_set_special_chars_key(store: Store, key: str) -> None:
    # ensure that stores handle special chars correctly
    value = b"value"

    await store.set(key, value)
    assert await store.get(key) == value


async def test_expires(store: Store, frozen_datetime: Traveller) -> None:
    await store.set("foo", b"bar", expires_in=1)

    frozen_datetime.shift(2)
    if isinstance(store, RedisStore):
        # shifting time does not affect the Redis instance
        # this is done to emulate auto-expiration
        await store._redis.expire(f"{store.namespace}:foo", 0)
    if isinstance(store, ValkeyStore):
        await store._valkey.expire(f"{store.namespace}:foo", 0)

    stored_value = await store.get("foo")

    assert stored_value is None


@pytest.mark.parametrize("store_fixture", ["memory_store", "file_store"])
@pytest.mark.parametrize("expires_in", [0, timedelta(0)])
async def test_expires_in_zero_expires_immediately(
    request: FixtureRequest, store_fixture: str, expires_in: int | timedelta
) -> None:
    store = cast("Store", request.getfixturevalue(store_fixture))
    await store.set("foo", b"bar", expires_in=expires_in)

    assert await store.get("foo") is None


@pytest.mark.flaky(reruns=5)
@pytest.mark.parametrize("renew_for", [10, timedelta(seconds=10)])
async def test_get_and_renew(store: Store, renew_for: int | timedelta, frozen_datetime: Traveller) -> None:
    if isinstance(store, (RedisStore, ValkeyStore)):
        pytest.skip()

    await store.set("foo", b"bar", expires_in=1)
    await store.get("foo", renew_for=renew_for)

    frozen_datetime.shift(2)

    stored_value = await store.get("foo")

    assert stored_value is not None


@pytest.mark.flaky(reruns=5)
@pytest.mark.parametrize("renew_for", [10, timedelta(seconds=10)])
@pytest.mark.xdist_group("redis")
async def test_get_and_renew_redis(redis_store: RedisStore, renew_for: int | timedelta) -> None:
    # we can't sleep() in frozen datetime, and frozen datetime doesn't affect the redis
    # instance, so we test this separately
    await redis_store.set("foo", b"bar", expires_in=1)
    await redis_store.get("foo", renew_for=renew_for)

    await asyncio.sleep(1.1)

    stored_value = await redis_store.get("foo")

    assert stored_value is not None


@pytest.mark.flaky(reruns=5)
@pytest.mark.parametrize("renew_for", [10, timedelta(seconds=10)])
@pytest.mark.xdist_group("valkey")
async def test_get_and_renew_valkey(valkey_store: ValkeyStore, renew_for: int | timedelta) -> None:
    # we can't sleep() in frozen datetime, and frozen datetime doesn't affect the redis
    # instance, so we test this separately
    await valkey_store.set("foo", b"bar", expires_in=1)
    await valkey_store.get("foo", renew_for=renew_for)

    await asyncio.sleep(1.1)

    stored_value = await valkey_store.get("foo")

    assert stored_value is not None


@pytest.mark.xdist_group("redis")
async def test_get_and_renew_redis_timedelta_longer_than_a_day(redis_store: RedisStore) -> None:
    await redis_store.set("foo", b"bar", expires_in=10)

    assert await redis_store.get("foo", renew_for=timedelta(days=1)) == b"bar"
    assert await redis_store.expires_in("foo") == pytest.approx(86400, abs=5)


@pytest.mark.xdist_group("valkey")
async def test_get_and_renew_valkey_timedelta_longer_than_a_day(valkey_store: ValkeyStore) -> None:
    await valkey_store.set("foo", b"bar", expires_in=10)

    assert await valkey_store.get("foo", renew_for=timedelta(days=1)) == b"bar"
    assert await valkey_store.expires_in("foo") == pytest.approx(86400, abs=5)


async def test_delete(store: Store) -> None:
    key = "key"
    await store.set(key, b"value", 60)

    await store.delete(key)

    value = await store.get(key)
    assert value is None


async def test_delete_empty(store: Store) -> None:
    # assert that this does not raise an exception
    await store.delete("foo")


async def test_exists(store: Store) -> None:
    assert await store.exists("foo") is False

    await store.set("foo", b"bar")

    assert await store.exists("foo") is True


async def test_exists_expired(store: Store, frozen_datetime: Traveller) -> None:
    # exists() must be consistent with get(): an expired key must report as
    # not existing, not just be lazily cleaned up on the next get()/set() call.
    await store.set("foo", b"bar", expires_in=1)

    frozen_datetime.shift(2)
    if isinstance(store, RedisStore):
        # shifting time does not affect the Redis instance
        # this is done to emulate auto-expiration
        await store._redis.expire(f"{store.namespace}:foo", 0)
    if isinstance(store, ValkeyStore):
        await store._valkey.expire(f"{store.namespace}:foo", 0)

    assert await store.exists("foo") is False


async def test_exists_empty_value(store: Store) -> None:
    # MemoryStore/FileStore define exists() as `get(...) is not None`; truth-testing
    # the value instead would report a stored empty value as not existing.
    await store.set("foo", b"")

    assert await store.exists("foo") is True


async def test_expires_in_not_set(store: Store) -> None:
    assert await store.expires_in("foo") is None

    await store.set("foo", b"bar")
    assert await store.expires_in("foo") == -1


async def test_delete_all(store: Store) -> None:
    keys = []
    for i in range(10):
        key = f"key-{i}"
        keys.append(key)
        await store.set(key, b"value", expires_in=10 if i % 2 else None)

    await store.delete_all()

    for key in keys:
        assert await store.get(key) is None


async def test_expires_in(store: Store, frozen_datetime: Traveller) -> None:
    if not isinstance(store, (RedisStore, ValkeyStore)):
        pytest.xfail("bug in FileStore and MemoryStore")

    assert await store.expires_in("foo") is None

    await store.set("foo", "bar")
    assert await store.expires_in("foo") == -1

    await store.set("foo", "bar", expires_in=10)
    expiration = await store.expires_in("foo")
    assert expiration is not None
    assert math.ceil(expiration / 10) == 1

    if isinstance(store, RedisStore):
        await store._redis.expire(f"{store.namespace}:foo", 0)
    elif isinstance(store, ValkeyStore):
        await store._valkey.expire(f"{store.namespace}:foo", 0)
    expiration = await store.expires_in("foo")
    assert expiration is None


@patch("litestar.stores.redis.Redis")
@patch("litestar.stores.redis.ConnectionPool.from_url")
def test_redis_with_client_default(connection_pool_from_url_mock: Mock, mock_redis: Mock) -> None:
    backend = RedisStore.with_client()
    connection_pool_from_url_mock.assert_called_once_with(
        url="redis://localhost:6379", db=None, port=None, username=None, password=None, decode_responses=False
    )
    mock_redis.assert_called_once_with(connection_pool=connection_pool_from_url_mock.return_value)
    assert backend._redis is mock_redis.return_value


@patch("litestar.stores.valkey.Valkey")
@patch("litestar.stores.valkey.ConnectionPool.from_url")
def test_valkey_with_client_default(connection_pool_from_url_mock: Mock, mock_valkey: Mock) -> None:
    backend = ValkeyStore.with_client()
    connection_pool_from_url_mock.assert_called_once_with(
        url="valkey://localhost:6379", db=None, port=None, username=None, password=None, decode_responses=False
    )
    mock_valkey.assert_called_once_with(connection_pool=connection_pool_from_url_mock.return_value)
    assert backend._valkey is mock_valkey.return_value


@patch("litestar.stores.redis.Redis")
@patch("litestar.stores.redis.ConnectionPool.from_url")
def test_redis_with_non_default(connection_pool_from_url_mock: Mock, mock_redis: Mock) -> None:
    url = "redis://localhost"
    db = 2
    port = 1234
    username = "user"
    password = "password"
    backend = RedisStore.with_client(url=url, db=db, port=port, username=username, password=password)
    connection_pool_from_url_mock.assert_called_once_with(
        url=url, db=db, port=port, username=username, password=password, decode_responses=False
    )
    mock_redis.assert_called_once_with(connection_pool=connection_pool_from_url_mock.return_value)
    assert backend._redis is mock_redis.return_value


@patch("litestar.stores.redis.Redis")
@patch("litestar.stores.redis.ConnectionPool.from_url")
async def test_redis_set_with_expires_in_and_keep_ttl_raises(
    connection_pool_from_url_mock: Mock, mock_redis: Mock
) -> None:
    """Test that setting both expires_in and keep_ttl raises ValueError."""
    store = RedisStore.with_client()

    with pytest.raises(ValueError, match="Cannot set both 'expires_in' and 'keep_ttl'"):
        await store.set("key", b"value", expires_in=60, keep_ttl=True)  # type: ignore[call-overload]


@pytest.mark.xdist_group("redis")
async def test_redis_set_with_keep_ttl(redis_store: RedisStore) -> None:
    """Test that keep_ttl=True preserves the existing TTL."""
    # Set key with initial TTL
    await redis_store.set("foo", b"bar", expires_in=100)
    initial_ttl = await redis_store.expires_in("foo")
    assert initial_ttl is not None and initial_ttl > 0

    # Update value with keep_ttl=True - TTL should be preserved
    await redis_store.set("foo", b"updated", keep_ttl=True)
    new_ttl = await redis_store.expires_in("foo")

    assert new_ttl is not None and new_ttl > 0
    assert await redis_store.get("foo") == b"updated"


@patch("litestar.stores.valkey.Valkey")
@patch("litestar.stores.valkey.ConnectionPool.from_url")
def test_valkey_with_non_default(connection_pool_from_url_mock: Mock, mock_valkey: Mock) -> None:
    url = "valkey://localhost"
    db = 2
    port = 1234
    username = "user"
    password = "password"
    backend = ValkeyStore.with_client(url=url, db=db, port=port, username=username, password=password)
    connection_pool_from_url_mock.assert_called_once_with(
        url=url, db=db, port=port, username=username, password=password, decode_responses=False
    )
    mock_valkey.assert_called_once_with(connection_pool=connection_pool_from_url_mock.return_value)
    assert backend._valkey is mock_valkey.return_value


@pytest.mark.xdist_group("redis")
async def test_redis_delete_all(redis_store: RedisStore) -> None:
    await redis_store._redis.set("test_key", b"test_value")

    keys = []
    for i in range(10):
        key = f"key-{i}"
        keys.append(key)
        await redis_store.set(key, b"value", expires_in=10 if i % 2 else None)

    await redis_store.delete_all()

    for key in keys:
        assert await redis_store.get(key) is None

    stored_value = await redis_store._redis.get("test_key")
    assert stored_value == b"test_value"  # check it doesn't delete other values


@pytest.mark.xdist_group("valkey")
async def test_valkey_delete_all(valkey_store: ValkeyStore) -> None:
    await valkey_store._valkey.set("test_key", b"test_value")

    keys = []
    for i in range(10):
        key = f"key-{i}"
        keys.append(key)
        await valkey_store.set(key, b"value", expires_in=10 if i % 2 else None)

    await valkey_store.delete_all()

    for key in keys:
        assert await valkey_store.get(key) is None

    stored_value = await valkey_store._valkey.get("test_key")
    assert stored_value == b"test_value"  # check it doesn't delete other values


@pytest.mark.xdist_group("redis")
async def test_redis_delete_all_no_namespace_raises(redis_client: Redis) -> None:
    redis_store = RedisStore(redis=redis_client, namespace=None)

    with pytest.raises(ImproperlyConfiguredException):
        await redis_store.delete_all()


@pytest.mark.xdist_group("valkey")
async def test_valkey_delete_all_no_namespace_raises(valkey_client: Valkey) -> None:
    valkey_store = ValkeyStore(valkey=valkey_client, namespace=None)

    with pytest.raises(ImproperlyConfiguredException):
        await valkey_store.delete_all()


@pytest.mark.xdist_group("redis")
def test_redis_namespaced_key(redis_store: RedisStore) -> None:
    assert redis_store.namespace == "LITESTAR"
    assert redis_store._make_key("foo") == "LITESTAR:foo"


@pytest.mark.xdist_group("valkey")
def test_valkey_namespaced_key(valkey_store: ValkeyStore) -> None:
    assert valkey_store.namespace == "LITESTAR"
    assert valkey_store._make_key("foo") == "LITESTAR:foo"


@pytest.mark.xdist_group("redis")
def test_redis_with_namespace(redis_store: RedisStore) -> None:
    namespaced_test = redis_store.with_namespace("TEST")
    namespaced_test_foo = namespaced_test.with_namespace("FOO")
    assert namespaced_test.namespace == "LITESTAR_TEST"
    assert namespaced_test_foo.namespace == "LITESTAR_TEST_FOO"
    assert namespaced_test._redis is redis_store._redis


@pytest.mark.xdist_group("valkey")
def test_valkey_with_namespace(valkey_store: ValkeyStore) -> None:
    namespaced_test = valkey_store.with_namespace("TEST")
    namespaced_test_foo = namespaced_test.with_namespace("FOO")
    assert namespaced_test.namespace == "LITESTAR_TEST"
    assert namespaced_test_foo.namespace == "LITESTAR_TEST_FOO"
    assert namespaced_test._valkey is valkey_store._valkey


@pytest.mark.xdist_group("redis")
def test_redis_namespace_explicit_none(redis_client: Redis) -> None:
    assert RedisStore.with_client(url="redis://127.0.0.1", namespace=None).namespace is None
    assert RedisStore(redis=redis_client, namespace=None).namespace is None


@pytest.mark.xdist_group("valkey")
def test_valkey_namespace_explicit_none(valkey_client: Valkey) -> None:
    assert ValkeyStore.with_client(url="redis://127.0.0.1", namespace=None).namespace is None
    assert ValkeyStore(valkey=valkey_client, namespace=None).namespace is None


async def test_file_init_directory(file_store: FileStore) -> None:
    shutil.rmtree(file_store.path)
    await file_store.set("foo", b"bar")


async def test_file_init_subdirectory(file_store_create_directories: FileStore) -> None:
    file_store = file_store_create_directories
    async with file_store:
        await file_store.set("foo", b"bar")


async def test_file_init_subdirectory_negative(file_store_create_directories_flag_false: FileStore) -> None:
    file_store = file_store_create_directories_flag_false
    async with file_store:
        with pytest.raises(FileNotFoundError):
            await file_store.set("foo", b"bar")


async def test_file_path(file_store: FileStore) -> None:
    await file_store.set("foo", b"bar")

    assert await (file_store.path / file_store._path_from_key("foo")).exists()


@pytest.mark.parametrize(
    "key_one, key_two",
    [
        ("foo/bar", "foobar"),  # os path separator
        ("foo\\bar", "foobar"),  # os path separator
        ("foo/../bar", "foobar"),  # directory traversal
        ("fook-", "fook45"),  # char encoding
        ("fooK", "fooK"),  # unicode confusable (Kelvin symbol vs K) # noqa: RUF001
        ("foo\\n", "foo92n"),  # a newline?
        ("foo\r\nbar", "foobar"),  # a CRLF
        ("foo\u0000bar", "foobar"),  # NUL byte stripping
        ("Foo", "foo"),  # lowercasing
        ("fooß", "fooss"),  # ß folding (relevant in de_DE)
        ("fooß", "fooẞ"),  # lower an uppercase ß
        ("café", "cafe\u0301"),  # composed vs decomposed é
        ("Å", "A\u030a"),  # ring-above normalization
        ("Å", "Å"),  # Angstrom sign vs A-ring
        ("fooΟ", "fooO"),  # greek omicron vs latin O  # noqa: RUF001
        ("fooа", "fooa"),  # cyrillic a vs Latin a  # noqa: RUF001
        ("foo\u00a0bar", "foo bar"),  # non-breaking space vs space
        ("foo\tbar", "foo bar"),  # tab normalization
        ("foo%2Fbar", "foo/bar"),  # percent-encoded slash
        ("foo%2e%2e%2fbar", "foo/../bar"),  # encoded traversal
        ("a" * 255 + "X", "a" * 255 + "Y"),  # filesystem length truncation
    ],
)
async def test_file_normalize_key(file_store: FileStore, key_one: str, key_two: str) -> None:
    await file_store.set(key_one, b"one")
    await file_store.set(key_two, b"two")

    assert await file_store.get(key_one) == b"one"
    assert await file_store.get(key_two) == b"two"


def test_file_with_namespace(file_store: FileStore) -> None:
    namespaced = file_store.with_namespace("foo")
    assert namespaced.path == file_store.path / "foo"


@pytest.mark.parametrize("invalid_char", string.punctuation)
def test_file_with_namespace_invalid_namespace_char(file_store: FileStore, invalid_char: str) -> None:
    with pytest.raises(ValueError):
        file_store.with_namespace(f"foo{invalid_char}")


@pytest.fixture(
    params=[
        pytest.param("redis_store", marks=pytest.mark.xdist_group("redis")),
        pytest.param("valkey_store", marks=pytest.mark.xdist_group("valkey")),
        "file_store",
    ]
)
def namespaced_store(request: FixtureRequest) -> NamespacedStore:
    return cast("NamespacedStore", request.getfixturevalue(request.param))


async def test_namespaced_store_get_set(namespaced_store: NamespacedStore) -> None:
    foo_namespaced = namespaced_store.with_namespace("foo")
    await namespaced_store.set("bar", b"litestar namespace")
    await foo_namespaced.set("bar", b"foo namespace")

    assert await namespaced_store.get("bar") == b"litestar namespace"
    assert await foo_namespaced.get("bar") == b"foo namespace"


async def test_namespaced_store_does_not_propagate_up(namespaced_store: NamespacedStore) -> None:
    foo_namespace = namespaced_store.with_namespace("FOO")
    await foo_namespace.set("foo", b"foo-value")
    await namespaced_store.set("bar", b"bar-value")

    await foo_namespace.delete_all()

    assert await foo_namespace.get("foo") is None
    assert await namespaced_store.get("bar") == b"bar-value"


async def test_namespaced_store_delete_all_propagates_down(namespaced_store: NamespacedStore) -> None:
    foo_namespace = namespaced_store.with_namespace("FOO")
    await foo_namespace.set("foo", b"foo-value")
    await namespaced_store.set("bar", b"bar-value")

    await namespaced_store.delete_all()

    assert await foo_namespace.get("foo") is None
    assert await namespaced_store.get("bar") is None


@pytest.mark.parametrize("store_fixture", ["memory_store", "file_store"])
async def test_memory_delete_expired(store_fixture: str, request: FixtureRequest, frozen_datetime: Traveller) -> None:
    store = request.getfixturevalue(store_fixture)

    expect_expired: list[str] = []
    expect_not_expired: list[str] = []
    for i in range(10):
        key = f"key-{i}"
        expires_in = 0.001 if i % 2 == 0 else None
        await store.set(key, b"value", expires_in=expires_in)
        (expect_expired if expires_in else expect_not_expired).append(key)

    frozen_datetime.shift(1)
    await store.delete_expired()

    for key in expect_expired:
        assert await store.get(key) is None

    for key in expect_not_expired:
        assert await store.get(key) is not None


def test_registry_get(memory_store: MemoryStore) -> None:
    default_factory = MagicMock()
    default_factory.return_value = memory_store
    registry = StoreRegistry(default_factory=default_factory)
    default_factory.reset_mock()

    assert registry.get("foo") is memory_store
    assert registry.get("foo") is memory_store
    assert "foo" in registry._stores
    default_factory.assert_called_once_with("foo")


def test_registry_register(memory_store: MemoryStore) -> None:
    registry = StoreRegistry()

    registry.register("foo", memory_store)

    assert registry.get("foo") is memory_store


def test_registry_register_exist_raises(memory_store: MemoryStore) -> None:
    registry = StoreRegistry({"foo": memory_store})

    with pytest.raises(ValueError):
        registry.register("foo", memory_store)


def test_registry_register_exist_override(memory_store: MemoryStore) -> None:
    registry = StoreRegistry({"foo": memory_store})

    registry.register("foo", memory_store, allow_override=True)
    assert registry.get("foo") is memory_store


async def test_file_store_handle_rename_fail(file_store: FileStore, mocker: MockerFixture) -> None:
    mocker.patch("litestar.stores.file.os.replace", side_effect=OSError)
    mock_unlink = mocker.patch("litestar.stores.file.os.unlink")

    await file_store.set("foo", "bar")
    mock_unlink.assert_called_once()
    assert Path(mock_unlink.call_args_list[0].args[0]).with_suffix("") == file_store.path.joinpath(
        file_store._path_from_key("foo")
    )


@pytest.mark.xdist_group("redis")
async def test_redis_store_with_client_shutdown(redis_service: None) -> None:
    redis_store = RedisStore.with_client(url="redis://localhost:6397")
    assert await redis_store._redis.ping()
    # remove the private shutdown and the assert below fails
    # the check on connection is a mimic of https://github.com/redis/redis-py/blob/d529c2ad8d2cf4dcfb41bfd93ea68cfefd81aa66/tests/test_asyncio/test_connection_pool.py#L35-L39
    await redis_store._shutdown()
    assert not any(
        x.is_connected
        for x in redis_store._redis.connection_pool._available_connections
        + list(redis_store._redis.connection_pool._in_use_connections)
    )


@pytest.mark.xdist_group("valkey")
async def test_valkey_store_with_client_shutdown(valkey_service: None) -> None:
    valkey_store = ValkeyStore.with_client(url="valkey://localhost:6381")
    assert await valkey_store._valkey.ping()
    # remove the private shutdown and the assert below fails
    # the check on connection is a mimic of https://github.com/redis/redis-py/blob/d529c2ad8d2cf4dcfb41bfd93ea68cfefd81aa66/tests/test_asyncio/test_connection_pool.py#L35-L39
    await valkey_store._shutdown()
    assert not any(
        x.is_connected  # pyright: ignore[reportAttributeAccessIssue]
        for x in valkey_store._valkey.connection_pool._available_connections
        + list(valkey_store._valkey.connection_pool._in_use_connections)
    )


async def test_memory_max_size_evicts_oldest() -> None:
    store = MemoryStore(max_size=12)

    await store.set("a", b"12345")
    await store.set("b", b"12345")
    await store.set("a", b"54321")
    assert await store.get("a") == b"54321"
    assert await store.get("b") == b"12345"

    await store.set("c", "1")

    assert await store.get("b") is None
    assert await store.get("a") == b"54321"
    assert await store.get("c") == b"1"


async def test_memory_max_size_value_too_large() -> None:
    store = MemoryStore(max_size=12)

    await store.set("a", b"12345")
    await store.set("b", b"12345")
    await store.set("a", b"123456789012")

    assert await store.get("a") is None
    assert await store.get("b") == b"12345"


@pytest.mark.parametrize("free", ["delete", "delete_all", "delete_expired", "get"])
async def test_memory_max_size_freed_space_is_reusable(free: str, frozen_datetime: Traveller) -> None:
    store = MemoryStore(max_size=12)
    await store.set("a", b"12345", expires_in=1)
    await store.set("b", b"12345", expires_in=1)
    frozen_datetime.shift(2)

    if free == "delete":
        await store.delete("a")
        await store.delete("b")
    elif free == "delete_all":
        await store.delete_all()
    elif free == "delete_expired":
        await store.delete_expired()
    else:
        assert await store.get("a") is None
        assert await store.get("b") is None

    await store.set("c", b"12345")
    await store.set("d", b"12345")

    assert await store.get("c") == b"12345"
    assert await store.get("d") == b"12345"


async def test_memory_max_entries_evicts_oldest() -> None:
    store = MemoryStore(max_entries=2)

    await store.set("a", b"1")
    await store.set("b", b"2")
    await store.set("a", b"3")
    await store.set("c", b"4")

    assert await store.get("b") is None
    assert await store.get("a") == b"3"
    assert await store.get("c") == b"4"


async def test_memory_max_size_and_max_entries() -> None:
    store = MemoryStore(max_size=12, max_entries=3)

    for key in "abcd":
        await store.set(key, b"1")
    assert list(store._store) == ["b", "c", "d"]

    await store.set("e", b"12345678")
    assert list(store._store) == ["d", "e"]


async def test_memory_max_size_get_and_renew(frozen_datetime: Traveller) -> None:
    store = MemoryStore(max_size=12)
    await store.set("a", b"12345", expires_in=10)
    await store.set("b", b"12345", expires_in=10)

    frozen_datetime.shift(5)
    assert await store.get("a", renew_for=10) == b"12345"
    assert list(store._store) == ["a", "b"]

    frozen_datetime.shift(6)
    assert await store.get("b") is None
    await store.set("c", b"12345")

    assert list(store._store) == ["a", "c"]


def test_default_response_cache_store_is_bounded() -> None:
    app = Litestar([])

    response_cache_store = app.stores.get("response_cache")
    other_store = app.stores.get("sessions")

    assert isinstance(response_cache_store, MemoryStore)
    assert response_cache_store._max_size == 100 * 1024 * 1024
    assert response_cache_store._max_entries == 100_000
    assert isinstance(other_store, MemoryStore)
    assert other_store._max_size is None
    assert other_store._max_entries is None


def test_default_response_cache_store_follows_config_name() -> None:
    app = Litestar([], response_cache_config=ResponseCacheConfig(store="my_cache"))

    assert cast("MemoryStore", app.stores.get("my_cache"))._max_size == 100 * 1024 * 1024


def test_registered_response_cache_store_is_kept(memory_store: MemoryStore) -> None:
    assert Litestar([], stores={"response_cache": memory_store}).stores.get("response_cache") is memory_store

    app = Litestar([])
    app.stores.register("response_cache", memory_store)
    assert app.stores.get("response_cache") is memory_store

    registry = StoreRegistry()
    app = Litestar([], stores=registry)
    assert app.stores is registry
    assert cast("MemoryStore", app.stores.get("response_cache"))._max_size is None


def test_response_cache_does_not_grow_without_bound() -> None:
    @get("/", cache=True, sync_to_thread=False)
    def handler() -> str:
        return "x" * 1000

    with (
        patch("litestar.app.DEFAULT_STORE_MAX_SIZE", 20_000),
        create_test_client([handler]) as client,
    ):
        for i in range(100):
            assert client.get(f"/?u={i}").status_code == 200

        store = cast("MemoryStore", client.app.stores.get("response_cache"))

    assert 0 < len(store._store) < 20
    assert sum(len(key) + len(obj.data) for key, obj in store._store.items()) <= 20_000


async def test_memory_negative_limit_stores_nothing() -> None:
    store = MemoryStore(max_entries=-1)

    await store.set("a", b"1")

    assert await store.get("a") is None


async def test_memory_max_size_counts_encoded_str_value() -> None:
    store = MemoryStore(max_size=5)

    await store.set("a", "éé")
    assert await store.get("a") == "éé".encode()

    await store.set("a", "ééé")
    assert await store.get("a") is None


async def test_memory_max_size_counts_non_ascii_key() -> None:
    store = MemoryStore(max_size=10)

    await store.set("ab", b"12345678")
    assert await store.get("ab") == b"12345678"

    await store.set("a😀", b"123")
    assert await store.get("a😀") is None

    await store.set("a😀", b"12")
    assert await store.get("a😀") == b"12"
    assert await store.get("ab") is None
