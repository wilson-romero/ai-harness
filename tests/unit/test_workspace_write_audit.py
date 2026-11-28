"""The rows of a write (workspace-write D8, migration 012): codes, states and recovery."""

from __future__ import annotations

import re

import pytest

from harness.mcp.audit import call_lock
from harness.storage.database import MIGRATIONS_DIR
from harness.workspace.audit import (
    WriteCall,
    finish_write,
    record_write,
    recover_writes,
)
from harness.workspace.codes import WRITE_RESULT_CODES

KEY = b"k" * 32
CALL = WriteCall("edit", b'{"path":"src/app.py"}', "src/app.py")


def _check_list(column: str) -> tuple[str, ...]:
    sql = (MIGRATIONS_DIR / "012_workspace_writes.sql").read_text(encoding="utf-8")
    block = re.search(rf"{column}\s+TEXT NOT NULL CHECK \({column} IN\s*\(([^)]*)\)", sql)
    return tuple(re.findall(r"'([a-z_]+)'", block.group(1)))


def test_the_code_check_lists_exactly_the_write_result_codes():
    assert _check_list("code") == WRITE_RESULT_CODES


def test_the_rows_hold_hashes_and_sizes_never_the_path(conn):
    call_id = record_write(conn, KEY, CALL, kind="edit", code="ok", state="not_approved",
                           approval="rejected", means="code", approval_hash="a" * 64,
                           old_bytes=10, new_bytes=12, diff_bytes=40)
    row = conn.execute("SELECT * FROM workspace_writes WHERE call_id = ?", (call_id,)).fetchone()
    assert row["path_hmac"] and len(row["path_hmac"]) == 64
    assert "src/app.py" not in " ".join(str(v) for v in tuple(row))
    tool = conn.execute("SELECT operation, status, reason FROM tool_calls WHERE call_id = ?",
                        (call_id,)).fetchone()
    assert tuple(tool) == ("write", "denied", "write_requires_approval")


def test_an_applied_row_must_say_ok(conn):
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO workspace_writes (call_id, kind, code, approval, state, "
                     "created_at) VALUES ('x', 'edit', 'no_match', 'granted', 'applied', 'now')")


def test_a_write_left_applying_by_a_dead_process_becomes_uncertain(conn, data_dir):
    call_id = record_write(conn, KEY, CALL, kind="edit", code="uncertain", state="applying",
                           approval="granted", means="code", approval_hash="a" * 64)
    lock = call_lock(data_dir, call_id)
    assert lock.acquire()
    try:
        assert recover_writes(conn, data_dir) == 0  # a live process holds its lock
    finally:
        lock.release()
    assert recover_writes(conn, data_dir) == 1
    assert tuple(conn.execute("SELECT state, code FROM workspace_writes").fetchone()) == \
        ("uncertain", "uncertain")
    assert tuple(conn.execute("SELECT status, error_code FROM tool_calls").fetchone()) == \
        ("failed", "interrupted")


def test_finish_write_closes_an_applying_row(conn):
    call_id = record_write(conn, KEY, CALL, kind="edit", code="uncertain", state="applying",
                           approval="granted", means="code", approval_hash="a" * 64)
    finish_write(conn, call_id, code="ok", state="applied", duration_ms=3)
    assert tuple(conn.execute("SELECT state, code FROM workspace_writes").fetchone()) == \
        ("applied", "ok")
    assert tuple(conn.execute("SELECT status FROM tool_calls").fetchone()) == ("completed",)
