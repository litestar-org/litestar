from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ("join_paths", "normalize_path")


def normalize_path(path: str) -> str:
    """Normalize a given path by ensuring it starts with a slash and does not end with a slash.

    Args:
        path: Path string

    Returns:
        Path string
    """
    path = path.strip("/")
    path = f"/{path}"
    # A str.replace loop is ~1.5-1.8x faster than re.sub when "//" is present and free on clean paths.
    # A single replace isn't enough: it only collapses pairs ("///" -> "//").
    while "//" in path:
        path = path.replace("//", "/")
    return path


def join_paths(paths: Iterable[str]) -> str:
    """Normalize and joins path fragments.

    Args:
        paths: An iterable of path fragments.

    Returns:
        A normalized joined path string.
    """
    return normalize_path("/".join(paths))
