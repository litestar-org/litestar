import json
from collections.abc import Callable
from typing import Any

import pytest
from click.testing import CliRunner, Result

from litestar.cli._utils import LitestarExtensionGroup
from litestar.cli.commands.check import check_group
from tests.unit.test_cli.conftest import CreateAppFileFixture

APP = """
from litestar import Litestar, Router, get
from litestar.exceptions import NotFoundException
from litestar.plugins import CheckFinding, CheckPlugin, CLIPlugin


class MyCheck(CheckPlugin):
    check_name = "mine"

    def check(self, app):
        \"\"\"Check my things.\"\"\"
        for route in app.routes:
            for handler in route.route_handlers:
                if handler.include_in_schema:
                    yield CheckFinding(
                        code="mine.warn",
                        message="is [bad]",
                        level="warning",
                        route_handler=handler,
                        file="x.py",
                        line=3,
                    )


class UndocumentedCheck(CheckPlugin):
    check_name = "undocumented"

    def check(self, app):
        if app.debug:
            yield CheckFinding(code="undocumented.error", message="is broken", level="error")


@get("/one", sync_to_thread=False)
def one() -> None: ...


@get("/two", sync_to_thread=False)
def two() -> None: ...


@get("/three", sync_to_thread=False)
def three() -> None: ...


@get("/raising", sync_to_thread=False)
def raising() -> None:
    raise NotFoundException


def create(*route_handlers, debug=False, plugins=()):
    return Litestar(route_handlers, debug=debug, plugins=[MyCheck(), UndocumentedCheck(), *plugins])
"""

NO_FINDINGS = "create()"
WARNING = "create(one)"
ERROR = "create(debug=True)"
WARNING_AND_ERROR = "create(one, debug=True)"

InvokeCheck = Callable[..., Result]


@pytest.fixture
def invoke_check(
    runner: CliRunner, create_app_file: CreateAppFileFixture, root_command: LitestarExtensionGroup
) -> InvokeCheck:
    def invoke(app: str, *args: str, **kwargs: Any) -> Result:
        create_app_file("check_app.py", content=f"{APP}\n\napp = {app}\n")
        return runner.invoke(root_command, ["--app", "check_app:app", "check", *args], **kwargs)

    return invoke


def test_help_lists_checks(invoke_check: InvokeCheck) -> None:
    result = invoke_check(NO_FINDINGS, "--help")

    assert result.exit_code == 0
    for text in ("all", "openapi", "mine", "Check my things.", "undocumented"):
        assert text in result.stdout
    assert "Return the problems found" not in result.stdout


@pytest.mark.usefixtures("tmp_project_dir")
def test_without_app(runner: CliRunner, root_command: LitestarExtensionGroup) -> None:
    result = runner.invoke(root_command, ["check", "--help"])

    assert result.exit_code == 0
    assert "Run all checks." in result.stdout
    assert "openapi" not in result.stdout


@pytest.mark.usefixtures("tmp_project_dir")
@pytest.mark.parametrize("name", ["all", "openapi"])
def test_check_without_app(runner: CliRunner, root_command: LitestarExtensionGroup, name: str) -> None:
    result = runner.invoke(root_command, ["check", name])

    assert result.exit_code == 1
    assert "Could not find" in result.output


def test_unknown_check(invoke_check: InvokeCheck) -> None:
    result = invoke_check(NO_FINDINGS, "unknown")

    assert result.exit_code == 2
    assert "No such command" in result.output


def test_single_check(invoke_check: InvokeCheck) -> None:
    result = invoke_check(WARNING_AND_ERROR, "mine")

    assert "mine.warn" in result.stdout
    assert "undocumented.error" not in result.stdout


def test_terminal_output(invoke_check: InvokeCheck) -> None:
    result = invoke_check(WARNING_AND_ERROR, "all")

    assert result.stdout == (
        "x.py:3: warning mine.warn is [bad]: check_app.one\n"
        "error undocumented.error is broken\n"
        "Found 1 error and 1 warning.\n"
    )


def test_terminal_groups_handlers(invoke_check: InvokeCheck) -> None:
    result = invoke_check("create(one, two, three)", "mine")

    assert result.stdout == (
        "x.py:3: warning mine.warn is [bad]: check_app.one, check_app.two and 1 more\nFound 0 errors and 3 warnings.\n"
    )


