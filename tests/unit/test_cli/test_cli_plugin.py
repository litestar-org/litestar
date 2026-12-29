import pytest
from click.testing import CliRunner

import litestar.cli
from litestar.cli._utils import LitestarExtensionGroup
from tests.unit.test_cli.conftest import CreateAppFileFixture

APPLICATION_WITH_CLI_PLUGIN = """
from litestar import Litestar
from litestar.plugins import CLIPlugin

class MyCLIPlugin(CLIPlugin):
    def on_cli_init(self, cli):
        @cli.command()
        def mycommand(app: Litestar):
            \"\"\"Description of plugin command\"\"\"
            print(f"App is loaded: {app is not None}")

app = Litestar(plugins=[MyCLIPlugin()])
"""


def test_basic_command(
    runner: CliRunner,
    create_app_file: CreateAppFileFixture,
    root_command: LitestarExtensionGroup,
) -> None:
    app_file = create_app_file("command_test_app.py", content=APPLICATION_WITH_CLI_PLUGIN)
    result = runner.invoke(root_command, ["--app", f"{app_file.stem}:app", "mycommand"])

    assert not result.exception
    assert "App is loaded: True" in result.output


def test_plugin_command_appears_in_help_message(
    runner: CliRunner,
    create_app_file: CreateAppFileFixture,
    root_command: LitestarExtensionGroup,
) -> None:
    app_file = create_app_file("command_test_app.py", content=APPLICATION_WITH_CLI_PLUGIN)
    result = runner.invoke(root_command, ["--app", f"{app_file.stem}:app", "--help"])

    assert not result.exception
    assert "mycommand" in result.output
    assert "Description of plugin command" in result.output


def test_format_help_loads_plugins_before_rendering(
    runner: CliRunner,
    create_app_file: CreateAppFileFixture,
    root_command: LitestarExtensionGroup,
) -> None:
    """Test that format_help method correctly loads plugins before rendering help.

    This specifically tests the fix for rich-click where format_help was called
    before _prepare(), causing plugin commands to not appear in help output.
    """
    app_file = create_app_file("format_help_test_app.py", content=APPLICATION_WITH_CLI_PLUGIN)

    # Test by invoking help which internally calls format_help
    result = runner.invoke(root_command, ["--app", f"{app_file.stem}:app", "--help"])

    # Ensure the command succeeded
    assert result.exit_code == 0, f"Command failed with output: {result.output}"

    # Verify that plugin commands are included in the help output
    assert "mycommand" in result.output, "Plugin command should appear in help output"
    assert "Description of plugin command" in result.output, "Plugin command description should appear in help output"

    # Additional verification: ensure the plugin command is in the Commands section
    lines = result.output.split("\n")
    commands_section_found = False
    for line in lines:
        if "Commands" in line:
            commands_section_found = True
        if commands_section_found and "mycommand" in line:
            break
    else:
        assert False, "Plugin command not found in Commands section of help output"


EXPECTED_CLI_EXPORTS = (
    "LitestarCLIException",
    "LitestarEnv",
    "LitestarGroup",
    "create_ssl_files",
    "litestar_group",
    "show_app_info",
    "validate_ssl_file_paths",
)

APPLICATION_WITH_RUN_OVERRIDE = """
import click
from litestar import Litestar
from litestar.cli import LitestarEnv, LitestarGroup
from litestar.plugins import CLIPlugin


class CustomServerPlugin(CLIPlugin):
    def on_cli_init(self, cli: LitestarGroup) -> None:
        @cli.command(name="run")
        def custom_run(app: Litestar, env: LitestarEnv) -> None:
            click.echo(f"custom-server-running:{app is env.app}")


app = Litestar(plugins=[CustomServerPlugin()])
"""


@pytest.mark.parametrize("export_name", EXPECTED_CLI_EXPORTS)
def test_cli_public_export_available(export_name: str) -> None:
    """Verify each public CLI helper is listed in ``litestar.cli.__all__`` and importable."""
    assert export_name in litestar.cli.__all__
    assert getattr(litestar.cli, export_name) is not None


def test_cli_plugin_can_override_run_with_public_helpers(
    runner: CliRunner,
    create_app_file: CreateAppFileFixture,
    root_command: LitestarExtensionGroup,
) -> None:
    """Verify a CLI plugin can override ``run`` using only public ``litestar.cli`` helpers."""
    app_file = create_app_file("custom_run_app.py", content=APPLICATION_WITH_RUN_OVERRIDE)
    result = runner.invoke(root_command, ["--app", f"{app_file.stem}:app", "run"])

    assert result.exception is None
    assert result.exit_code == 0
    assert result.output.splitlines() == ["custom-server-running:True"]
