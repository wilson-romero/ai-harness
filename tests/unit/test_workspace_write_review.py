"""The findings of the independent review of `1adfc1f` (workspace-write tasks.md, group 8).

Each test was seen failing on `1adfc1f` before its fix. The folder is the synthetic fixture,
built in `tmp_path`.
"""

from __future__ import annotations

import os
import stat
import time

import pytest

from harness.workspace import write as w
from tests.unit.test_workspace_write import code_of, reads_of, sha, temps
from tests.workspace_support import builder, built, root  # noqa: F401 - fixtures


def _file(root, relative: str, raw: bytes):
    (root.path / relative).write_bytes(raw)
    return reads_of(root, relative)


# -- 1. the final newline is part of what is shown ----------------------------------------------


@pytest.mark.parametrize("raw", [b"a\nc\n", b"a\r\nc\r\n"])
def test_an_edit_never_removes_the_final_newline_unseen(root, raw):
    reads = _file(root, "docs/f.txt", raw)
    before = sha(root.path / "docs" / "f.txt")
    code = code_of(lambda: w.apply_change(root, w.prepare_edit(
        root, "docs/f.txt", ["c", ""], ["c"], reads)))
    assert code in ("no_match", "no_change")
    assert sha(root.path / "docs" / "f.txt") == before


def test_an_edit_that_adds_the_final_newline_shows_it(root):
    reads = _file(root, "docs/f.txt", b"a\nc")
    change = w.prepare_edit(root, "docs/f.txt", ["c"], ["c", ""], reads)
    assert change.new_raw == b"a\nc\n" and change.final_newline
    assert change.diff[-3:] == ("-c", w.NO_NEWLINE, "+c")
    assert (change.added, change.removed) == (1, 1)
    from harness.workspace.write_flow import header_lines
    header = "\n".join(header_lines(change, where="w", folder="f" * 64, source="s",
                                     approval_hash="h" * 64, expires="e").lines)
    assert "final newline no -> yes" in header


def test_a_diff_that_changes_the_final_newline_says_so_like_git():
    diff = w.render_diff("f.txt", "a\nc\n", "a\nc")
    assert "\\ No newline at end of file" in diff and "-c" in diff and "+c" in diff
    diff = w.render_diff("f.txt", "a\nc", "a\nc\n")
    assert diff.index("\\ No newline at end of file") < diff.index("+c")


def test_a_file_without_final_newline_says_so_in_the_box(root):
    reads = _file(root, "docs/f.txt", b"uno\ndos")
    change = w.prepare_edit(root, "docs/f.txt", ["uno"], ["one"], reads)
    assert not change.final_newline and change.new_raw == b"one\ndos"


# -- 2. a body line that looks like a header is a body line -------------------------------------


def test_lines_that_look_like_headers_are_counted_and_made_visible(root):
    change = w.prepare_write(root, "docs/notes.md", ["uno", "-- comentario", "++ x",
                                                     "+++ b/.github/workflows/ci.yml", "fin"])
    assert (change.added, change.removed) == (5, 0)
    assert change.diff[:2] == ("--- /dev/null", "+++ b/docs/notes.md")
    assert sum(line.startswith("+++ ") for line in change.diff) == 2
    assert change.diff[2].startswith("@@ ")
    assert all(line.startswith("+") for line in change.diff[3:])


def test_a_deleted_dash_dash_line_is_counted_as_removed(root):
    reads = _file(root, "docs/q.sql", b"select 1;\n-- old\nselect 2;\n")
    change = w.prepare_edit(root, "docs/q.sql", ["-- old"], ["-- new"], reads)
    assert (change.added, change.removed) == (1, 1)
    assert "--- old" in change.diff and "+-- new" in change.diff


# -- 3. hostile folder content never crashes, and is shown visible -------------------------------


@pytest.mark.parametrize("hostile", ["-- ‮evil", "-- \x1b[31mred", "-- a\tb"])
def test_a_hostile_old_line_is_shown_visible_and_never_raises(root, hostile):
    reads = _file(root, "docs/h.sql", f"keep\n{hostile}\nlast\n".encode())
    change = w.prepare_edit(root, "docs/h.sql", ["keep", hostile], ["kept"], reads)
    shown = "\n".join(change.diff)
    assert "\x1b" not in shown and "‮" not in shown and "\t" not in shown
    assert "<U+" in shown


