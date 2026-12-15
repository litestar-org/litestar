"""Cut a release from a maintainer's machine. Run as "python -m tools.prepare_release" in the repository root.

BUMP is one of patch, minor, major, stable, alpha, beta, rc (combinable, e.g. "major beta"), or an
explicit version such as 4.0.0b1.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import click
import httpx2
from packaging.version import Version

from tools import changelog_fragments
from tools.fetch_sponsors import Sponsor, fetch_sponsors

if TYPE_CHECKING:
    from collections.abc import Sequence

_polar = "[Polar.sh](https://polar.sh/litestar-org)"
_open_collective = "[OpenCollective](https://opencollective.com/litestar)"
_github_sponsors = "[GitHub Sponsors](https://github.com/sponsors/litestar-org/)"

_REPO = "litestar-org/litestar"
_REPO_URL = f"https://github.com/{_REPO}.git"
_RELEASE_VERSION_RE = re.compile(r"\d+\.\d+\.\d+((a|b|rc)\d+|\.(post|dev)\d+)?")
_PRERELEASE_RE = re.compile(r"(a|b|rc)\d+|\.dev\d+")
_HIGHLIGHTS_DIR = Path(__file__).parent.parent / "docs" / "release-notes" / "highlights"
_DOCS_VERSIONS = Path("docs/_static/versions.json")


def _run(*command: str) -> str:
    """Run ``command`` and return its output. Its error output goes to the terminal."""
    res = subprocess.run(command, check=False, stdout=subprocess.PIPE, text=True)
    if res.returncode:
        raise click.ClickException(f"`{' '.join(command)}` exited with status {res.returncode}")
    return res.stdout.strip()


def _succeeds(*command: str) -> bool:
    return subprocess.run(command, check=False, capture_output=True).returncode == 0


def _tree_is_clean() -> bool:
    return _succeeds("git", "diff", "--quiet") and _succeeds("git", "diff", "--cached", "--quiet")


def final_of(version: str) -> str:
    return re.sub(r"((a|b|rc)\d+|\.dev\d+|\.post\d+).*$", "", version.removeprefix("v"))


def check_target_version(arg: str, current: str, new: str, *, explicit: bool) -> None:
    if not _RELEASE_VERSION_RE.fullmatch(new):
        raise click.ClickException(
            f"{new} is not a version the release tooling handles: expected X.Y.Z, optionally aN | bN | rcN | "
            ".postN | .devN"
        )
    if Version(new) <= Version(current):
        raise click.ClickException(f"target version {new} is not greater than the current {current}")
    # While a pre-release is pending, a bump may only continue that line (another pre-release)
    # or finish it (stable). Anything else leaves the pending final unreleased. An explicit
    # version is an intentional override and is not checked.
    if not explicit and _PRERELEASE_RE.search(current) and final_of(current) != final_of(new):
        raise click.ClickException(
            f"{current} is a pre-release of {final_of(current)}; '{arg}' targets {new} and would skip it.\n"
            f"  finish the line:  stable  (-> {final_of(current)})\n"
            "  continue it:      alpha | beta | rc\n"
            "  or pass an explicit version to override this check."
        )


def resolve_version(arg: str) -> tuple[str, str, list[str]]:
    """Return the current version, the version ``arg`` leads to and the ``uv version`` arguments that set it."""
    current = _run("uv", "version", "--short")
    explicit = bool(re.match(r"v?\d", arg))
    uv_args = [arg.removeprefix("v")] if explicit else [part for bump in arg.split() for part in ("--bump", bump)]
    res = subprocess.run(
        ["uv", "version", "--dry-run", *uv_args, "--output-format", "json"],
        check=False,
        capture_output=True,
        text=True,
    )
    if res.returncode:
        raise click.ClickException(
            f"invalid version/bump: '{arg}'\n"
            "  bump:    patch | minor | major | stable | alpha | beta | rc  (combinable, e.g. 'major beta')\n"
            "  version: an explicit PEP 440 version, e.g. 4.0.0b1"
        )
    new = json.loads(res.stdout)["version"]
    check_target_version(arg, current, new, explicit=explicit)
    return current, new, uv_args


def set_version(uv_args: list[str]) -> None:
    _run("uv", "version", *uv_args, "--no-sync")


def version_at(commit: str) -> str | None:
    """Return the project version in ``pyproject.toml`` at ``commit``."""
    res = subprocess.run(["git", "show", f"{commit}:pyproject.toml"], check=False, capture_output=True, text=True)
    match = re.search(r'^version = "([^"]+)"', res.stdout, re.MULTILINE)
    return match[1] if match else None


def release_commit(ref: str) -> str | None:
    """Return the commit on the first-parent history of ``ref`` that set the version ``ref`` is at.

    That is the merged release PR. Commits merged after it are not part of the release, so
    this, not the tip of ``ref``, is what the tag points to.
    """
    version = version_at(ref)
    if version is None:
        return None
    found = None
    for sha in _run("git", "log", "--first-parent", "--format=%H", ref, "--", "pyproject.toml").splitlines():
        if version_at(sha) != version:
            break
        found = sha
    return found


def read_highlights(version: str, directory: Path = _HIGHLIGHTS_DIR) -> str | None:
    path = directory / f"{version}.md"
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8").strip() or None


def build_gh_release_notes(
    version: str, highlights: str | None = None, sponsors: Sequence[Sponsor] = (), anonymous_sponsors: int = 0
) -> str:
    # docs.yml publishes the docs of a release under its major version
    major = version.split(".", maxsplit=1)[0]
    changelog = f"https://docs.litestar.dev/{major}/release-notes/changelog.html#{version}"
    lines = [highlights, ""] if highlights else []
    lines.append(f"""## What's changed
