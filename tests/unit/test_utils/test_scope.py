# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from typing import Any

import pytest

from litestar.datastructures import Headers
from litestar.utils.scope import get_header_from_scope
from litestar.utils.scope.state import CONNECTION_STATE_KEY, ScopeState


def test_from_scope_without_state() -> None:
    scope = {}  # type: ignore[var-annotated]
    state = ScopeState.from_scope(scope)  # type: ignore[arg-type]
    assert scope["state"][CONNECTION_STATE_KEY] is state


@pytest.mark.parametrize("build_headers_first", [False, True])
def test_get_header_from_scope(build_headers_first: bool) -> None:
    scope: Any = {"headers": [(b"X-Name", b"caf\xe9"), (b"x-name", b"second")], "state": {}}
    if build_headers_first:
        Headers.from_scope(scope)

    assert get_header_from_scope(scope, b"x-name") == "caf\xe9"
    assert get_header_from_scope(scope, b"x-absent") is None
