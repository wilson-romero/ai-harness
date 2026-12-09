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


def test_012_applies_on_a_database_that_already_has_014(tmp_path):
    """`develop` ships 014 before this branch's 012: a database made there takes 012 after
    014 and ends with the schema of a fresh database (which applies 012 before 014)."""
    from harness.storage.database import connect, migrate
    from tests.unit.test_workspace_audit import _migrations_without, _schema

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    earlier = migrate(conn, _migrations_without(tmp_path, "earlier", 12, 15, 17, 18, 19, 20, 21,
                                                    22, 23, 24, 25))
    assert 12 not in earlier and earlier[-1] == 16  # 016 (workspace-search) needs no 012
    assert "workspace_writes" not in {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master")}
    assert migrate(conn) == [12, 15, 17, 18, 19, 20, 21, 22, 23, 24, 25]  # 024 memory-curator; 023 memory-capture; 022 memory-search; 021 memory-recall; 015 (workspace-undo) refers to 012's table; 018 code-run
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = connect(fresh_dir)
    migrate(fresh, MIGRATIONS_DIR)
    assert _schema(conn) == _schema(fresh)
    assert record_write(conn, KEY, CALL, kind="edit", code="home_unknown", state="refused")


def test_finish_write_closes_an_applying_row(conn):
    call_id = record_write(conn, KEY, CALL, kind="edit", code="uncertain", state="applying",
                           approval="granted", means="code", approval_hash="a" * 64)
    finish_write(conn, call_id, code="ok", state="applied", duration_ms=3)
    assert tuple(conn.execute("SELECT state, code FROM workspace_writes").fetchone()) == \
        ("applied", "ok")
    assert tuple(conn.execute("SELECT status FROM tool_calls").fetchone()) == ("completed",)
