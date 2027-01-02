import os
import sys
from pathlib import Path

import dotenv
import pytest
from _pytest.monkeypatch import MonkeyPatch
from click import ClickException
from click.testing import CliRunner
from pytest_mock import MockerFixture

from litestar import Litestar
from litestar.cli._utils import LitestarCLIException, LitestarEnv, _path_to_dotted_path
from litestar.cli.main import litestar_group

from .conftest import CreateAppFileFixture

pytestmark = pytest.mark.xdist_group("cli_autodiscovery")


def test_litestar_env_from_env_port(monkeypatch: MonkeyPatch, app_file: Path) -> None:
    env = LitestarEnv.from_env(f"{app_file.stem}:app")
    assert env.port is None

    monkeypatch.setenv("LITESTAR_PORT", "7000")
    env = LitestarEnv.from_env(f"{app_file.stem}:app")
    assert env.port == 7000


def test_litestar_env_from_env_host(monkeypatch: MonkeyPatch, app_file: Path) -> None:
    env = LitestarEnv.from_env(f"{app_file.stem}:app")
    assert env.host is None

    monkeypatch.setenv("LITESTAR_HOST", "0.0.0.0")
    env = LitestarEnv.from_env(f"{app_file.stem}:app")
    assert env.host == "0.0.0.0"


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("app.py", id="app_file"),
        pytest.param("application.py", id="application_file"),
        pytest.param("app/main.py", id="app_module"),
        pytest.param("app/any_name.py", id="app_module_random"),
        pytest.param("application/another_random_name.py", id="application_module_random"),
    ],
)
def test_env_from_env_autodiscover_from_files(
    path: str, app_file_content: str, app_file_app_name: str, create_app_file: CreateAppFileFixture
) -> None:
    directory = None
    if "/" in path:
        directory, path = path.split("/", 1)

    tmp_file_path = create_app_file(file=path, directory=directory, content=app_file_content)
    env = LitestarEnv.from_env(None)

    dotted_path = _path_to_dotted_path(tmp_file_path.relative_to(Path.cwd()))

    assert isinstance(env.app, Litestar)

    print("parent directory content: %s", list(tmp_file_path.parent.iterdir()))  # noqa: T201
    assert env.app_path == f"{dotted_path}:{app_file_app_name}"


@pytest.mark.parametrize(
    "module_name,app_file",
    [
        ("app", "main.py"),
        ("application", "main.py"),
        ("app", "anything.py"),
        ("application", "anything.py"),
    ],
)
def test_env_from_env_autodiscover_from_module(
    module_name: str,
    app_file: str,
    app_file_content: str,
    app_file_app_name: str,
    create_app_file: CreateAppFileFixture,
) -> None:
    create_app_file(
        file=app_file,
        directory=module_name,
        content=app_file_content,
        init_content=f"from .{app_file.split('.', maxsplit=1)[0]} import {app_file_app_name}",
    )
    env = LitestarEnv.from_env(None)

    assert isinstance(env.app, Litestar)
    assert env.app_path == f"{module_name}:{app_file_app_name}"


@pytest.mark.parametrize("path", [".app.py", "_app.py", ".application.py", "_application.py"])
def test_env_from_env_autodiscover_from_files_ignore_paths(
    path: str, app_file_content: str, create_app_file: CreateAppFileFixture
) -> None:
    create_app_file(file=path, directory=None, content=app_file_content)

    with pytest.raises(ClickException):
        LitestarEnv.from_env(None)


def test_env_from_env_autodiscover_skips_unresolvable_type_hints(
    create_app_file: CreateAppFileFixture,
) -> None:
    """Modules picked up during autodiscovery may define callables whose annotations
    reference names that only exist under ``TYPE_CHECKING`` in their *defining* module
    (e.g. ``litestar.connection.Request``, whose ``scope`` attribute is annotated with
    ``Scope``, only imported for type checking in ``litestar/connection/base.py``).

    Resolving these while probing the module for an app factory used to raise a
    ``NameError`` and abort autodiscovery entirely, even though the offending callable
    has nothing to do with the actual factory. See https://github.com/litestar-org/litestar/issues/3895
    """
    tmp_file_path = create_app_file(
        file="app.py",
        content="""
from litestar import Litestar, Request


def any_name() -> Litestar:
    return Litestar([])
""",
    )
    env = LitestarEnv.from_env(None)

    dotted_path = _path_to_dotted_path(tmp_file_path.relative_to(Path.cwd()))

    assert isinstance(env.app, Litestar)
    assert env.app_path == f"{dotted_path}:any_name"


