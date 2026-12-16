"""Offline tests for ``tools/prepare_release.py``."""

import re
import subprocess
from pathlib import Path
from typing import Any

import click
import httpx2
import pytest
from click.testing import CliRunner
from tools import prepare_release
from tools.fetch_sponsors import Sponsor
from tools.prepare_release import (
    build_gh_release_notes,
    check_target_version,
    cli,
    create_draft_release,
    final_of,
    read_highlights,
    release_commit,
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


class TestReleaseNotes:
    @pytest.mark.parametrize(
        ("version", "url"),
        [
            ("3.0.0", "https://docs.litestar.dev/3/release-notes/changelog.html#3.0.0"),
            ("3.0.0rc1", "https://docs.litestar.dev/3/release-notes/changelog.html#3.0.0rc1"),
            ("10.2.3", "https://docs.litestar.dev/10/release-notes/changelog.html#10.2.3"),
        ],
    )
    def test_links_changelog_of_version(self, version: str, url: str) -> None:
        assert f"## What's changed\nSee the [changelog of {version}]({url}).\n" in build_gh_release_notes(version)

    @pytest.mark.parametrize(
        ("sponsors", "anonymous", "expected"),
        [
            pytest.param(
                [Sponsor("Ada", "https://github.com/ada", 900), Sponsor("Grace", None, 500)],
                2,
                "- [Ada](https://github.com/ada)\n- Grace\n- 2 anonymous sponsors\n",
                id="named and anonymous",
            ),
            pytest.param([Sponsor("Grace", None, 500)], 0, "- Grace\n", id="named"),
            pytest.param([], 1, "- 1 anonymous sponsor\n", id="anonymous"),
        ],
    )
    def test_sponsors(self, sponsors: list[Sponsor], anonymous: int, expected: str) -> None:
        notes = build_gh_release_notes("3.0.0", None, sponsors, anonymous)

        assert notes.endswith(f"\n## Sponsors\nThanks to our incredible sponsors:\n{expected}")

    def test_no_sponsors(self) -> None:
        assert "\n## Sponsors\nThanks to all our sponsors! Support Litestar via " in build_gh_release_notes("3.0.0")


class TestDraftRelease:
    @staticmethod
    def _sent(monkeypatch: pytest.MonkeyPatch, version: str) -> dict[str, Any]:
        sent: dict[str, Any] = {}

        def post(url: str, **kwargs: Any) -> httpx2.Response:
            sent.update(url=url, **kwargs["json"])
            return httpx2.Response(
                201, json={"html_url": "https://example.com/release"}, request=httpx2.Request("POST", url)
            )

        monkeypatch.setattr(httpx2, "post", post)
        assert (
            create_draft_release(gh_token="token", version=version, target="abc123", body="notes")
            == "https://example.com/release"
        )
        return sent

    def test_draft_at_target(self, monkeypatch: pytest.MonkeyPatch) -> None:
        assert self._sent(monkeypatch, "3.0.0") == {
            "url": "https://api.github.com/repos/litestar-org/litestar/releases",
            "tag_name": "v3.0.0",
            "target_commitish": "abc123",
            "name": "v3.0.0",
            "draft": True,
            "prerelease": False,
            "body": "notes",
        }

    @pytest.mark.parametrize("version", ["3.0.0a1", "3.0.0b2", "3.0.0rc1", "3.0.0.dev1"])
    def test_pre_release_is_marked(self, monkeypatch: pytest.MonkeyPatch, version: str) -> None:
        assert self._sent(monkeypatch, version)["prerelease"] is True


class TestTargetVersion:
    @pytest.mark.parametrize(
        ("arg", "current", "new"),
        [
            ("patch", "3.0.0", "3.0.1"),
            ("major beta", "3.1.0", "4.0.0b1"),
            ("beta", "3.0.0b0", "3.0.0b1"),
            ("rc", "3.0.0b1", "3.0.0rc1"),
            ("stable", "3.0.0rc1", "3.0.0"),
        ],
    )
    def test_bump(self, arg: str, current: str, new: str) -> None:
        check_target_version(arg, current, new, explicit=False)

    @pytest.mark.parametrize(("arg", "new"), [("patch", "3.0.1"), ("minor", "3.1.0"), ("major", "4.0.0")])
    def test_bump_past_pending_final_raises(self, arg: str, new: str) -> None:
        with pytest.raises(click.ClickException, match=r"is a pre-release of 3\.0\.0") as exc_info:
            check_target_version(arg, "3.0.0b0", new, explicit=False)

        assert f"'{arg}' targets {new} and would skip it" in exc_info.value.message

    def test_explicit_version_past_pending_final(self) -> None:
        check_target_version("3.1.0", "3.0.0b0", "3.1.0", explicit=True)

    @pytest.mark.parametrize("new", ["3.0.0", "2.9.0", "3.0.0rc1"])
    def test_not_greater_raises(self, new: str) -> None:
        with pytest.raises(click.ClickException, match=re.escape(f"{new} is not greater than the current 3.0.0")):
            check_target_version(new, "3.0.0", new, explicit=True)

    @pytest.mark.parametrize("new", ["4.0", "4", "4.0.0.post1.dev2", "4.0.0+local"])
    def test_other_shape_raises(self, new: str) -> None:
        with pytest.raises(click.ClickException, match="is not a version the release tooling handles"):
            check_target_version(new, "3.0.0", new, explicit=True)


class TestPrepare:
    """``prepare`` in a repository at 1.0.0, with ``uv version`` replaced: it would resolve the project."""

    @staticmethod
    def _repo(repo: Path, monkeypatch: pytest.MonkeyPatch, fragment: str) -> None:
        release_notes = repo / "docs" / "release-notes"
        (release_notes / "fragments").mkdir(parents=True)
        (release_notes / "fragments" / fragment).write_text(".. change:: A change\n\n    Body.\n")
        (release_notes / "changelog.rst").write_text("Changelog\n=========\n\n.. changelog:: 1.0.0\n")
        (repo / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.0.0"\n')
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base")

        def set_version(uv_args: list[str]) -> None:
            (repo / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1.1.0"\n')

        monkeypatch.chdir(repo)
        monkeypatch.setattr(prepare_release, "resolve_version", lambda arg: ("1.0.0", "1.1.0", ["--bump", arg]))
        monkeypatch.setattr(prepare_release, "set_version", set_version)
        for name, value in {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "commit.gpgsign",
            "GIT_CONFIG_VALUE_0": "false",
        }.items():
            monkeypatch.setenv(name, value)

    def test_one_commit_on_new_branch(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._repo(tmp_path, monkeypatch, "12.rst")

        result = CliRunner().invoke(cli, ["prepare", "minor"])

        assert result.exit_code == 0, result.output
        assert _git(tmp_path, "log", "--format=%D %s") == (
            "HEAD -> v1.1.0 chore(release): prepare release v1.1.0\nmain base"
        )
        assert _git(tmp_path, "show", "--name-status", "--format=", "HEAD").splitlines() == [
            "M\tdocs/release-notes/changelog.rst",
            "D\tdocs/release-notes/fragments/12.rst",
            "M\tpyproject.toml",
        ]
        assert _git(tmp_path, "status", "--short") == ""

    def test_failure_rolls_back(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._repo(tmp_path, monkeypatch, "12.fix.rst")

        result = CliRunner().invoke(cli, ["prepare", "minor"])

        assert result.exit_code == 1
        assert "12.fix.rst: the name is not" in result.output
        assert _git(tmp_path, "branch", "--format=%(refname:short)") == "main"
        assert _git(tmp_path, "status", "--short") == ""
        assert 'version = "1.0.0"' in (tmp_path / "pyproject.toml").read_text()

    def test_other_branch_without_terminal_raises(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._repo(tmp_path, monkeypatch, "12.rst")
        _git(tmp_path, "switch", "-q", "-c", "feature")

        result = CliRunner().invoke(cli, ["prepare", "minor"])

        assert result.exit_code == 1
        assert 'not on main (on "feature"); run it in a terminal' in result.output
        assert _git(tmp_path, "branch", "--format=%(refname:short)") == "feature\nmain"


class TestReleaseCommit:
    @staticmethod
    def _commit(repo: Path, version: str | None = None, extra: str = "") -> str:
        if version is not None:
            (repo / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n{extra}')
        else:
            (repo / "other.txt").write_text(extra)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "c")
        return _git(repo, "rev-parse", "HEAD")

    def test_later_commits_are_not_the_release(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        _git(tmp_path, "init", "-q")
        self._commit(tmp_path, "1.0.0")
        self._commit(tmp_path, "1.0.0", 'description = "a"\n')
        release = self._commit(tmp_path, "1.1.0", 'description = "a"\n')
        self._commit(tmp_path, extra="a later pull request")
        self._commit(tmp_path, "1.1.0", 'description = "a later dependency change"\n')

        assert release_commit("HEAD") == release

    def test_the_tip_is_the_release_when_nothing_followed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        _git(tmp_path, "init", "-q")
        self._commit(tmp_path, "1.0.0")
        release = self._commit(tmp_path, "1.1.0")

        assert release_commit("HEAD") == release

    def test_version_set_again_after_revert(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        _git(tmp_path, "init", "-q")
        self._commit(tmp_path, "1.0.0")
        self._commit(tmp_path, "1.1.0")
        self._commit(tmp_path, "1.0.0", 'description = "reverted"\n')
        release = self._commit(tmp_path, "1.1.0", 'description = "again"\n')

        assert release_commit("HEAD") == release

    def test_no_version(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        _git(tmp_path, "init", "-q")
        self._commit(tmp_path, extra="no pyproject")

        assert release_commit("HEAD") is None


class TestFinalOf:
    @pytest.mark.parametrize(
        ("version", "expected"),
        [
            ("3.0.0", "3.0.0"),
            ("3.0.0b0", "3.0.0"),
            ("3.0.0b1", "3.0.0"),
            ("3.0.0a1", "3.0.0"),
            ("3.0.0rc2", "3.0.0"),
            ("3.0.0.dev1", "3.0.0"),
            ("3.0.0.post1", "3.0.0"),
            ("v3.0.0rc1", "3.0.0"),
            ("3.1.0", "3.1.0"),
            ("10.2.3b1", "10.2.3"),
        ],
    )
    def test_strips_pre_release_suffixes(self, version: str, expected: str) -> None:
        assert final_of(version) == expected

    def test_a_pending_final_is_distinguished_from_the_next_patch(self) -> None:
        assert final_of("3.0.0b0") != final_of("3.0.1")


class TestHighlights:
    def test_highlights_lead_the_notes(self) -> None:
        notes = build_gh_release_notes("3.0.0", "## Highlights\n\nHand-written.")

        assert notes.startswith("## Highlights\n\nHand-written.\n\n## What's changed\n")

    def test_notes_without_highlights_start_with_the_changes(self) -> None:
        assert build_gh_release_notes("3.0.0").startswith("## What's changed\n")

    def test_reads_the_file_of_the_exact_version(self, tmp_path: Path) -> None:
        (tmp_path / "3.0.0.md").write_text("\n## Highlights\n\n")
        (tmp_path / "3.0.0b1.md").write_text("beta")

        assert read_highlights("3.0.0", tmp_path) == "## Highlights"
        assert read_highlights("3.0.0b1", tmp_path) == "beta"

    @pytest.mark.parametrize("content", [None, "", " \n"])
    def test_a_missing_or_empty_file_gives_no_highlights(self, tmp_path: Path, content: str | None) -> None:
        if content is not None:
            (tmp_path / "3.0.0.md").write_text(content)

        assert read_highlights("3.0.0", tmp_path) is None
