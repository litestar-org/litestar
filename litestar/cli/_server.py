import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ("ServerInfo", "get_server_info")

_SERVER_ACTIVE_ENV = "LITESTAR_SERVER_ACTIVE"
_active_server_info_stack: "list[ServerInfo]" = []


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerInfo:
    """Resolved server bind and process metadata for an active ``litestar run`` invocation."""

    app_path: str | None = None
    is_app_factory: bool = False
    host: str | None = None
    port: int | None = None
    uds: str | None = None
    fd: int | None = None
    scheme: Literal["http", "https"] = "http"
    reload: bool = False
    workers: int = 1
    server: str | None = None

    def to_env(self) -> dict[str, str]:
        """Serialize server metadata to canonical ``LITESTAR_*`` environment variables.

        Returns:
            Mapping of environment variable names to string values.
        """
        env: dict[str, str] = {
            _SERVER_ACTIVE_ENV: "1",
            "LITESTAR_SERVER_SCHEME": self.scheme,
            "LITESTAR_WEB_CONCURRENCY": str(self.workers),
        }
        if self.app_path is not None:
            env["LITESTAR_APP"] = self.app_path
        if self.is_app_factory:
            env["LITESTAR_APP_IS_FACTORY"] = "1"
        if self.host is not None:
            env["LITESTAR_HOST"] = self.host
        if self.port is not None:
            env["LITESTAR_PORT"] = str(self.port)
        if self.uds is not None:
            env["LITESTAR_UNIX_DOMAIN_SOCKET"] = self.uds
        if self.fd is not None:
            env["LITESTAR_FILE_DESCRIPTOR"] = str(self.fd)
        if self.reload:
            env["LITESTAR_RELOAD"] = "1"
        if self.server is not None:
            env["LITESTAR_SERVER_BACKEND"] = self.server
        return env

    @classmethod
    def from_env(cls, environ: "Mapping[str, str] | None" = None) -> "ServerInfo | None":
        """Hydrate ``ServerInfo`` from process environment when running under a managed server.

        Returns ``None`` unless ``LITESTAR_SERVER_ACTIVE=1`` is present so unrelated
        ``.env`` entries (such as ``LITESTAR_PORT``) do not trigger false positives
        during tests or non-serving CLI commands.

        Args:
            environ: Optional mapping to inspect instead of ``os.environ``.

        Returns:
            Hydrated ``ServerInfo`` instance or ``None`` when no active server marker is set.
        """
        source = os.environ if environ is None else environ
        if source.get(_SERVER_ACTIVE_ENV) != "1":
            return None

        raw_port = source.get("LITESTAR_PORT")
        raw_fd = source.get("LITESTAR_FILE_DESCRIPTOR")
        raw_workers = source.get("LITESTAR_WEB_CONCURRENCY")
        raw_scheme = source.get("LITESTAR_SERVER_SCHEME")
        raw_reload = source.get("LITESTAR_RELOAD", "")
        scheme: Literal["http", "https"] = "https" if raw_scheme == "https" else "http"
        workers = int(raw_workers) if raw_workers and raw_workers.isdigit() and int(raw_workers) >= 1 else 1
        return cls(
            app_path=source.get("LITESTAR_APP") or None,
            is_app_factory=source.get("LITESTAR_APP_IS_FACTORY") == "1",
            host=source.get("LITESTAR_HOST") or None,
            port=int(raw_port) if raw_port and raw_port.isdigit() else None,
            uds=source.get("LITESTAR_UNIX_DOMAIN_SOCKET") or None,
            fd=int(raw_fd) if raw_fd and raw_fd.isdigit() else None,
            scheme=scheme,
            reload=raw_reload.lower() in {"1", "true", "yes"},
            workers=workers,
            server=source.get("LITESTAR_SERVER_BACKEND") or None,
        )


def _push_active_server_info(server_info: "ServerInfo") -> None:
    _active_server_info_stack.append(server_info)


def _pop_active_server_info() -> None:
    _active_server_info_stack.pop()


def get_server_info() -> "ServerInfo | None":
    """Return resolved server metadata for the active ``litestar run`` invocation.

    Returns the in-process :class:`ServerInfo` while inside :func:`~litestar.cli.server_lifespan`,
    falls back to :meth:`ServerInfo.from_env` in spawned worker subprocesses, and returns
    ``None`` outside ``litestar run``.

    Returns:
        The active :class:`ServerInfo`, or ``None``.
    """
    if _active_server_info_stack:
        return _active_server_info_stack[-1]
    return ServerInfo.from_env()
