from functools import partial
from typing import Any, AsyncGenerator, Generator

import pytest

from litestar import Litestar, get
from litestar.di import NamedDependency, Provide
from litestar.exceptions import ImproperlyConfiguredException, LitestarDeprecationWarning, LitestarWarning
from litestar.testing import create_test_client
from litestar.types import Empty


def generator_func() -> Generator[float, None, None]:
    yield 0.1


async def async_generator_func() -> AsyncGenerator[float, None]:
    yield 0.1


class SyncGeneratorCallable:
    def __init__(self) -> None:
        self.call_count = 0
        self.cleanup_count = 0

    def __call__(self) -> Generator[int, None, None]:
        self.call_count += 1

        try:
            yield self.call_count
        finally:
            # Cleanup: remove the session
            self.cleanup_count += 1


class AsyncGeneratorCallable:
    def __init__(self) -> None:
        self.call_count = 0
        self.cleanup_count = 0

    async def __call__(self) -> AsyncGenerator[int, None]:
        self.call_count += 1

        try:
            yield self.call_count
        finally:
            # Cleanup: remove the session
            self.cleanup_count += 1


async def async_callable(val: str = "three-one") -> str:
    return val


def sync_callable(val: str = "three-one") -> str:
    return val


async_partial = partial(async_callable, "why-three-and-one")
sync_partial = partial(sync_callable, "why-three-and-one")


class C:
    val = 31

    def __init__(self) -> None:
        self.val = 13

    @classmethod
    async def async_class(cls) -> int:
        return cls.val

    @classmethod
    def sync_class(cls) -> int:
        return cls.val

    @staticmethod
    async def async_static() -> str:
        return "one-three"

    @staticmethod
    def sync_static() -> str:
        return "one-three"

    async def async_instance(self) -> int:
        return self.val

    def sync_instance(self) -> int:
        return self.val


async def test_provide_default(anyio_backend: str) -> None:
    provider = Provide(dependency=async_callable)
    value = await provider()
    assert value == "three-one"


async def test_provide_cached(anyio_backend: str) -> None:
    provider = Provide(dependency=async_callable, use_cache=True)
    assert provider.value is Empty
    value = await provider()
    assert value == "three-one"
    assert provider.value == value
    second_value = await provider()
    assert value == second_value
    third_value = await provider()
    assert value == third_value


async def test_run_in_thread(anyio_backend: str) -> None:
    provider = Provide(dependency=sync_callable, sync_to_thread=True)
    value = await provider()
    assert value == "three-one"


def test_provider_equality_check() -> None:
    first_provider = Provide(dependency=sync_callable, sync_to_thread=False)
    second_provider = Provide(dependency=sync_callable, sync_to_thread=False)
    assert first_provider == second_provider
    third_provider = Provide(dependency=sync_callable, use_cache=True, sync_to_thread=False)
    assert first_provider != third_provider
    with pytest.warns(LitestarDeprecationWarning, match="Use of deprecated property 'value'"):
        second_provider.value = True
    assert first_provider != second_provider


@pytest.mark.parametrize(
    "fn, exp",
    [
        (C.async_class, 31),
        (C.sync_class, 31),
        (C.async_static, "one-three"),
        (C.sync_static, "one-three"),
        (C().async_instance, 13),
        (C().sync_instance, 13),
        (async_callable, "three-one"),
        (sync_callable, "three-one"),
        (async_partial, "why-three-and-one"),
        (sync_partial, "why-three-and-one"),
    ],
)
@pytest.mark.usefixtures("disable_warn_sync_to_thread_with_async")
async def test_provide_for_callable(fn: Any, exp: Any, anyio_backend: str) -> None:
    assert await Provide(fn, sync_to_thread=False)() == exp


@pytest.mark.usefixtures("enable_warn_implicit_sync_to_thread")
def test_sync_callable_without_sync_to_thread_warns() -> None:
    def func() -> None:
        pass

    with pytest.warns(LitestarWarning, match="discouraged since synchronous callables"):
        Provide(func)


@pytest.mark.parametrize(
    "dependency",
    [
        pytest.param(sync_callable, id="function"),
        pytest.param(sync_partial, id="partial"),
        pytest.param(C().sync_instance, id="method"),
    ],
)
def test_sync_callable_without_sync_to_thread_is_deprecated(dependency: Any) -> None:
    with pytest.warns(
        LitestarDeprecationWarning,
        match="Provide of synchronous callable .* without 'sync_to_thread'.* Litestar 3.0 raises an exception",
    ) as record:
        Provide(dependency)

    assert record[0].filename == __file__


