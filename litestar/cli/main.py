# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from pathlib import Path

try:
    import rich_click as click
except ImportError:
    import click  # type: ignore[no-redef]

from click import Path as ClickPath

from ._utils import LitestarEnv, LitestarExtensionGroup
from .commands import core, schema, sessions

__all__ = ("litestar_group",)


@click.group(cls=LitestarExtensionGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--app", "app_path", help="Module path to a Litestar application", is_eager=True)
@click.option(
    "--app-dir",
    help="Look for APP in the specified directory, by adding this to the PYTHONPATH. Defaults to the current working directory.",
    default=None,
    type=ClickPath(dir_okay=True, file_okay=False, path_type=Path),
    show_default=False,
    is_eager=True,
)
@click.option(
    "--env-file",
    "env_files",
    help="Load environment variables from this file instead of the default '.env' file. Can be given multiple times, "
    "later files take precedence. Variables already set in the environment are not overridden. "
    "Requires 'python-dotenv'.",
    multiple=True,
    type=ClickPath(dir_okay=False, file_okay=True, exists=True, path_type=Path),
    is_eager=True,
)
@click.option(
    "--no-env-file",
    help="Do not load environment variables from the default '.env' file.",
    is_flag=True,
    default=False,
    is_eager=True,
)
@click.pass_context
def litestar_group(
    ctx: click.Context,
    app_path: str | None,
    app_dir: Path | None = None,
    env_files: tuple[Path, ...] = (),
    no_env_file: bool = False,
) -> None:
    """Litestar CLI.

    The application will be automatically discovered if it's in one of these
    canonical paths: 'app.py', 'app/', 'application.py' or 'application/'.
    Submodules within 'app/' and 'application/' directories are also scanned.
    When auto-discovering application factories, functions with the name
    'create_app' are considered, or functions that are annotated as returning
    a 'Litestar' instance.

    Alternatively, the application can be specified explicitly via the '--app' option
    ('litestar --app=<module name>.<submodule>:<app instance or factory>') or the
    'LITESTAR_APP' environment variable of the same name.
    """
    if ctx.obj is None:  # env has not been loaded yet, so we can lazy load it
        ctx.obj = lambda: LitestarEnv.from_env(
            app_path, app_dir=app_dir, env_files=env_files, load_default_env_file=not no_env_file
        )


# add sub commands here

litestar_group.add_command(core.info_command)  # pyright: ignore[reportArgumentType]
litestar_group.add_command(core.run_command)  # pyright: ignore[reportArgumentType]
litestar_group.add_command(core.routes_command)  # pyright: ignore[reportArgumentType]
litestar_group.add_command(core.version_command)  # pyright: ignore[reportArgumentType]
litestar_group.add_command(sessions.sessions_group)
litestar_group.add_command(schema.schema_group)
litestar_group.add_command(core.shell_command)  # pyright: ignore[reportArgumentType]