def test_an_unexpected_error_in_a_change_closes_its_rows(conn, data_dir, root, monkeypatch):
    from harness.workspace import write_flow
    from harness.workspace.audit import WriteCall
    from tests.shell_support import ScriptedTerminal

    def boom(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(write_flow, "prepare", boom)
    asker = write_flow.Asker(terminal=ScriptedTerminal([]), show=lambda h, r, d: "", say=print,
                             ttl_s=900)
    outcome = write_flow.run_change(
        "write", {"path": "docs/x.md", "lines": ["x"]}, WriteCall("write", b"{}", "docs/x.md"),
        conn=conn, key=b"k" * 32, data_dir=data_dir, root=root, folder="f" * 64,
        reads=w.Reads(), session="s", source="test", asker=asker)
    assert outcome.status == "refused" and outcome.code == "write_failed"
    assert [tuple(r) for r in conn.execute("SELECT state, code FROM workspace_writes")] == [
        ("refused", "write_failed")]


# -- 4. edit replaces whole lines, never a substring ----------------------------------------------


def test_edit_matches_whole_lines_only(root):
    reads = _file(root, "docs/c.py", b"password_check = True\ncheck = True\n")
    assert code_of(lambda: w.prepare_edit(root, "docs/c.py", ["check = Tr"], ["check = Fals"],
                                          reads)) == "no_match"
    change = w.prepare_edit(root, "docs/c.py", ["check = True"], ["check = False"], reads)
    assert change.new_raw == b"password_check = True\ncheck = False\n"


def test_overlapping_blocks_count_as_two_matches(root):
    reads = _file(root, "docs/a.txt", b"x\nx\nx\n")
    assert code_of(lambda: w.prepare_edit(root, "docs/a.txt", ["x", "x"], ["y"], reads)) \
        == "ambiguous_match"


def test_the_first_and_last_lines_match_too(root):
    reads = _file(root, "docs/e.txt", b"first\nmiddle\nlast")
    change = w.prepare_edit(root, "docs/e.txt", ["first"], ["primero"], reads)
    assert change.new_raw == b"primero\nmiddle\nlast"
    reads = reads_of(root, "docs/e.txt")
    change = w.prepare_edit(root, "docs/e.txt", ["last"], ["ultimo"], reads)
    assert change.new_raw == b"first\nmiddle\nultimo"


# -- 5. a temporary left by a killed process is swept --------------------------------------------


def test_a_stale_temporary_of_the_same_file_is_swept_at_the_next_write(root):
    stale = root.path / "docs" / f".todo.txt{w.TEMP_INFIX}{'0' * 16}.tmp"
    stale.write_bytes(b"half\n")
    old = time.time() - 3600
    os.utime(stale, (old, old))
    w.apply_change(root, w.prepare_write(root, "docs/todo.txt", ["x"]))
    assert temps(root.path) == []


def test_a_fresh_temporary_is_left_alone(root):
    fresh = root.path / "docs" / f".todo.txt{w.TEMP_INFIX}{'1' * 16}.tmp"
    fresh.write_bytes(b"another process\n")
    w.apply_change(root, w.prepare_write(root, "docs/todo.txt", ["x"]))
    assert fresh.exists()


# -- 6. setuid and setgid are not kept ------------------------------------------------------------


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="needs POSIX permission bits (capability)")
def test_setuid_and_setgid_bits_are_dropped(root):
    path = root.path / "docs" / "tool.sh"
    path.write_bytes(b"echo uno\n")
    os.chmod(path, 0o6755)
    if stat.S_IMODE(path.stat().st_mode) & 0o6000 == 0:
        pytest.skip("this file system does not keep setuid/setgid bits")
    change = w.prepare_edit(root, "docs/tool.sh", ["echo uno"], ["echo dos"],
                            reads_of(root, "docs/tool.sh"))
    assert change.mode == 0o755
    w.apply_change(root, change)
    assert stat.S_IMODE(path.stat().st_mode) == 0o755


# -- 7. files that Python runs on its own are not written ----------------------------------------


@pytest.mark.parametrize("relative", ["docs/evil.pth", "docs/sitecustomize.py",
                                      "docs/usercustomize.py", "docs/site-packages/x.py"])
def test_files_python_runs_by_itself_are_refused(root, relative):
    if "site-packages" in relative:
        (root.path / "docs" / "site-packages").mkdir()
    assert code_of(lambda: w.prepare_write(root, relative, ["import os"])) == "auto_run_target"


def test_an_empty_diff_is_never_a_box(root, monkeypatch):
    # The whole-line rule leaves no edit with an empty diff; the guard stays for any other.
    reads = _file(root, "docs/f.txt", b"a\nc\n")
    monkeypatch.setattr(w, "_replace_block", lambda view, old, new: view)
    assert code_of(lambda: w.prepare_edit(root, "docs/f.txt", ["c"], ["d"], reads)) \
        == "no_change"
