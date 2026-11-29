"""The rows of an undo (workspace-undo D4, D8, migration 015): codes, states, one level in the
database, no path, and recovery of an undo left `applying`."""

from __future__ import annotations

import re
import sqlite3

import pytest

from harness.mcp.audit import call_lock
from harness.storage.database import MIGRATIONS_DIR
from harness.workspace.codes import UNDO_CODES, UNDO_RESULT_CODES, WRITE_RESULT_CODES
from harness.workspace.undo_flow import finish_undo, record_undo, recover_undos

KEY = b"k" * 32
SESSION = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def session(conn):
    conn.execute("INSERT INTO sessions (session_id, name, provider, status, created_at, "
                 "updated_at) VALUES (?, 'demo', 'mock', 'active', 'now', 'now')", (SESSION,))
    conn.commit()
    return SESSION


@pytest.fixture
def target(conn):
    """A write row the undo rows can point to."""
    from harness.workspace.audit import WriteCall, record_write

    return record_write(conn, KEY, WriteCall("edit", b"{}", "src/app.py"), kind="edit",
                        code="ok", state="not_approved", approval="rejected", means="code",
                        approval_hash="a" * 64)


def _check_list(column: str) -> tuple[str, ...]:
    sql = (MIGRATIONS_DIR / "015_workspace_undos.sql").read_text(encoding="utf-8")
    block = re.search(rf"{column}\s+TEXT NOT NULL CHECK \({column} IN\s*\(([^)]*)\)", sql)
    return tuple(re.findall(r"'([a-z_]+)'", block.group(1)))


def test_the_code_check_lists_exactly_the_undo_result_codes():
    assert _check_list("code") == UNDO_RESULT_CODES
    assert UNDO_RESULT_CODES == (*WRITE_RESULT_CODES, *UNDO_CODES)


def test_the_rows_hold_hashes_and_sizes_never_the_path(conn, session, target):
    call_id = record_undo(conn, KEY, session_id=session, target=target, code="ok",
                          state="not_approved", approval="rejected", means="code",
                          approval_hash="b" * 64, relative="src/app.py", old_bytes=10,
                          new_bytes=12, diff_bytes=40)
    row = conn.execute("SELECT * FROM workspace_undos WHERE call_id = ?", (call_id,)).fetchone()
    assert row["path_hmac"] and len(row["path_hmac"]) == 64
    assert row["target_call_id"] == target and row["session_id"] == session
    assert "src/app.py" not in " ".join(str(v) for v in tuple(row))
    tool = conn.execute("SELECT tool, operation, status, reason, plan_id FROM tool_calls "
                        "WHERE call_id = ?", (call_id,)).fetchone()
    assert tuple(tool) == ("undo", "write", "denied", "write_requires_approval", None)


def test_a_refusal_without_a_target_is_recorded(conn, session):
    call_id = record_undo(conn, KEY, session_id=session, target=None, code="nothing_to_undo",
                          state="refused")
    row = conn.execute("SELECT code, state, target_call_id FROM workspace_undos "
                       "WHERE call_id = ?", (call_id,)).fetchone()
    assert tuple(row) == ("nothing_to_undo", "refused", None)


def test_the_database_refuses_a_second_applied_undo_of_one_write(conn, session, target):
    record_undo(conn, KEY, session_id=session, target=target, code="ok", state="applied",
                approval="granted", means="code", approval_hash="b" * 64)
    with pytest.raises(sqlite3.IntegrityError):
        record_undo(conn, KEY, session_id=session, target=target, code="uncertain",
                    state="applying", approval="granted", means="code",
                    approval_hash="c" * 64)
    # A refused one is never in the way.
    record_undo(conn, KEY, session_id=session, target=target, code="nothing_to_undo",
                state="refused")


def test_an_applied_undo_must_say_ok_and_be_granted(conn, session, target):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO workspace_undos (call_id, session_id, target_call_id, code, "
                     "approval, state, created_at) VALUES ('x', ?, ?, 'no_match', 'granted', "
                     "'applied', 'now')", (session, target))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO workspace_undos (call_id, session_id, target_call_id, code, "
                     "approval, state, created_at) VALUES ('y', ?, ?, 'ok', 'not_asked', "
                     "'applied', 'now')", (session, target))


def test_an_undo_left_applying_by_a_dead_process_becomes_uncertain(conn, data_dir, session,
                                                                   target):
    call_id = record_undo(conn, KEY, session_id=session, target=target, code="uncertain",
                          state="applying", approval="granted", means="code",
                          approval_hash="b" * 64)
    lock = call_lock(data_dir, call_id)
    assert lock.acquire()
    try:
        assert recover_undos(conn, data_dir) == 0  # a live process holds its lock
    finally:
        lock.release()
    assert recover_undos(conn, data_dir) == 1
    assert tuple(conn.execute("SELECT state, code FROM workspace_undos").fetchone()) == \
        ("uncertain", "uncertain")
    assert tuple(conn.execute("SELECT status, error_code FROM tool_calls WHERE call_id = ?",
                              (call_id,)).fetchone()) == ("failed", "interrupted")


def test_finish_closes_the_open_rows(conn, session, target):
    call_id = record_undo(conn, KEY, session_id=session, target=target, code="uncertain",
                          state="applying", approval="granted", means="button",
                          approval_hash="b" * 64)
    finish_undo(conn, call_id, code="ok", state="applied", duration_ms=3)
    assert tuple(conn.execute("SELECT state, code FROM workspace_undos").fetchone()) == \
        ("applied", "ok")
    assert conn.execute("SELECT status FROM tool_calls WHERE call_id = ?",
                        (call_id,)).fetchone()[0] == "completed"


def test_015_applies_on_a_database_that_already_has_014(tmp_path):
    from harness.storage.database import connect, migrate
    from tests.unit.test_workspace_audit import _migrations_without

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    try:
        earlier = migrate(conn, _migrations_without(tmp_path, "earlier", 15, 17))
        assert 15 not in earlier and 14 in earlier
        assert migrate(conn) == [15, 17]
        assert "workspace_undos" in {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master")}
    finally:
        conn.close()
