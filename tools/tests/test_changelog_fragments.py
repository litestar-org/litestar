import subprocess
from pathlib import Path

import pytest
from tools.changelog_fragments import FragmentError, build, check, read_fragment


class TestReadFragment:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                ".. change:: Fix a thing\n    :type: bugfix\n    :issue: 5290\n    :breaking:\n\n    Body.\n",
                ".. change:: Fix a thing\n    :pr: 5303\n    :type: bugfix\n    :issue: 5290\n    :breaking:\n\n    Body.",
                id="options",
            ),
            pytest.param(
                ".. change:: Fix a thing\n\n    Body.\n\n    .. code-block:: python\n\n        x = 1\n",
                ".. change:: Fix a thing\n    :pr: 5303\n\n    Body.\n\n    .. code-block:: python\n\n        x = 1",
                id="no options",
            ),
            pytest.param(
                "\n.. change:: Fix a thing\n    :type: bugfix\n\n    Body.\n",
                ".. change:: Fix a thing\n    :pr: 5303\n    :type: bugfix\n\n    Body.",
                id="leading blank line",
            ),
        ],
    )
    def test_pr_from_file_name(self, tmp_path: Path, text: str, expected: str) -> None:
        path = tmp_path / "5303.rst"
        path.write_text(text)

        assert read_fragment(path).change == expected

    def test_no_pr_without_number(self, tmp_path: Path) -> None:
        path = tmp_path / "+csrf.rst"
        path.write_text(".. change:: Change a thing\n    :type: misc\n\n    Body.\n")

        assert read_fragment(path).change == ".. change:: Change a thing\n    :type: misc\n\n    Body."

    @pytest.mark.parametrize("name", ["5303.rst", "5303.1.rst"])
    def test_numbered_name(self, tmp_path: Path, name: str) -> None:
        path = tmp_path / name
        path.write_text(".. change:: A change\n\n    Body.\n")

        assert read_fragment(path).pull_request == 5303

    @pytest.mark.parametrize("name", ["5303.bugfix.rst", "5303.a.rst", "5303.md", "5303", "a-change.rst"])
    def test_other_name_raises(self, tmp_path: Path, name: str) -> None:
        path = tmp_path / name
        path.write_text(".. change:: A change\n\n    Body.\n")

        with pytest.raises(FragmentError, match="the name is not"):
            read_fragment(path)

    @pytest.mark.parametrize("name", ["5303.rst", "9999.rst", "a-change.rst", "+a-change.rst"])
    def test_pr_in_fragment(self, tmp_path: Path, name: str) -> None:
        path = tmp_path / name
        path.write_text(".. change:: A change\n    :type: bugfix\n    :pr: 5303\n\n    Body.\n")

        fragment = read_fragment(path)

        assert fragment.pull_request == 5303
        assert fragment.change == ".. change:: A change\n    :type: bugfix\n    :pr: 5303\n\n    Body."

    @pytest.mark.parametrize("option", [":pr: #5303", ":pr:"])
    def test_pr_in_fragment_not_a_number_raises(self, tmp_path: Path, option: str) -> None:
        path = tmp_path / "5303.rst"
        path.write_text(f".. change:: A change\n    {option}\n    :type: bugfix\n\n    Body.\n")

        with pytest.raises(FragmentError, match=":pr: is not a number"):
            read_fragment(path)

    @pytest.mark.parametrize("option", [":type: fix", ":type:"])
    def test_other_type_raises(self, tmp_path: Path, option: str) -> None:
        path = tmp_path / "5303.rst"
        path.write_text(f".. change:: A change\n    {option}\n    :issue: 1\n\n    Body.\n")

        with pytest.raises(FragmentError, match=":type: is not one of feature, bugfix, misc"):
            read_fragment(path)

    def test_no_change_directive_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "5303.rst"
        path.write_text("Fixed a thing.\n")

        with pytest.raises(FragmentError, match="first line"):
            read_fragment(path)


