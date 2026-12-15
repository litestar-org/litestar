# pyright: reportUnnecessaryTypeIgnoreComment=false

from __future__ import annotations

from litestar.utils.scope.state import CONNECTION_STATE_KEY, ScopeState


def test_from_scope_without_state() -> None:
    scope = {}  # type: ignore[var-annotated]
    state = ScopeState.from_scope(scope)  # type: ignore[arg-type]
    assert scope["state"][CONNECTION_STATE_KEY] is state


def test_from_scope_with_empty_state() -> None:
    scope = {"state": {}}  # type: ignore[var-annotated]
    state = ScopeState.from_scope(scope)  # type: ignore[arg-type]
    assert scope["state"][CONNECTION_STATE_KEY] is state
    assert ScopeState.from_scope(scope) is state  # type: ignore[arg-type]


def test_from_scope_with_existing_state() -> None:
    existing = ScopeState()
    other = object()
    scope = {"state": {CONNECTION_STATE_KEY: existing, "other": other}}
    assert ScopeState.from_scope(scope) is existing  # type: ignore[arg-type]
    assert scope["state"]["other"] is other
