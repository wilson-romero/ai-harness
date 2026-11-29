"""A write or an edit never reaches outside the work folder, a link, a second hard link, a
denied name or a hidden folder (workspace-write D3, SEC-04 and SEC-16).

Each case checks the refusal code and that nothing changed: the fingerprint of the folder and
of the folder next to it, before and after.
"""

from __future__ import annotations

import os

import pytest

from harness.workspace import write as w
from harness.workspace.codes import WorkspaceRefused
from tests.conftest import fingerprint, make_symlink
from tests.workspace_support import built, root  # noqa: F401 - fixtures


def refused(call) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call()
    return caught.value.code


@pytest.mark.parametrize("relative, code", [
    ("../fuera.txt", "dot_component"),
    ("/tmp/x.txt", "absolute"),
    ("C:\\x.txt", "absolute"),
    ("docs\\x.txt", "backslash"),
    ("a.txt:stream", "colon"),
    ("docs/NUL", "reserved_name"),
    (".env", "denied_name"),
    ("config/.env.local", "denied_name"),
    ("deploy.pem", "denied_name"),
    (".git/hooks/pre-commit", "denied_component"),
    (".github/workflows/x.yml", "hidden_target"),
    ("docs/.hidden.txt", "hidden_target"),
])
def test_a_write_outside_the_rules_is_refused_and_nothing_changes(built, root, relative, code):
    before = fingerprint(built.root.parent)
    assert refused(lambda: w.prepare_write(root, relative, ["x"])) == code
    assert fingerprint(built.root.parent) == before


def test_a_folder_link_on_the_path_is_refused(built, root):
    if not built.links:
        pytest.skip("cannot create symbolic links here")
    before = fingerprint(built.outside)
    assert refused(lambda: w.prepare_write(root, "docs/out/x.txt", ["x"])) == "link"
    assert fingerprint(built.outside) == before


def test_a_final_link_is_never_edited(built, root, tmp_path):
    if not built.links:
        pytest.skip("cannot create symbolic links here")
    reads = w.Reads()
    assert refused(lambda: w.prepare_edit(root, "src/escape.py", ["outside"], ["x"], reads)) \
        == "link"
    assert (built.outside / "secret.txt").read_text() == "outside the work folder\n"


def test_a_link_planted_at_a_new_name_is_never_written_through(root, tmp_path):
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("keep\n")
    make_symlink(root.path / "docs" / "planted.txt", outside)
    assert refused(lambda: w.prepare_write(root, "docs/planted.txt", ["x"])) == "exists"
    assert outside.read_text() == "keep\n"


def test_a_file_with_a_second_hard_link_is_not_edited(built, root):
    if not built.hard_link:
        pytest.skip("cannot create hard links here")
    before = fingerprint(built.root)
    reads = w.Reads()
    info = os.lstat(built.root / "notes.txt")
    reads.record("notes.txt", "0" * 64, info.st_dev, info.st_ino)
    assert refused(lambda: w.prepare_edit(root, "notes.txt", ["a file"], ["x"], reads)) \
        == "hard_link"
    assert fingerprint(built.root) == before


def test_a_folder_swapped_for_a_link_before_publishing_is_refused(root, tmp_path, monkeypatch):
    outside = tmp_path / "outside-target"
    outside.mkdir()
    docs = root.path / "docs"
    change = w.prepare_write(root, "docs/todo.txt", ["mine"])

    def swap(target):
        moved = root.path / "docs-moved"
        docs.rename(moved)
        make_symlink(docs, outside)

    monkeypatch.setattr(w, "before_publish", swap)
    assert refused(lambda: w.apply_change(root, change)) == "changed_since_prepare"
    assert list(outside.iterdir()) == []