class TestBuild:
    @staticmethod
    def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fragments: dict[str, str]) -> tuple[Path, Path]:
        directory = tmp_path / "docs" / "release-notes" / "fragments"
        directory.mkdir(parents=True)
        (directory / ".gitkeep").touch()
        for name, title in fragments.items():
            (directory / name).write_text(f".. change:: {title}\n\n    Body.\n")
        changelog = tmp_path / "docs" / "release-notes" / "changelog.rst"
        changelog.write_text("3.x Changelog\n=============\n\n.. changelog:: 3.0.0b1\n    :date: 2026-01-01\n")
        monkeypatch.chdir(tmp_path)
        return directory, changelog

    def test_section_before_latest_release(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        directory, changelog = self._project(tmp_path, monkeypatch, {"5305.rst": "C", "5304.rst": "B", "5303.rst": "A"})

        build("3.0.0", draft=False)

        date = changelog.read_text().split(":date: ")[1].split("\n")[0]
        assert changelog.read_text() == (
            "3.x Changelog\n=============\n\n"
            f".. changelog:: 3.0.0\n    :date: {date}\n\n"
            "    .. change:: A\n        :pr: 5303\n\n        Body.\n\n"
            "    .. change:: B\n        :pr: 5304\n\n        Body.\n\n"
            "    .. change:: C\n        :pr: 5305\n\n        Body.\n\n"
            ".. changelog:: 3.0.0b1\n    :date: 2026-01-01\n"
        )
        assert [path.name for path in directory.iterdir()] == [".gitkeep"]

    def test_no_fragments(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _, changelog = self._project(tmp_path, monkeypatch, {})
        before = changelog.read_text()

        build("3.0.0", draft=False)

        assert changelog.read_text() == before

    def test_draft_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        directory, changelog = self._project(tmp_path, monkeypatch, {"5303.rst": "A"})
        before = changelog.read_text()

        build("3.0.0", draft=True)

        assert "    .. change:: A\n        :pr: 5303\n" in capsys.readouterr().out
        assert changelog.read_text() == before
        assert (directory / "5303.rst").exists()


class TestCheck:
    """``check`` for pull request 5303 against the branch ``base``."""

    @staticmethod
    def _git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
            capture_output=True,
            check=True,
        )

    def _base(self, repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        fragments = repo / "docs" / "release-notes" / "fragments"
        fragments.mkdir(parents=True)
        (fragments / "100.rst").write_text(".. change:: An earlier change\n\n    Body.\n")
        monkeypatch.chdir(repo)
        self._git("init", "-q", "-b", "base")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        self._git("switch", "-q", "-c", "pull-request")
        return fragments

    def _check(self, capsys: pytest.CaptureFixture[str], base: str = "base") -> tuple[bool, str, str]:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "pull request")
        ok = check(base, "5303")
        return (ok, *capsys.readouterr())

    @pytest.mark.parametrize("name", ["5303.rst", "5303.1.rst"])
    def test_added_with_pr_number(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / name).write_text(".. change:: A change\n\n    Body.\n")

        assert self._check(capsys) == (True, "1\n", "")

    @pytest.mark.parametrize("name", ["9999.rst", "15303.rst", "53030.rst", "+a-change.rst", "5303.bugfix.rst"])
    def test_added_with_other_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / "5303.rst").write_text(".. change:: A change\n\n    Body.\n")
        (fragments / name).write_text(".. change:: Another change\n\n    Body.\n")

        ok, out, err = self._check(capsys)

        assert (ok, out) == (False, "2\n")
        assert err.startswith(f"::error file=docs/release-notes/fragments/{name},")
        assert err.count("\n") == 1

    @pytest.mark.parametrize("name", ["9999.rst", "a-change.rst"])
    def test_added_with_pr_in_fragment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / name).write_text(".. change:: A change\n    :pr: 5200\n\n    Body.\n")

        assert self._check(capsys) == (True, "1\n", "")

    def test_added_with_other_type(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / "5303.rst").write_text(".. change:: A change\n    :type: fix\n\n    Body.\n")

        ok, _, err = self._check(capsys)

        assert not ok
        assert ":type: is not one of" in err

    def test_added_gitkeep(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / ".gitkeep").touch()

        assert self._check(capsys) == (True, "0\n", "")

    def test_modified_fragment_of_other_pr(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / "100.rst").write_text(".. change:: An earlier change\n\n    Body, with a typo fixed.\n")

        assert self._check(capsys) == (True, "0\n", "")

    def test_renamed_fragment_of_other_pr(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / "100.rst").rename(fragments / "101.rst")

        assert self._check(capsys) == (True, "0\n", "")

    def test_unknown_base_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        fragments = self._base(tmp_path, monkeypatch)
        (fragments / "9999.rst").write_text(".. change:: A change\n\n    Body.\n")

        with pytest.raises(subprocess.CalledProcessError):
            self._check(capsys, base="no-such-branch")
