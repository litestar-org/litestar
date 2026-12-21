"""Changelog fragments: ``docs/release-notes/fragments/<pull request>.rst``, or any name if the fragment has a ``:pr:``.

python tools/changelog_fragments.py build <version>
    Write the fragments as a section of the changelog and delete them.
python tools/changelog_fragments.py draft <version>
    Print that section.
python tools/changelog_fragments.py check <base> <pull request>
    Check the fragments added since <base> and print how many there are.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import NamedTuple

FRAGMENTS = Path("docs/release-notes/fragments")
CHANGELOG = Path("docs/release-notes/changelog.rst")
TYPES = ("feature", "bugfix", "misc")
# "+<name>" in place of the number: a change that had no pull request
_NAME = re.compile(r"(?:(?P<pr>\d+)|\+[^.]+)(?:\.\d+)?\.rst")


class FragmentError(Exception):
    pass


class Fragment(NamedTuple):
    pull_request: int
    name: str
    change: str
    pr_from_name: bool


def read_fragment(path: Path) -> Fragment:
    """Return the fragment. Without a ``:pr:``, its directive gets the number in the file name."""
    directive, _, rest = path.read_text(encoding="utf-8").strip().partition("\n")
    if not directive.startswith(".. change:: "):
        raise FragmentError(f"{path}: the first line is not '.. change:: <title>'")
    options = rest.partition("\n\n")[0]
    if (given := re.search(r"^\s*:type:(.*)$", options, re.MULTILINE)) and given[1].strip() not in TYPES:
        raise FragmentError(f"{path}: :type: is not one of {', '.join(TYPES)}")
    if pr := re.search(r"^\s*:pr:(.*)$", options, re.MULTILINE):
        number = re.match(r"\d+", pr[1].strip())
        if not number:
            raise FragmentError(f"{path}: :pr: is not a number")
        return Fragment(int(number[0]), path.name, f"{directive}\n{rest}", pr_from_name=False)
    match = _NAME.fullmatch(path.name)
    if not match:
        raise FragmentError(
            f"{path}: the name is not <pull request>.rst or <pull request>.<n>.rst, and the fragment has no :pr:"
        )
    pull_request = f"    :pr: {match['pr']}\n" if match["pr"] else ""
    return Fragment(int(match["pr"] or 0), path.name, f"{directive}\n{pull_request}{rest}", pr_from_name=True)


def render_section(version: str, paths: list[Path]) -> str:
    changes = "\n\n".join(fragment.change for fragment in sorted(map(read_fragment, paths)))
    date = time.strftime("%Y-%m-%d", time.gmtime())
    return f".. changelog:: {version}\n    :date: {date}\n\n{textwrap.indent(changes, '    ')}\n"


def pending_fragments() -> list[Path]:
    return [path for path in FRAGMENTS.iterdir() if not path.name.startswith(".")]


def build(version: str, *, draft: bool) -> None:
    paths = pending_fragments()
    if not paths:
        print(f"no fragments in {FRAGMENTS}: {version} gets no changelog section", file=sys.stderr)
        return
    section = render_section(version, paths)
    if draft:
        print(section, end="")
        return
    before, start, rest = CHANGELOG.read_text(encoding="utf-8").partition("\n.. changelog::")
    CHANGELOG.write_text(f"{before}\n{section}{start}{rest}", encoding="utf-8")
    for path in paths:
        path.unlink()


def check(base: str, pull_request: str) -> bool:
    diff = ["git", "diff", "-M", "--name-only", "--diff-filter=A", f"{base}...HEAD", "--", str(FRAGMENTS)]
    added = subprocess.run(diff, check=True, stdout=subprocess.PIPE, text=True).stdout.splitlines()
    paths = [path for path in map(Path, added) if not path.name.startswith(".")]
    errors = []
    for path in paths:
        try:
            fragment = read_fragment(path)
        except FragmentError as exc:
            errors.append((path, str(exc)))
            continue
        if fragment.pr_from_name and not path.name.startswith(f"{pull_request}."):
            message = f"{path}: the name does not start with '{pull_request}.', the number of this pull request"
            errors.append((path, message))
    for path, message in errors:
        print(f"::error file={path.as_posix()},title=Changelog fragment::{message}", file=sys.stderr)
    print(len(paths))
    return not errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "draft"):
        commands.add_parser(name).add_argument("version")
    check_parser = commands.add_parser("check")
    check_parser.add_argument("base")
    check_parser.add_argument("pull_request")
    args = parser.parse_args()
    try:
        if args.command == "check":
            return 0 if check(args.base, args.pull_request) else 1
        build(args.version, draft=args.command == "draft")
    except FragmentError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
