"""Third independent review of #63, BAJA-6: 018 was edited in place while its branch was open.
Migration 020 rebuilds `workspace_runs` with the merged CHECK, so that three databases end the
same: a fresh one, one that stopped at 016, and one that applied an earlier 018 whose CHECK
had no `denied_name_in_argv`. Each can then store that row."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.storage.database import MIGRATIONS_DIR, connect, migrate
from tests.unit.test_workspace_audit import _schema

OLD_CODE = " 'denied_name_in_argv',"


def _shipped(tmp_path: Path, name: str, *, upto: int, old_018: bool = False) -> Path:
    folder = tmp_path / name
    folder.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
        if int(path.name[:3]) > upto:
            continue
        text = path.read_text("utf-8")
        if old_018 and path.name.startswith("018_"):
            assert OLD_CODE in text
            text = text.replace(OLD_CODE, "")
        (folder / path.name).write_text(text, "utf-8")
    return folder


def _database(tmp_path: Path, name: str):
    data = tmp_path / name
    data.mkdir()
    return connect(data)


def _store_refused_row(conn) -> None:
    """A model's refused run with `denied_name_in_argv`, as `run_flow.refuse_run` stores it."""
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        "INSERT INTO workspace_runs (call_id, session_id, source, code, approval, state, "
        "created_at) VALUES ('c1', 's1', 'model', 'denied_name_in_argv', 'not_asked', "
        "'refused', '2026-11-29T00:00:00+00:00')")


def _fresh(tmp_path: Path):
    conn = _database(tmp_path, "fresh")
    migrate(conn, MIGRATIONS_DIR)
    return conn


@pytest.mark.parametrize("start", ["fresh", "at-016", "old-018"])
def test_every_database_ends_with_one_schema_that_stores_the_new_code(tmp_path, start):
    conn = _database(tmp_path, "db")
    if start == "at-016":
        migrate(conn, _shipped(tmp_path, "shipped", upto=16))
    elif start == "old-018":
        migrate(conn, _shipped(tmp_path, "shipped", upto=19, old_018=True))
        with pytest.raises(Exception, match="CHECK"):
            _store_refused_row(conn)  # the earlier CHECK: the audit row of the refusal fails
    applied = migrate(conn)
    assert 20 in applied
    fresh = _fresh(tmp_path)
    assert _schema(conn) == _schema(fresh)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    _store_refused_row(conn)
    assert [tuple(r) for r in conn.execute("SELECT code FROM workspace_runs")] == [
        ("denied_name_in_argv",)]
    conn.close()
    fresh.close()


def test_the_rows_of_an_earlier_018_are_kept(tmp_path):
    conn = _database(tmp_path, "db")
    migrate(conn, _shipped(tmp_path, "shipped", upto=19, old_018=True))
    conn.execute("INSERT INTO sessions (session_id, name, project_id, provider, remote_ref, "
                 "status, created_at, updated_at) VALUES ('s0', 'Vieja', NULL, 'mock', NULL, "
                 "'active', '2026-11-01T00:00:00+00:00', '2026-11-01T00:00:00+00:00')")
    conn.execute("INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
                 "args_bytes, status, created_at) VALUES ('c0', 'workspace', 'run', 'write', "
                 "'allowed', 'allowed', 0, 'completed', 'a')")
    conn.execute(
        "INSERT INTO workspace_runs (call_id, session_id, source, code, approval, state, "
        "program, exit_code, stop_reason, created_at) VALUES ('c0', 's0', 'person', 'ok', "
        "'granted', 'completed', 'python', 0, 'exit', '2026-11-29T00:00:00+00:00')")
    conn.commit()
    assert migrate(conn) == [20, 21, 22, 23, 24, 25]  # 024 memory-curator; 023 memory-capture; 022 memory-search; 021 memory-recall
    assert [tuple(r) for r in conn.execute(
        "SELECT call_id, program, exit_code FROM workspace_runs")] == [("c0", "python", 0)]
    conn.close()