See the [changelog of {version}]({changelog}).

## Installation
Install or upgrade to `{version}`:
```shell
# uv
uv add "litestar=={version}"
# pip
pip install --upgrade "litestar=={version}"
```

## Sponsors""")
    if sponsors or anonymous_sponsors:
        lines.append("Thanks to our incredible sponsors:")
        lines += [f"- [{sponsor.name}]({sponsor.url})" if sponsor.url else f"- {sponsor.name}" for sponsor in sponsors]
        if anonymous_sponsors:
            lines.append(f"- {anonymous_sponsors} anonymous sponsor{'s' if anonymous_sponsors > 1 else ''}")
    else:
        lines.append(
            f"Thanks to all our sponsors! Support Litestar via {_polar}, {_github_sponsors} or {_open_collective}."
        )

    return "\n".join(lines) + "\n"


def create_draft_release(*, gh_token: str, version: str, target: str, body: str) -> str:
    res = httpx2.post(
        f"https://api.github.com/repos/{_REPO}/releases",
        headers={
            "Authorization": f"Bearer {gh_token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Accept": "application/vnd.github+json",
        },
        json={
            "tag_name": f"v{version}",
            "target_commitish": target,
            "name": f"v{version}",
            "draft": True,
            # mark alpha/beta/rc/dev versions as a GitHub pre-release (the API won't derive this)
            "prerelease": bool(_PRERELEASE_RE.search(version)),
            "body": body,
        },
    )
    res.raise_for_status()
    return res.json()["html_url"]  # type: ignore[no-any-return]


def _gh_token() -> str | None:
    if gh_token := os.getenv("GH_TOKEN"):
        return gh_token
    if gh_executable := shutil.which("gh"):
        proc = subprocess.run([gh_executable, "auth", "token"], check=False, capture_output=True, text=True)
        return proc.stdout.strip() or None
    return None


@click.group(help=__doc__)
def cli() -> None:
    pass


@cli.command(
    help="Report whether the release can be cut and preview its changelog section and GitHub release notes. "
    "Writes nothing."
)
@click.argument("bump", default="patch")
def preview(bump: str) -> None:
    current, version, _ = resolve_version(bump)
    tag = f"v{version}"
    major = version.split(".", maxsplit=1)[0]
    gh_token = _gh_token()

    fragments: list[Path] = []
    fragments_valid = True
    try:
        fragments = changelog_fragments.pending_fragments()
        changelog = changelog_fragments.render_section(version, fragments) if fragments else "(no fragments)\n"
    except changelog_fragments.FragmentError as exc:
        changelog, fragments_valid = f"{exc}\n", False

    checks = [
        ("working tree clean", _tree_is_clean()),
        ("uv.lock up to date", _succeeds("uv", "lock", "--check")),
        (
            f"tag {tag} does not exist yet",
            not _succeeds("git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}")
            and not _succeeds("git", "ls-remote", "--exit-code", "--tags", "origin", tag),
        ),
        ("news fragments valid", fragments_valid),
        (
            # a docs build keeps the listed versions only (tools/build_docs.py); the release notes link there
            f"docs version {major} listed in {_DOCS_VERSIONS}",
            major in json.loads(_DOCS_VERSIONS.read_text(encoding="utf-8"))["versions"],
        ),
        ("GitHub token available (needed for the draft release)", gh_token is not None),
    ]
    ready = all(ok for _, ok in checks)

    click.echo(f"\nRelease preview: {current} --({bump})--> {version}\n\nReadiness checks")
    for label, ok in checks:
        click.echo(f"  {'✅' if ok else '❌'} {label}")
    if fragments_valid and fragments:
        click.echo(f"  ✅ news fragments present ({len(fragments)})")
    elif fragments_valid:
        click.echo(f"  ⚠  no news fragments — {version} will get no changelog entry")

    rule = "-" * 60
    click.echo(f"\nChangelog preview (not written):\n{rule}\n{changelog}{rule}")
    notes = build_gh_release_notes(version, read_highlights(version), *fetch_sponsors(gh_token))
    click.echo(f"\nGitHub release notes preview:\n{rule}\n{notes}{rule}\n")
    if ready:
        click.echo(f"✅ READY to release {version} (cut it with: make release-prepare).")
    else:
        click.echo("❌ NOT READY — resolve the ❌ items above.")

    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        verdict = (
            "**✅ READY** — cut the release locally with `make release-prepare`."
            if ready
            else "**❌ NOT READY** — resolve the failing checks."
        )
        with Path(summary).open("a", encoding="utf-8") as f:
            f.write(
                f"## Release preview: `{current}` → `{version}` (`{bump}`)\n\n{verdict}\n\n"
                f"### Changelog entry (preview)\n\n```rst\n{changelog}```\n"
            )

    sys.exit(0 if ready else 1)