@pytest.mark.parametrize("dependency", [pytest.param(C, id="class"), pytest.param(partial(C), id="partial")])
def test_class_without_sync_to_thread_is_not_deprecated(dependency: Any, recwarn: pytest.WarningsRecorder) -> None:
    Provide(dependency)

    assert not recwarn.list


@pytest.mark.parametrize("sync_to_thread", [True, False])
def test_async_callable_with_sync_to_thread_warns(sync_to_thread: bool) -> None:
    async def func() -> None:
        pass

    with pytest.warns(LitestarWarning, match="asynchronous callable"), pytest.warns(
        LitestarDeprecationWarning,
        match=f"Provide of asynchronous callable .* with sync_to_thread={sync_to_thread}.* Litestar 3.0 raises",
    ) as record:
        Provide(func, sync_to_thread=sync_to_thread)

    assert record[-1].filename == __file__


@pytest.mark.parametrize("func", [generator_func, async_generator_func])
@pytest.mark.parametrize("sync_to_thread", [True, False])
def test_generator_with_sync_to_thread_warns(func: Any, sync_to_thread: bool) -> None:
    with pytest.warns(LitestarWarning, match="Use of generator"), pytest.warns(
        LitestarDeprecationWarning,
        match=f"Provide of generator function .* with sync_to_thread={sync_to_thread}.* Litestar 3.0 raises",
    ) as record:
        Provide(func, sync_to_thread=sync_to_thread)

    assert record[-1].filename == __file__


@pytest.mark.parametrize(
    "name",
    [
        "has_async_generator_dependency",
        "has_sync_callable",
        "has_sync_generator_dependency",
        "parsed_fn_signature",
        "signature_model",
        "value",
    ],
)
def test_attribute_is_deprecated(name: str) -> None:
    provide = Provide(async_callable)
    value = object()
    setattr(provide, f"_{name}", value)

    with pytest.warns(LitestarDeprecationWarning, match=f"Use of deprecated property '{name}'"):
        assert getattr(provide, name) is value


@pytest.mark.usefixtures("enable_warn_implicit_sync_to_thread")
def test_dependencies_of_handler_without_deprecated_forms_are_not_deprecated() -> None:
    def provide_cached() -> int:
        return 1

    async def provide_nested(cached: NamedDependency[int]) -> int:
        return cached + 1

    def provide_without_sync_to_thread(nested: NamedDependency[int]) -> int:
        return nested + 1

    @get(
        "/",
        dependencies={
            "cached": Provide(provide_cached, use_cache=True, sync_to_thread=False),
            "nested": Provide(provide_nested),
            "without_sync_to_thread": provide_without_sync_to_thread,
            "from_generator": Provide(generator_func),
            "from_async_generator": async_generator_func,
        },
    )
    async def handler(
        without_sync_to_thread: NamedDependency[int],
        from_generator: NamedDependency[float],
        from_async_generator: NamedDependency[float],
    ) -> float:
        return without_sync_to_thread + from_generator + from_async_generator

    with pytest.warns(LitestarWarning, match="discouraged since synchronous callables") as record:
        with create_test_client([handler]) as client:
            assert client.get("/").json() == 3.2
            assert client.get("/schema/openapi.json").status_code == 200

    assert not [warning for warning in record if issubclass(warning.category, DeprecationWarning)]


@pytest.mark.parametrize(
    ("dep", "exp"),
    [
        (sync_callable, True),
        (async_callable, False),
        (generator_func, True),
        (async_generator_func, True),
        (SyncGeneratorCallable(), True),
    ],
)
def test_dependency_has_async_callable(dep: Any, exp: bool) -> None:
    assert Provide(dep).has_sync_callable is exp


@pytest.mark.parametrize(
    ("dep", "exp"),
    [
        (generator_func, True),
        (async_generator_func, False),
        (SyncGeneratorCallable(), True),
        (AsyncGeneratorCallable(), False),
    ],
)
def test_dependency_has_sync_generator(dep: Any, exp: bool) -> None:
    assert Provide(dep).has_sync_generator_dependency is exp


@pytest.mark.parametrize(
    ("dep", "exp"),
    [
        (generator_func, False),
        (async_generator_func, True),
        (SyncGeneratorCallable(), False),
        (AsyncGeneratorCallable(), True),
    ],
)
def test_dependency_has_async_generator(dep: Any, exp: bool) -> None:
    assert Provide(dep).has_async_generator_dependency is exp


