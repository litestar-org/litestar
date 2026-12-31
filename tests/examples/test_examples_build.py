from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parents[2]

EXAMPLES = sorted(
    ".".join(path.relative_to(ROOT).with_suffix("").parts)
    for path in (ROOT / "docs" / "examples").rglob("*.py")
    if path.name != "__init__.py"
)

RAISES_ON_PURPOSE = {
    "docs.examples.data_transfer_objects.factory.type_checking": "InvalidAnnotationException",
    "docs.examples.dependency_injection.dependency_non_optional_not_provided": "MissingProviderError",
}

IMPORT_EXAMPLES = """
import importlib
import inspect
import json
import sys
import warnings
from unittest.mock import MagicMock

import fsspec
from fsspec.asyn import AsyncFileSystem
from fsspec.implementations.ftp import FTPFileSystem

from litestar.exceptions import MissingDependencyException

fsspec.register_implementation("s3", AsyncFileSystem, clobber=True)
FTPFileSystem._connect = lambda self: None

failures = {}
for module in sys.argv[2:]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            create_app = getattr(importlib.import_module(module), "create_app", None)
            if create_app is not None:
                parameters = inspect.signature(create_app).parameters.values()
                create_app(*(MagicMock(spec=p.annotation) for p in parameters if p.default is p.empty))
        except BaseException as exc:
            failures[module] = {
                "type": type(exc).__name__,
                "message": str(exc),
                "missing_package": isinstance(exc, MissingDependencyException),
            }
with open(sys.argv[1], "w") as file:
    json.dump(failures, file)
"""


def _import(modules: list[str], output: Path) -> dict[str, dict[str, Any]]:
    subprocess.run(
        [sys.executable, "-c", IMPORT_EXAMPLES, str(output), *modules],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=300,
    )
    failures: dict[str, dict[str, Any]] = json.loads(output.read_text())
    return failures


@pytest.fixture(scope="session")
def import_failures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    output = tmp_path_factory.mktemp("examples") / "failures.json"
    failures = _import(EXAMPLES, output)
    # an example can fail on what an earlier one left behind, such as a table defined
    # twice on shared SQLAlchemy metadata. those are imported again on their own
    retry = [module for module, failure in failures.items() if not failure["missing_package"]]
    for module in retry:
        del failures[module]
        failures.update(_import([module], output))
    return failures


@pytest.mark.parametrize("module", [module for module in EXAMPLES if module not in RAISES_ON_PURPOSE])
def test_example_builds(module: str, import_failures: dict[str, dict[str, Any]]) -> None:
    failure = import_failures.get(module)
    if failure is None:
        return
    message = f"{failure['type']}: {failure['message']}"
    if failure["missing_package"]:
        pytest.skip(message)
    pytest.fail(message, pytrace=False)


@pytest.mark.parametrize("module", RAISES_ON_PURPOSE)
def test_example_raising_on_purpose_raises(module: str, import_failures: dict[str, dict[str, Any]]) -> None:
    assert import_failures[module]["type"] == RAISES_ON_PURPOSE[module]