def test_handler_with_several_paths_is_reported_once(invoke_check: InvokeCheck) -> None:
    result = invoke_check('create(get(["/a", "/b"], sync_to_thread=False)(one.fn))', "mine")

    assert "Found 0 errors and 1 warning." in result.stdout


def test_no_findings(invoke_check: InvokeCheck) -> None:
    result = invoke_check(NO_FINDINGS, "all")

    assert result.exit_code == 0
    assert result.stdout == "No problems found.\n"


def test_json_output(invoke_check: InvokeCheck) -> None:
    result = invoke_check("create(one, two, debug=True)", "all", "--format", "json")

    warning = {"code": "mine.warn", "level": "warning", "message": "is [bad]", "file": "x.py", "line": 3}
    assert json.loads(result.stdout) == {
        "findings": [
            {**warning, "route_handler": "check_app.one"},
            {**warning, "route_handler": "check_app.two"},
            {
                "code": "undocumented.error",
                "level": "error",
                "message": "is broken",
                "route_handler": None,
                "file": None,
                "line": None,
            },
        ]
    }


@pytest.mark.parametrize(
    "app, fail_on, exit_code",
    [
        (WARNING, "error", 0),
        (WARNING, "warning", 1),
        (ERROR, "error", 1),
        (ERROR, "warning", 1),
    ],
)
def test_exit_code(invoke_check: InvokeCheck, app: str, fail_on: str, exit_code: int) -> None:
    assert invoke_check(app, "all", "--fail-on", fail_on).exit_code == exit_code


def test_command_added_by_cli_plugin(invoke_check: InvokeCheck, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check_group, "commands", {})
    app = """create(plugins=[type("ExtendingPlugin", (CLIPlugin,), {
        "on_cli_init": lambda self, cli: cli.commands["check"].command("extra")(lambda: print("extra ran"))
    })()])"""

    assert invoke_check(app, "extra").stdout == "extra ran\n"


def test_does_not_fail_on_warnings_by_default(invoke_check: InvokeCheck) -> None:
    assert invoke_check(WARNING, "all").exit_code == 0


@pytest.mark.parametrize(
    "args, env, output",
    [
        (["--ignore", "mine.warn", "--ignore", "undocumented.error"], {}, "No problems found."),
        ([], {"LITESTAR_CHECK_IGNORE": "mine.warn,undocumented.error"}, "No problems found."),
        (["--ignore", "unknown"], {}, "Found 1 error and 1 warning."),
    ],
)
def test_ignore(invoke_check: InvokeCheck, args: list[str], env: dict[str, str], output: str) -> None:
    result = invoke_check(WARNING_AND_ERROR, "all", *args, env=env)

    assert output in result.stdout


@pytest.mark.parametrize(
    "handler, output",
    [
        ('get("/", opt={"check_ignore": ["mine.warn"]})(one.fn)', "No problems found."),
        ('Router("/", route_handlers=[one], opt={"check_ignore": ["mine.warn"]})', "No problems found."),
        (
            'Router("/", route_handlers=[get("/", opt={"check_ignore": []})(one.fn)], opt={"check_ignore": ["mine.warn"]})',
            "Found 0 errors and 1 warning.",
        ),
    ],
    ids=["handler", "router", "handler_replaces_router"],
)
def test_check_ignore_opt(invoke_check: InvokeCheck, handler: str, output: str) -> None:
    assert output in invoke_check(f"create({handler})", "mine").stdout


@pytest.mark.parametrize("name", ["all", "mine"])
def test_name_collision(invoke_check: InvokeCheck, name: str) -> None:
    result = invoke_check(f'create(plugins=[type("CollidingCheck", (MyCheck,), {{"check_name": "{name}"}})()])', "all")

    assert result.exit_code == 1
    assert "CollidingCheck" in result.output


def test_check_name_is_required(invoke_check: InvokeCheck) -> None:
    result = invoke_check('create(plugins=[type("NamelessCheck", (MyCheck,), {"check_name": None})()])', "all")

    assert result.exit_code == 1
    assert "NamelessCheck does not set a 'check_name'" in result.output


@pytest.mark.parametrize("args, exit_code", [([], 0), (["--fail-on", "warning"], 1)])
def test_undocumented_exit_code(invoke_check: InvokeCheck, args: list[str], exit_code: int) -> None:
    result = invoke_check("create(raising)", "openapi", *args)

    assert "check_app.py:" in result.stdout
    assert "openapi.undocumented-response" in result.stdout
    assert result.exit_code == exit_code