@pytest.mark.parametrize("use_file_in_app_path", [True, False])
def test_env_using_app_dir(
    app_file_content: str, app_file_app_name: str, create_app_file: CreateAppFileFixture, use_file_in_app_path: bool
) -> None:
    app_file = "main.py"
    app_file_without_extension = app_file.split(".", maxsplit=1)[0]
    tmp_file_path = create_app_file(
        file=app_file,
        directory="src",
        content=app_file_content,
        subdir=f"litestar_test_{app_file_app_name}",
        init_content=f"from .{app_file_without_extension} import {app_file_app_name}",
    )
    app_path_components = [f"litestar_test_{app_file_app_name}"]
    if use_file_in_app_path:
        app_path_components.append(app_file_without_extension)

    app_path = f"{'.'.join(app_path_components)}:{app_file_app_name}"
    env = LitestarEnv.from_env(app_path, app_dir=Path().cwd() / "src")

    dotted_path = _path_to_dotted_path(tmp_file_path.relative_to(Path.cwd()))

    assert isinstance(env.app, Litestar)
    dotted_path = dotted_path.replace("src.", "")
    if not use_file_in_app_path:
        dotted_path = dotted_path.replace(".main", "")
    assert env.app_path == f"{dotted_path}:{app_file_app_name}"


def test_litestar_env_from_env_loads_dotenv_file_from_cwd_parent(
    mocker: MockerFixture, app_file: Path, tmp_project_dir: Path
) -> None:
    mocker.patch.dict(os.environ)
    find_dotenv = mocker.spy(dotenv, "find_dotenv")
    (tmp_project_dir.parent / ".env").write_text("LITESTAR_PORT=7001\n")

    assert LitestarEnv.from_env(f"{app_file.stem}:app").port == 7001
    find_dotenv.assert_called_once_with(usecwd=True)


def test_litestar_env_from_env_loads_dotenv_file_from_app_dir(
    mocker: MockerFixture, monkeypatch: MonkeyPatch, app_file: Path, tmp_project_dir: Path, tmp_path: Path
) -> None:
    mocker.patch.dict(os.environ)
    (tmp_project_dir / ".env").write_text("LITESTAR_PORT=7001\n")
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    (other_dir / ".env").write_text("LITESTAR_PORT=7002\n")
    monkeypatch.chdir(other_dir)

    assert LitestarEnv.from_env(f"{app_file.stem}:app", app_dir=tmp_project_dir).port == 7001


def test_litestar_env_from_env_files(mocker: MockerFixture, app_file: Path, tmp_path: Path) -> None:
    mocker.patch.dict(os.environ, {"LITESTAR_HOST": "from-environment"})
    first = tmp_path / "first.env"
    first.write_text("LITESTAR_HOST=from-first\nLITESTAR_PORT=7001\nSOME_OTHER_VAR=foo\n")
    second = tmp_path / "second.env"
    second.write_text("LITESTAR_PORT=7002\nVAR_WITHOUT_VALUE\n")

    env = LitestarEnv.from_env(f"{app_file.stem}:app", env_files=[first, second])

    assert env.host == "from-environment"
    assert env.port == 7002
    assert os.environ["SOME_OTHER_VAR"] == "foo"
    assert "VAR_WITHOUT_VALUE" not in os.environ


def test_litestar_env_from_env_files_replace_default_env_file(
    mocker: MockerFixture, app_file: Path, tmp_path: Path
) -> None:
    mock_load_dotenv = mocker.patch("dotenv.load_dotenv")
    env_file = tmp_path / "custom.env"
    env_file.touch()

    LitestarEnv.from_env(f"{app_file.stem}:app", env_files=[env_file])

    mock_load_dotenv.assert_not_called()


@pytest.mark.parametrize("load_default_env_file", [True, False])
def test_litestar_env_from_env_default_env_file(
    mocker: MockerFixture, app_file: Path, load_default_env_file: bool
) -> None:
    mock_load_dotenv = mocker.patch("dotenv.load_dotenv")
    (app_file.parent / ".env").touch()

    LitestarEnv.from_env(f"{app_file.stem}:app", load_default_env_file=load_default_env_file)

    assert mock_load_dotenv.call_count == (1 if load_default_env_file else 0)


def test_litestar_env_from_env_files_without_dotenv(mocker: MockerFixture, app_file: Path, tmp_path: Path) -> None:
    mocker.patch.dict(sys.modules, {"dotenv": None})

    with pytest.raises(ClickException, match="python-dotenv") as exc_info:
        LitestarEnv.from_env(f"{app_file.stem}:app", env_files=[tmp_path / "custom.env"])

    assert not isinstance(exc_info.value, LitestarCLIException)


def test_cli_env_file_options(mocker: MockerFixture, app_file: Path, tmp_path: Path, runner: CliRunner) -> None:
    mocker.patch.dict(os.environ)
    mock_load_dotenv = mocker.patch("dotenv.load_dotenv")
    default_env_file = app_file.parent / ".env"
    default_env_file.touch()
    env_file = tmp_path / "custom.env"
    env_file.write_text("SOME_OTHER_VAR=foo\n")

    result = runner.invoke(litestar_group, ["--app", f"{app_file.stem}:app", "--env-file", str(env_file), "info"])
    assert result.exit_code == 0, result.output
    assert os.environ["SOME_OTHER_VAR"] == "foo"
    mock_load_dotenv.assert_not_called()

    result = runner.invoke(litestar_group, ["--app", f"{app_file.stem}:app", "--no-env-file", "info"])
    assert result.exit_code == 0, result.output
    mock_load_dotenv.assert_not_called()

    result = runner.invoke(litestar_group, ["--app", f"{app_file.stem}:app", "info"])
    assert result.exit_code == 0, result.output
    mock_load_dotenv.assert_called_once_with(default_env_file)