def test_raises_when_dependency_is_not_callable() -> None:
    with pytest.raises(ImproperlyConfiguredException):
        Provide(123)  # type: ignore[arg-type]


def test_raises_when_dependency_without_provide_is_not_callable() -> None:
    @get("/", dependencies={"value": 123})  # type: ignore[dict-item]
    async def handler(value: NamedDependency[Any]) -> None:
        return None

    with pytest.raises(ImproperlyConfiguredException, match="Provider dependency must be a callable value"):
        Litestar([handler])


@pytest.mark.parametrize(
    ("dep",),
    [
        (generator_func,),
        (async_generator_func,),
    ],
)
def test_raises_when_generator_dependency_is_cached(dep: Any) -> None:
    with pytest.raises(ImproperlyConfiguredException):
        Provide(dep, use_cache=True)


@pytest.mark.asyncio
async def test_stateful_sync_generator_with_cleanup() -> None:
    """Verify that sync stateful callable instances maintain state and execute cleanup."""
    factory = SyncGeneratorCallable()
    provide = Provide(factory, sync_to_thread=None)

    # Sanity check for detection
    assert provide.has_sync_generator_dependency is True
    assert provide.has_async_generator_dependency is False

    # First call
    gen1 = await provide()
    assert isinstance(gen1, Generator)

    session1 = next(gen1)
    assert session1 == 1
    assert factory.call_count == 1
    assert factory.cleanup_count == 0

    # Second call (state should be maintained)
    gen2 = await provide()
    assert isinstance(gen2, Generator)

    session2 = next(gen2)
    assert session2 == 2
    assert factory.call_count == 2
    assert factory.cleanup_count == 0

    # Cleanup first generator
    with pytest.raises(StopIteration):
        next(gen1)
    assert factory.cleanup_count == 1

    # Cleanup second generator
    with pytest.raises(StopIteration):
        next(gen2)
    assert factory.cleanup_count == 2


@pytest.mark.asyncio
async def test_stateful_async_generator_with_cleanup() -> None:
    """Verify that async stateful callable instances maintain state and execute cleanup."""
    factory = AsyncGeneratorCallable()
    provide = Provide(factory, sync_to_thread=None)

    # Sanity check for detection
    assert provide.has_sync_generator_dependency is False
    assert provide.has_async_generator_dependency is True

    # First call
    gen1 = await provide()
    assert isinstance(gen1, AsyncGenerator)

    session1 = await gen1.__anext__()
    assert session1 == 1
    assert factory.call_count == 1
    assert factory.cleanup_count == 0

    # Second call (state should be maintained)
    gen2 = await provide()
    assert isinstance(gen2, AsyncGenerator)

    session2 = await gen2.__anext__()
    assert session2 == 2
    assert factory.call_count == 2
    assert factory.cleanup_count == 0

    # Cleanup first generator
    with pytest.raises(StopAsyncIteration):
        await gen1.__anext__()
    assert factory.cleanup_count == 1

    # Cleanup second generator
    with pytest.raises(StopAsyncIteration):
        await gen2.__anext__()
    assert factory.cleanup_count == 2


def test_bound_async_generator_method_detection() -> None:
    """Test that bound methods which are async generators are correctly detected.

    Regression test for: https://github.com/litestar-org/litestar/issues/4596
    """

    class Config:
        async def provide_data(self) -> AsyncGenerator[str, None]:
            yield "data"

    config = Config()
    provide = Provide(dependency=config.provide_data, sync_to_thread=None)

    # Should correctly detect as async generator
    assert provide.has_async_generator_dependency is True
    assert provide.has_sync_generator_dependency is False
    # Async generators are treated as sync callable (no await needed when calling)
    assert provide.has_sync_callable is True


def test_bound_sync_generator_method_detection() -> None:
    """Test that bound methods which are sync generators are correctly detected."""

    class Config:
        def provide_data(self) -> Generator[str, None, None]:
            yield "data"

    config = Config()
    provide = Provide(dependency=config.provide_data, sync_to_thread=None)

    # Should correctly detect as sync generator
    assert provide.has_sync_generator_dependency is True
    assert provide.has_async_generator_dependency is False
    # Sync generators are treated as sync callables
    assert provide.has_sync_callable is True
