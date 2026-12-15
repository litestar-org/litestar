# pyright: reportUnnecessaryTypeIgnoreComment=false

import pathlib
from collections.abc import AsyncGenerator, Generator
from typing import Any

import aiohttp
import pytest
from fsspec.implementations.http import HTTPFileSystem
from fsspec.implementations.local import LocalFileSystem

from litestar.file_system import (
    BaseFileSystem,
    BaseLocalFileSystem,
    FileSystemRegistry,
    FsspecAsyncWrapper,
    FsspecSyncWrapper,
    LinkableFileSystem,
    maybe_wrap_fsspec_file_system,
)


class PatchedHTTPFileSystem(HTTPFileSystem):  # type: ignore[misc]
    async def _cat_file(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await super()._cat_file(*args, **kwargs)
        except aiohttp.ClientResponseError as exc:
            # this is an implementation specific error case; we expect most file systems
            # to return an empty byte-string when trying to read beyond the limits of
            # the file
            if exc.status == 416:
                return b""
            raise exc


@pytest.fixture(scope="session")
def tmp_dir(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    return tmp_path_factory.mktemp("test")


@pytest.fixture(scope="session")
def http_server_port() -> int:
    return 8187


@pytest.fixture(scope="session")
def file_path(tmp_dir: pathlib.Path) -> pathlib.Path:
    path = tmp_dir / "test.txt"
    path.write_bytes(b"0123456789")
    return path


@pytest.fixture(scope="session")
def file(file_path: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(file_path.name)


@pytest.fixture()
def local_fs(monkeypatch: pytest.MonkeyPatch, file_path: pathlib.Path) -> BaseLocalFileSystem:
    monkeypatch.chdir(file_path.parent)
    return BaseLocalFileSystem()


@pytest.fixture()
def fsspec_local_fs(monkeypatch: pytest.MonkeyPatch, file_path: pathlib.Path) -> BaseFileSystem:
    monkeypatch.chdir(file_path.parent)
    return FsspecSyncWrapper(LocalFileSystem())


@pytest.fixture(scope="session")
def setup_http_server(
    tmp_dir: pathlib.Path,
    file_path: pathlib.Path,
) -> Generator[None, None, None]:
    server_file_path = (pathlib.Path(__file__).parent.parent / "nginx_test_files").joinpath(file_path.name)
    server_file_path.write_bytes(file_path.read_bytes())
    yield
    server_file_path.unlink()


@pytest.fixture()
def http_server(
    file_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    nginx_service: None,
    setup_http_server: None,
) -> None:
    monkeypatch.chdir(file_path.parent)


@pytest.fixture()
async def http_fs(
    tmp_path: pathlib.Path, http_server: None, http_server_port: int
) -> AsyncGenerator[BaseFileSystem, None]:
    client = aiohttp.ClientSession(f"http://127.0.0.1:{http_server_port}")

    async def get_client(**kwargs: Any) -> aiohttp.ClientSession:
        return client

    fs = PatchedHTTPFileSystem(get_client=get_client, asynchronous=True)
    yield FsspecAsyncWrapper(fs)
    await client.close()


@pytest.fixture(
    params=[
        "local_fs",
        "fsspec_local_fs",
        # there's a bug in the fs with handling the aiohttp session that can cause a warning
        # to be emitted due to improper resource closing. we can't really handle this here
        pytest.param("http_fs", marks=[pytest.mark.flaky(reruns=10), pytest.mark.xdist_group("nginx")]),
    ]
)
def fs_name(request: pytest.FixtureRequest) -> str:
    return request.param  # type: ignore[no-any-return]


@pytest.fixture()
def fs(fs_name: str, request: pytest.FixtureRequest) -> BaseFileSystem:
    return request.getfixturevalue(fs_name)  # type: ignore[no-any-return]


async def test_read_bytes(fs: BaseFileSystem, file: pathlib.Path) -> None:
    content = await fs.read_bytes(file)
    assert content == file.read_bytes()


async def test_read_bytes_offset(fs: BaseFileSystem, file: pathlib.Path) -> None:
    content = await fs.read_bytes(file, start=1)
    assert content == file.read_bytes()[1:]


async def test_read_bytes_end(fs: BaseFileSystem, file: pathlib.Path) -> None:
    content = await fs.read_bytes(file, end=4)
    assert content == file.read_bytes()[:4]


async def test_read_bytes_start_end(fs: BaseFileSystem, file: pathlib.Path) -> None:
    content = await fs.read_bytes(file, start=1, end=5)
    assert content == file.read_bytes()[1:5]


@pytest.mark.parametrize("chunksize", [1, 5, 100])
async def test_read_iter(fs: BaseFileSystem, file: pathlib.Path, chunksize: int) -> None:
    content = b"".join([c async for c in fs.iter(file, chunksize=chunksize)])
    assert content == file.read_bytes()


@pytest.mark.parametrize("chunksize", [1, 5, 100])
async def test_iter_offset(fs: BaseFileSystem, file: pathlib.Path, chunksize: int) -> None:
    content = b"".join([c async for c in fs.iter(file, chunksize=chunksize, start=1)])
    assert content == file.read_bytes()[1:]


@pytest.mark.parametrize("chunksize", [1, 5, 100])
async def test_iter_end(fs: BaseFileSystem, file: pathlib.Path, chunksize: int) -> None:
    content = b"".join([c async for c in fs.iter(file, chunksize=chunksize, end=4)])
    assert content == file.read_bytes()[:4]


@pytest.mark.parametrize("chunksize", [1, 5, 100])
async def test_iter_start_end(fs: BaseFileSystem, file: pathlib.Path, chunksize: int) -> None:
    content = b"".join([c async for c in fs.iter(file, chunksize=chunksize, start=1, end=5)])
    assert content == file.read_bytes()[1:5]


async def test_info(fs: BaseFileSystem, fs_name: str, file: pathlib.Path) -> None:
    info = await fs.info(file)
    assert not info.get("is_symlink")

    if fs_name != "http_fs":
        # mtime not supported on http fs
        assert info.get("mtime") == file.stat().st_mtime

    assert pathlib.Path(info["name"]).name == file.name
    assert info.get("size") == 10
    assert info.get("type") == "file"


def test_registry_get() -> None:
    fs = BaseLocalFileSystem()
    registry = FileSystemRegistry({"my_fs": fs})
    assert registry.get("my_fs") is fs
    assert registry.get("something") is None
    assert registry["my_fs"] is fs
    with pytest.raises(KeyError):
        registry["something"]


def test_registry_default() -> None:
    fs = BaseLocalFileSystem()
    registry = FileSystemRegistry(default=fs)
    assert registry.default is fs

    assert isinstance(FileSystemRegistry().default, BaseLocalFileSystem)


@pytest.mark.parametrize(
    "fs, expected_fs",
    [
        (BaseLocalFileSystem(), BaseLocalFileSystem),
        (LocalFileSystem(), FsspecSyncWrapper),
        (HTTPFileSystem(), FsspecAsyncWrapper),
    ],
)
def test_maybe_wrap_fsspec_file_system(fs: Any, expected_fs: type[BaseFileSystem]) -> None:
    assert isinstance(maybe_wrap_fsspec_file_system(fs), expected_fs)


def test_register_as_linkable_keeps_fsspec_local_resolver_first(monkeypatch: pytest.MonkeyPatch) -> None:
    class SubLocalFileSystem(LocalFileSystem):  # type: ignore[misc]
        pass

    async def resolver(fs: Any, path: Any) -> str:
        return str(path)

    monkeypatch.setattr(LinkableFileSystem, "_registry", {})
    LinkableFileSystem.register_as_linkable(SubLocalFileSystem, resolver)

    assert list(LinkableFileSystem._registry) == [LocalFileSystem, SubLocalFileSystem]
    local_resolver = LinkableFileSystem.get_symlink_resolver(LocalFileSystem())
    assert local_resolver is not None
    assert LinkableFileSystem.get_symlink_resolver(SubLocalFileSystem()) is local_resolver


def test_get_symlink_resolver_keeps_user_registered_fsspec_local_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolver(fs: Any, path: Any) -> str:
        return str(path)

    monkeypatch.setattr(LinkableFileSystem, "_registry", {})
    LinkableFileSystem.register_as_linkable(LocalFileSystem, resolver)

    assert LinkableFileSystem.get_symlink_resolver(LocalFileSystem()) is resolver
    assert LinkableFileSystem.get_symlink_resolver(FsspecSyncWrapper(LocalFileSystem())) is resolver
