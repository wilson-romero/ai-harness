"""Independent review of #56 (`236786b`, 2026-11-29): each finding, seen failing first.

1. An error after the file was published must end `uncertain`, never "nothing was written"
   (the undo and the write alike).
2. Two migration files with one number are refused, never one of them skipped.
3. The loser of two concurrent undos is recorded as what it was: approved, `already_undone`.
4. A legitimate pre-image (a file at the cap, a long non-ASCII path) is read back.
5. A returning line keeps the file's own characters (a tab): written back, shown visible.
6. `workspace_busy` is a closed code with its row.
7. The write's row and its copy must agree on the sizes before any box.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sqlite3

import pytest

from harness.mcp.audit import args_key
from harness.workspace import undo, undo_flow, write_flow
from harness.workspace.audit import path_hmac
from harness.workspace.codes import UNDO_CODES
from harness.workspace.paths import Root
from harness.workspace.rules import FILE_MAX_BYTES
from harness.workspace.write import Change
from tests.plan_support import rows
from tests.shell_support import CODE, Action, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import Recording
from tests.unit.test_workspace_undo import (
    APP_AFTER,
    APP_BEFORE,
    NO_LIST,
    READ_AND_EDIT,
    RESPONSES,
    _app,
    _converse,
    _edited,
    _last_write,
    _session,
    _undos,
)
from tests.workspace_support import builder


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _locked(real):
    """`finish_*` that fails, as a locked database would, when it closes an applied row."""
    def finish(conn, call_id, *, code, state, duration_ms):
        if state == "applied":
            raise sqlite3.OperationalError("database is locked")
        return real(conn, call_id, code=code, state=state, duration_ms=duration_ms)
    return finish


# -- 1 ------------------------------------------------------------------------------------------


def test_an_undo_whose_rows_cannot_be_closed_is_uncertain_not_unwritten(conn, data_dir, folder,
                                                                        monkeypatch):
    session = _edited(conn, data_dir, folder)
    monkeypatch.setattr(undo_flow, "finish_undo", _locked(undo_flow.finish_undo))
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert _app(folder) == APP_BEFORE  # the file WAS put back
    assert "uncertain: undo of src/app.py" in text
    assert "nothing was written" not in text.split("> /undo", 1)[1]
    # The open rows are left for the next /undo, which marks them uncertain, never applied.
    assert _undos(conn) == [("uncertain", "granted", "applying")]
    _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert _undos(conn)[0] == ("uncertain", "granted", "uncertain")
    assert _undos(conn)[1][0] == "nothing_to_undo"


def test_a_write_whose_rows_cannot_be_closed_is_uncertain_not_unwritten(conn, data_dir, folder,
                                                                        monkeypatch):
    monkeypatch.setattr(write_flow, "finish_write", _locked(write_flow.finish_write))
    text = _converse(conn, data_dir, folder.root, READ_AND_EDIT, [CODE])
    assert _app(folder) == APP_AFTER  # the file WAS written
    assert "uncertain: step 1 of 1 (e): workspace.edit src/app.py" in text
    assert "nothing was written" not in text.split("cambia el saludo", 1)[1]
    assert rows(conn, "SELECT state FROM workspace_writes") == [("applying",)]


def test_an_unexpected_error_before_writing_says_nothing_was_written_once(conn, data_dir,
                                                                         folder, monkeypatch):
    session = _edited(conn, data_dir, folder)

    def broken(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(undo_flow, "last_write", broken)
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "refused: undo: write_failed" in text and _app(folder) == APP_AFTER
    assert text.count("nothing was written") == text.count("refused: undo: write_failed")


# -- 2 ------------------------------------------------------------------------------------------


def test_the_shipped_migrations_have_one_file_per_number():
    from harness.storage.database import MIGRATIONS_DIR

    numbers = [p.name[:3] for p in MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")]
    assert len(numbers) == len(set(numbers))


def test_two_migrations_with_one_number_are_refused(tmp_path):
    from harness.storage.database import MigrationError, connect, migrate

    shipped = tmp_path / "migrations"
    shipped.mkdir()
    (shipped / "001_a.sql").write_text("CREATE TABLE a (x INTEGER);", "utf-8")
    (shipped / "001_b.sql").write_text("CREATE TABLE b (x INTEGER);", "utf-8")
    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    try:
        with pytest.raises(MigrationError, match="001"):
            migrate(conn, shipped)
        assert "a" not in {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()


# -- 3 ------------------------------------------------------------------------------------------


def test_the_loser_of_two_undos_is_recorded_as_approved_and_already_undone(conn, data_dir,
                                                                          folder):
    session = _edited(conn, data_dir, folder)
    target = _last_write(conn)

    class Racing(ScriptedTerminal):
        def ask(self, question):
            # Another harness applies its undo of the same write while this box is open.
            undo_flow.record_undo(conn, args_key(data_dir), session_id=session, target=target,
                                  code="ok", state="applied", approval="granted",
                                  means="code", approval_hash="b" * 64)
            return super().ask(question)

    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session,
                     terminal_class=Racing)
    assert "refused: undo: already_undone" in text and _app(folder) == APP_AFTER
    last = rows(conn, "SELECT code, approval, state, target_call_id FROM workspace_undos "
                      "ORDER BY rowid")[-1]
    assert last == ("already_undone", "granted", "refused", target)


# -- 4 ------------------------------------------------------------------------------------------


def test_a_pre_image_of_a_file_at_the_cap_with_a_long_accented_path_is_read_back(data_dir):
    path = "/".join(["ñ" * 60] * 16)[:1000]
    before = b"a" * FILE_MAX_BYTES
    change = Change("edit", path, tuple(path.split("/")), (0, 0), before, (0, 0), b"b\n", 0o644,
                    "lf", False, True, ("x",), 1, 1)
    undo.keep(data_dir, "c" * 32, change, "f" * 64)
    key = b"k" * 32
    pre = undo.load(data_dir, "c" * 32, key=key, row_path_hmac=path_hmac(key, path),
                    row_old_bytes=len(before))
    assert pre.before == before and pre.path == path


# -- 5 ------------------------------------------------------------------------------------------


def test_a_returning_line_with_a_tab_is_written_back_and_shown_visible(tmp_path):
    folder = tmp_path / "carpeta"
    (folder / "src").mkdir(parents=True)
    before = b"uno\n\tdos\ntres\n"
    after = b"uno\nDOS\ntres\n"
    (folder / "src" / "m.txt").write_bytes(after)
    info = os.lstat(folder.resolve())
    root = Root(folder.resolve(), info.st_dev, info.st_ino)
    pre = undo.PreImage("c" * 32, "f" * 64, "src/m.txt", "edit", before,
                        hashlib.sha256(before).hexdigest(), hashlib.sha256(after).hexdigest(),
                        0o644)
    change = undo.prepare_undo(root, pre)
    assert change.new_raw == before  # the file's own bytes, back as they were
    assert "+<U+0009>dos" in change.diff and "-DOS" in change.diff


# -- 6 ------------------------------------------------------------------------------------------


def test_undo_while_a_plan_is_in_course_is_a_closed_refusal_with_its_row(conn, data_dir, folder):
    assert "workspace_busy" in UNDO_CODES
    session = _edited(conn, data_dir, folder)
    holder: dict = {}

    def busy(_terminal):
        holder["conversation"]._plan_busy = True

    terminal = ScriptedTerminal([f"/workspace {folder.root}", Action(busy), "/undo"], [CODE])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording(RESPONSES),
                                           environ={}, mcp_config=lambda: NO_LIST)
    holder["conversation"] = conversation
    asyncio.run(conversation.run(session_id=session))
    assert "refused: undo: workspace_busy" in terminal.text and _app(folder) == APP_AFTER
    assert _undos(conn) == [("workspace_busy", "not_asked", "refused")]


# -- 7 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("column", ["old_bytes", "new_bytes"])
def test_a_write_row_whose_sizes_disagree_with_its_copy_opens_no_box(conn, data_dir, folder,
                                                                      column):
    session = _edited(conn, data_dir, folder)
    conn.execute(f"UPDATE workspace_writes SET {column} = {column} + 1")  # noqa: S608
    conn.commit()
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "pre_image_invalid" in text and "Undo approval requested" not in text
    assert _app(folder) == APP_AFTER
    assert _session(conn) == session
