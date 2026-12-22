# pyright: reportUnnecessaryTypeIgnoreComment=false

import json
from dataclasses import replace
from typing import TYPE_CHECKING

try:
    import rich_click as click
except ImportError:
    import click  # type: ignore[no-redef]

from click.types import StringParamType

from litestar import Litestar
from litestar.cli._utils import LitestarCLIException, LitestarEnv, LitestarGroup, _inject_args

if TYPE_CHECKING:
    from litestar.plugins import CheckFinding, CheckPlugin

__all__ = ("check_group",)


class _CommaSplittedCode(StringParamType):
    envvar_list_splitter = ","


def _get_checks(app: Litestar) -> "dict[str, CheckPlugin]":
    checks: dict[str, CheckPlugin] = {}
    for plugin in app.plugins.check:
        if plugin.check_name == "all" or plugin.check_name in checks:
            raise LitestarCLIException(
                f"The check name {plugin.check_name!r} of {type(plugin).__name__} is already in use"
            )
        checks[plugin.check_name] = plugin
    return checks


def _is_ignored(finding: "CheckFinding", ignore: tuple[str, ...]) -> bool:
    return finding.code in ignore or (
        finding.route_handler is not None and finding.code in finding.route_handler.opt.get("check_ignore", ())
    )


def _findings_to_json(findings: "list[CheckFinding]") -> str:
    result = [
        {
            "code": finding.code,
            "level": finding.level,
            "message": finding.message,
            "handler": str(finding.route_handler) if finding.route_handler else None,
            "file": finding.file,
            "line": finding.line,
        }
        for finding in findings
    ]
    return json.dumps({"findings": result}, indent=2)


def _findings_to_text(findings: "list[CheckFinding]") -> str:
    if not findings:
        return "No problems found."

    handlers_by_problem: dict[CheckFinding, list[str]] = {}
    for finding in findings:
        handlers = handlers_by_problem.setdefault(replace(finding, route_handler=None), [])
        if finding.route_handler:
            handlers.append(str(finding.route_handler))

    lines = []
    for problem, handlers in handlers_by_problem.items():
        level = click.style(problem.level, fg="red" if problem.level == "error" else "yellow")
        text = f"{level} {problem.code} {problem.message}"
        place = ":".join(str(part) for part in (problem.file, problem.line) if part is not None)
        if place:
            text = f"{place}: {text}"
        if handlers:
            text = f"{text}: {', '.join(handlers[:2])}"
        if len(handlers) > 2:
            text = f"{text} and {len(handlers) - 2} more"
        lines.append(text)

    errors = sum(finding.level == "error" for finding in findings)
    warnings = len(findings) - errors
    lines.append(
        f"Found {errors} error{'' if errors == 1 else 's'} and {warnings} warning{'' if warnings == 1 else 's'}."
    )
    return "\n".join(lines)


def _create_command(name: str, help_text: str | None = None) -> click.Command:
    @click.command(name=name, help=help_text)
    @click.option(
        "--format",
        "output_format",
        help="Output format",
        type=click.Choice(["terminal", "json"]),
        default="terminal",
        show_default=True,
    )
    @click.option(
        "--ignore",
        help="Code of the findings to ignore. Can be given multiple times.",
        type=_CommaSplittedCode(),
        multiple=True,
        envvar="LITESTAR_CHECK_IGNORE",
        show_envvar=True,
    )
    @click.option(
        "--fail-on",
        help="Lowest level of a finding that makes the command exit with status 1",
        type=click.Choice(["error", "warning"]),
        default="error",
        show_default=True,
    )
    @_inject_args
    def command(app: Litestar, ctx: click.Context, output_format: str, ignore: tuple[str, ...], fail_on: str) -> None:
        checks = _get_checks(app)
        found = (
            finding
            for check in (checks.values() if name == "all" else [checks[name]])
            for finding in check.check(app)
            if not _is_ignored(finding, ignore)
        )
        findings = list(dict.fromkeys(found))
        click.echo(_findings_to_json(findings) if output_format == "json" else _findings_to_text(findings))
        ctx.exit(int(any(finding.level in {"error", fail_on} for finding in findings)))

    return command


class _CheckGroup(LitestarGroup):
    def list_commands(self, ctx: click.Context) -> list[str]:
        checks = _get_checks(ctx.obj.app) if isinstance(ctx.obj, LitestarEnv) else {}
        return ["all", *checks]

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if cmd_name == "all":
            return _create_command(cmd_name, "Run all checks.")
        if not isinstance(ctx.obj, LitestarEnv):
            return _create_command(cmd_name)
        if check := _get_checks(ctx.obj.app).get(cmd_name):
            return _create_command(cmd_name, check.check.__doc__)
        return None


@click.group(cls=_CheckGroup, name="check")
def check_group() -> None:
    """Check the application for problems."""