@cli.command(help="Bump the version and write the changelog section in one commit on a new branch. Pushes nothing.")
@click.argument("bump", default="patch")
def prepare(bump: str) -> None:
    if not _tree_is_clean():
        raise click.ClickException("working tree is not clean — commit or stash first.")
    branch = _run("git", "rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        if not sys.stdin.isatty():
            raise click.ClickException(f'not on main (on "{branch}"); run it in a terminal to confirm that branch.')
        click.confirm(f'⚠ not on main (on "{branch}"). Continue anyway?', abort=True)

    _, version, uv_args = resolve_version(bump)
    tag = f"v{version}"
    if _succeeds("git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"):
        raise click.ClickException(f"tag {tag} already exists.")
    if _succeeds("git", "show-ref", "-q", "--verify", f"refs/heads/{tag}"):
        raise click.ClickException(f"branch {tag} already exists.")

    click.echo(f"→ preparing {tag} ({bump}) on a new branch — nothing will be pushed")
    _run("git", "switch", "-c", tag)
    try:
        set_version(uv_args)
        try:
            changelog_fragments.build(version, draft=False)
        except changelog_fragments.FragmentError as exc:
            raise click.ClickException(str(exc)) from exc
        _run("git", "commit", "-am", f"chore(release): prepare release {tag}")
    except BaseException:
        # a half-prepared tree on a leftover branch blocks the retry
        subprocess.run(["git", "checkout", "-q", "HEAD", "--", "."], check=False)
        subprocess.run(["git", "switch", "-q", branch], check=False)
        subprocess.run(["git", "branch", "-q", "-D", tag], check=False)
        click.echo(f"↩ rolled back; still on {branch}", err=True)
        raise

    click.echo(f"""
✅ Prepared {tag} on branch {tag} — nothing pushed.

Next:
  git push origin {tag}
  gh pr create --base main --head {tag} --title "chore(release): {tag}" --body ""
  # once the PR is merged:
  git switch main && git pull
  make release-draft
  # then review and click "Publish" on the draft release  ->  publish.yml  ->  PyPI""")


@cli.command(help="Create the draft GitHub release for the version on main, once the release PR is merged.")
def draft() -> None:
    if not _tree_is_clean():
        raise click.ClickException("working tree is not clean — commit or stash first.")
    _run("git", "fetch", "-q", _REPO_URL, "main")
    if not _succeeds("git", "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD"):
        raise click.ClickException(f"HEAD is not on {_REPO} main — merge the release PR, then pull main.")

    version = version_at("FETCH_HEAD")
    if version is None or not _RELEASE_VERSION_RE.fullmatch(version):
        raise click.ClickException(
            f"{version} is not a release version (expected X.Y.Z, optionally aN | bN | rcN | .postN | .devN)."
        )
    tag = f"v{version}"
    if _succeeds("git", "ls-remote", "--exit-code", "--tags", _REPO_URL, f"refs/tags/{tag}"):
        raise click.ClickException(f"tag {tag} already exists — {version} is already released.")

    # The release is the commit that set this version, not the tip of main: anything merged
    # after the release PR stays out of the tag.
    sha = release_commit("FETCH_HEAD")
    if sha is None:
        raise click.ClickException(f"could not find the commit that set the version to {version} on main.")
    if not _succeeds("git", "merge-base", "--is-ancestor", sha, "HEAD"):
        raise click.ClickException(f"your checkout does not contain the {tag} release commit yet — pull main.")

    click.echo(f"→ creating the draft release {tag} at {_run('git', 'log', '-1', '--format=%h %s', sha)}")
    if later := int(_run("git", "rev-list", "--count", f"{sha}..FETCH_HEAD")):
        click.echo(f"  {later} commit(s) merged to main after it are not part of {tag}")

    gh_token = _gh_token()
    if gh_token is None:
        raise click.ClickException("no GitHub token: set GH_TOKEN or log in with the GitHub CLI.")
    highlights = read_highlights(version)
    if highlights is None:
        click.echo(f"No highlights at docs/release-notes/highlights/{version}.md", err=True)
    notes = build_gh_release_notes(version, highlights, *fetch_sponsors(gh_token))
    release_url = create_draft_release(gh_token=gh_token, version=version, target=sha, body=notes)
    click.echo(f"Draft release available at: {release_url}")


if __name__ == "__main__":
    cli()
