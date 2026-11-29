"""SEC-04 for `glob` and `grep` (workspace-search D4): the walk follows nothing, enters no
denied component, opens no denied name, and every file it reads passes `read`'s own checks.

A junction is simulated through `Path.is_junction`, where the code asks the system; the rest
of Windows is NOT RUN until the Windows machine (tasks.md 6.2).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from harness.workspace import paths as paths_module
from harness.workspace import search as search_module
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.search import glob_files, grep_files
from harness.workspace.tools import read_file
from tests.workspace_support import built, root  # noqa: F401 - fixtures


def code_of(call) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call()
    return caught.value.code


def test_a_folder_link_to_outside_is_not_walked(built, root):
    if not built.links:
        pytest.skip("this account cannot create symbolic links")
    found = grep_files(root, "outside")
    assert found.rows == ()
    assert found.skipped["link"] == 2  # docs/out and src/escape.py
    listed = glob_files(root, "*")
    assert not any(row.startswith(("docs/out", "src/escape.py")) for row in listed.rows)
    assert "secret.txt" not in " ".join(listed.rows)


def test_a_junction_is_not_walked(root, monkeypatch):
    real = Path.is_junction
    monkeypatch.setattr(Path, "is_junction",
                        lambda self: self.name == "src" or real(self))
    found = glob_files(root, "*.py")
    assert found.rows == ("config/settings.py",)
    assert found.skipped["link"] >= 1


def test_denied_names_and_components_are_never_opened(root, monkeypatch):
    opened: list[str] = []
    real_open = os.open

    def recording(path, *args, **kwargs):
        opened.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", recording)
    found = grep_files(root, "PLACEHOLDER=1|bare|not a key")
    assert found.rows == ()  # only .env, .git/config and deploy.pem hold them
    names = {Path(path).name for path in opened}
    assert not names & {".env", "deploy.pem"}
    assert not any("/.git/" in Path(path).as_posix() for path in opened)
    assert ".env.example" in names  # allowed, and opened


def test_files_with_a_second_hard_link_are_skipped(built, root):
    if not built.hard_link:
        pytest.skip("this file system has no hard links")
    found = grep_files(root, "two names")
    assert found.rows == () and found.skipped["hard_link"] == 2


def test_a_file_swapped_for_a_link_between_the_walk_and_the_open(built, root, monkeypatch):
    if not built.links:
        pytest.skip("this account cannot create symbolic links")

    def swap(path: Path) -> None:
        if path.name == "guide.md":
            path.unlink()
            path.symlink_to(built.outside / "secret.txt")

    monkeypatch.setattr(paths_module, "before_open", swap)
    found = grep_files(root, "outside|make", "docs")
    assert found.rows == () and found.skipped["changed"] == 1


@pytest.mark.parametrize("path", ["..", "../outside", "/etc", ".git", ".git/config", ".env",
                                  "src/App.py", "NUL", "src/escape.py"])
def test_a_path_is_refused_with_read_s_own_code(built, root, path):
    if path == "src/escape.py" and not built.links:
        pytest.skip("this account cannot create symbolic links")
    expected = code_of(lambda: read_file(root, path))
    assert code_of(lambda: grep_files(root, "x", path)) == expected
    assert code_of(lambda: glob_files(root, "*", path)) == expected


@pytest.mark.parametrize("by_descriptor", [True, False], ids=["descriptor", "identity-after"])
def test_a_folder_swapped_for_a_link_after_its_check_is_not_listed(built, root, monkeypatch,
                                                                    by_descriptor):
    # Review of #55, finding 6: `docs` passes the walk's check, then becomes a link to outside
    # before it is listed. Its names must never be listed. Both ways of listing are run where
    # the system lists through a descriptor; elsewhere only the second exists.
    if not built.links:
        pytest.skip("this account cannot create symbolic links")
    if by_descriptor and not search_module.BY_DESCRIPTOR:
        pytest.skip("folders are not listed through a descriptor here")
    monkeypatch.setattr(search_module, "BY_DESCRIPTOR", by_descriptor)

    def swap(folder: Path) -> None:
        if folder.name == "docs":
            folder.rename(folder.parent / "docs-aside")
            folder.symlink_to(built.outside, target_is_directory=True)

    monkeypatch.setattr(search_module, "before_list", swap)
    listed = glob_files(root, "*")
    assert not any(row.startswith("docs/") for row in listed.rows)
    assert "secret.txt" not in " ".join(listed.rows)
    assert listed.skipped["changed"] == 1


@pytest.mark.parametrize("by_descriptor", [True, False], ids=["descriptor", "identity-after"])
def test_a_folder_replaced_by_another_after_its_check_is_not_listed(root, monkeypatch,
                                                                     by_descriptor):
    # No link at all: another folder put in its place is not the one checked (its identity).
    if by_descriptor and not search_module.BY_DESCRIPTOR:
        pytest.skip("folders are not listed through a descriptor here")
    monkeypatch.setattr(search_module, "BY_DESCRIPTOR", by_descriptor)

    def replace(folder: Path) -> None:
        if folder.name == "docs":
            folder.rename(folder.parent / "docs-aside")
            folder.mkdir()
            (folder / "planted.txt").write_text("greet\n", encoding="utf-8")

    monkeypatch.setattr(search_module, "before_list", replace)
    listed = glob_files(root, "*")
    assert "docs/planted.txt" not in listed.rows and listed.skipped["changed"] == 1


# A credential used as a name: shown redacted, but a pattern matched against the clear name
# would tell it one character at a time (review of #55, finding 2). Built at run time.
KEY = "AKIA" + "ABCDEFGHIJKLMNOP"


def _probe(call, guess: str) -> tuple:
    found = call(guess)
    return found.total, found.rows, found.skipped.get("credential_in_name")


def test_a_credential_file_name_cannot_be_guessed_with_glob(root):
    (root.path / "src" / KEY).write_text("greet\n", encoding="utf-8")
    right = _probe(lambda guess: glob_files(root, guess), KEY[:8] + "*")
    wrong = _probe(lambda guess: glob_files(root, guess), KEY[:7] + "Z*")
    assert right == wrong == (0, (), 1)  # skipped before matching: both guesses look alike
    assert not any(KEY in row for row in glob_files(root, "*").rows)


def test_a_credential_folder_name_cannot_be_guessed_and_is_not_walked(root):
    (root.path / KEY).mkdir()
    (root.path / KEY / "inside.txt").write_text("greet\n", encoding="utf-8")
    right = _probe(lambda guess: glob_files(root, guess), KEY[:8] + "*/*")
    wrong = _probe(lambda guess: glob_files(root, guess), KEY[:7] + "Z*/*")
    assert right == wrong == (0, (), 1)
    assert "inside.txt" not in " ".join(glob_files(root, "*").rows)


def test_a_credential_name_cannot_be_guessed_with_grep_s_glob(root):
    (root.path / "src" / KEY).write_text("greet\n", encoding="utf-8")
    right = _probe(lambda guess: grep_files(root, "greet", glob=guess), KEY[:8] + "*")
    wrong = _probe(lambda guess: grep_files(root, "greet", glob=guess), KEY[:7] + "Z*")
    assert right == wrong == (0, (), 1)


def test_a_replaced_folder_is_refused(built, root):
    original = built.root
    original.rename(original.parent / "aside")
    original.mkdir()
    (original / "x.txt").write_text("greet\n", encoding="utf-8")
    assert code_of(lambda: grep_files(root, "greet")) == "workspace_changed"
    assert code_of(lambda: glob_files(root, "*")) == "workspace_changed"
