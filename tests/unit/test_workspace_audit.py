"""The audit of a work-folder call (workspace-tools D7, B1-5): no path, no text."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from harness.storage.database import open_database
from harness.workspace import audit as audit_module
from harness.workspace.audit import path_hmac, record_call
from harness.workspace.codes import CODES, EVENT_CODES, SEARCH_CODES

MIGRATIONS = Path(audit_module.__file__).resolve().parent.parent / "storage" / "migrations"
MIGRATION = MIGRATIONS / "016_workspace_search_codes.sql"  # the last one to set the CHECK


def _listed(path: Path) -> tuple[str, ...]:
    sql = path.read_text(encoding="utf-8")
    listed = re.search(r"code IN\s*\((.*?)\)\)", sql, re.S).group(1)
    return tuple(re.findall(r"'([a-z_]+)'", listed))


def test_the_migration_lists_exactly_the_codes():
    assert _listed(MIGRATION) == EVENT_CODES
    # 014 only adds to 011's list (windows-parity-5) and 016 to 014's (workspace-search): no
    # stored code becomes invalid.
    first = _listed(MIGRATIONS / "011_workspace_events.sql")
    assert set(first) < set(CODES)
    assert _listed(MIGRATIONS / "014_workspace_codes.sql") == CODES


def test_014_keeps_the_rows_and_takes_the_new_codes(tmp_path: Path):
    from harness.storage.database import connect, migrate

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    migrate(conn, _migrations_without(tmp_path, "before-014", 14, 15, 16, 17, 18, 20))

    def call(code: str) -> str:
        return record_call(conn, b"k" * 32, tool="read", canonical_args=b'{"path":"a"}',
                           code=code, relative="a", result_bytes=None, duration_ms=1,
                           root_refused=True)

    kept = call("home")
    with pytest.raises(sqlite3.IntegrityError):
        call("home_unknown")
    assert migrate(conn) == [14, 15, 16, 17, 18, 20]  # 020 rebuilds 018 (third review of #63); 015 (workspace-undo), 016 (workspace-search), 017, 018 (code-run) after
    rows = conn.execute("SELECT call_id, code FROM workspace_events").fetchall()
    assert [tuple(row) for row in rows] == [(kept, "home")]
    for code in ("home_unknown", "system_folder", "too_large_to_check"):
        call(code)
    assert conn.execute("SELECT COUNT(*) FROM workspace_events").fetchone()[0] == 4
    conn.close()


def test_016_keeps_the_rows_and_takes_the_search_codes(tmp_path: Path):
    from harness.storage.database import connect, migrate

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    migrate(conn, _migrations_without(tmp_path, "before-016", 16, 18, 20))

    def call(code: str) -> str:
        return record_call(conn, b"k" * 32, tool="grep", canonical_args=b'{"pattern":"a"}',
                           code=code, relative=None, result_bytes=None, duration_ms=1)

    kept = call("home_unknown")
    with pytest.raises(sqlite3.IntegrityError):
        call("pattern_too_slow")
    assert migrate(conn) == [16, 18, 20]  # and 018 (code-run), 020 its codes
    rows = conn.execute("SELECT call_id, code FROM workspace_events").fetchall()
    assert [tuple(row) for row in rows] == [(kept, "home_unknown")]
    for code in SEARCH_CODES:
        call(code)
    assert conn.execute("SELECT COUNT(*) FROM workspace_events").fetchone()[0] == 4
    conn.close()


def _rows(conn):
    calls = conn.execute("SELECT * FROM tool_calls").fetchall()
    events = conn.execute("SELECT * FROM workspace_events").fetchall()
    return calls, events


def test_each_outcome_leaves_its_rows(tmp_path: Path):
    conn = open_database(tmp_path / "data")
    key = b"k" * 32
    cases = [
        ("ok", False, ("allowed", "allowed", "completed", None)),
        ("dot_component", False, ("denied", "argument_invalid", "denied", None)),
        ("denied_name", False, ("denied", "argument_invalid", "denied", None)),
        ("link", False, ("allowed", "allowed", "failed", "tool_error")),
        ("credential_in_file", False, ("allowed", "allowed", "failed", "tool_error")),
        ("harness_repo", True, ("denied", "server_not_allowed", "denied", None)),
        # Found by a call the policy allowed (review of d0a65d8, finding 6): what the plan sees.
        ("workspace_changed", False, ("allowed", "allowed", "failed", "tool_error")),
        ("timeout", False, ("allowed", "allowed", "timeout", "timeout")),
        ("interrupted", False, ("allowed", "allowed", "failed", "interrupted")),
    ]
    for code, root_refused, expected in cases:
        call_id = record_call(conn, key, tool="read", canonical_args=b'{"path":"a/b.txt"}',
                              code=code, relative="secret-name/b.txt", result_bytes=None,
                              duration_ms=1, root_refused=root_refused)
        row = conn.execute(
            "SELECT decision, reason, status, error_code, server FROM tool_calls "
            "WHERE call_id = ?", (call_id,)).fetchone()
        assert tuple(row)[:4] == expected and row[4] == "workspace"
        event = conn.execute("SELECT code, path_hmac FROM workspace_events WHERE call_id = ?",
                             (call_id,)).fetchone()
        assert event[0] == code and event[1] == path_hmac(key, "secret-name/b.txt")


def test_no_row_holds_the_path_or_a_name(tmp_path: Path):
    conn = open_database(tmp_path / "data")
    record_call(conn, b"k" * 32, tool="read", canonical_args=b'{"path":"secret-name/b.txt"}',
                code="ok", relative="secret-name/b.txt", result_bytes=10, duration_ms=1)
    for table in ("tool_calls", "workspace_events"):
        for row in conn.execute(f"SELECT * FROM {table}").fetchall():  # noqa: S608 - test
            assert not any("secret-name" in str(value) for value in row)


def test_the_path_hmac_has_its_own_domain():
    key = b"k" * 32
    import hashlib
    import hmac

    plain = hmac.new(key, b"a.txt", hashlib.sha256).hexdigest()
    assert path_hmac(key, "a.txt") != plain and len(path_hmac(key, "a.txt")) == 64


def _migrations_without(tmp_path: Path, name: str, *versions: int) -> Path:
    from harness.storage.database import MIGRATIONS_DIR

    shipped = tmp_path / name
    shipped.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
        if int(path.name[:3]) not in versions:
            (shipped / path.name).write_text(path.read_text("utf-8"), "utf-8")
    return shipped


def _schema(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY name")]


@pytest.mark.parametrize(("absent", "later"), [
    ((11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25),
     [11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]),
    ((11, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25), [11, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25]),  # 024 memory-curator; 023 memory-capture; 022 memory-search; 021 memory-recall  # 017 output style, 018 code-run, 019 memory-remember, 020 its codes
])
def test_011_applies_on_a_database_at_010_and_at_013(tmp_path: Path, absent, later):
    """The gap is harmless in both orders: a database at 010 (before 011 and 013) and one
    that already has 013 (made by `develop` before this branch) both take 011 and end with
    the schema of a fresh database."""
    from harness.storage.database import MIGRATIONS_DIR, connect, migrate

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    earlier = migrate(conn, _migrations_without(tmp_path, "earlier", *absent))
    assert 11 not in earlier and earlier[-1] == (13 if 13 not in absent else 12)
    assert migrate(conn) == later
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = connect(fresh_dir)
    migrate(fresh, MIGRATIONS_DIR)
    assert _schema(conn) == _schema(fresh)
    conn.close()
    fresh.close()


@pytest.mark.parametrize(("absent", "later"),
                         [((), []), ((15, 16, 18, 19, 20), [15, 16, 18, 19, 20]),
                          ((16, 18, 19, 20), [16, 18, 19, 20])],
                         ids=["fresh", "at-014", "with-015"])
def test_016_applies_after_015_and_rebuilds_only_workspace_events(tmp_path: Path, absent,
                                                                  later):
    """`/undo`'s 015 (#56) and this 016 on a fresh database, on one at 014 and on one that
    already has 015: the same schema as a fresh one, and 016 leaves every object but
    `workspace_events` exactly as 015 made it (nothing of `workspace_undos` is undone)."""
    from harness.storage.database import MIGRATIONS_DIR, connect, migrate

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    migrate(conn, _migrations_without(tmp_path, "earlier", *absent))

    def others(rows):  # 018 (code-run) and 019 (memory-remember) only add their own tables
        return {row for row in rows if "workspace_events" not in row[1]
                and "workspace_runs" not in row[1] and "memory_notes" not in row[1]}

    before = others(_schema(conn))
    assert migrate(conn) == later
    after = others(_schema(conn))
    if 15 not in absent:
        assert after == before  # 016 touched nothing else
    assert any(row[1] == "workspace_undos" for row in after)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert [r[0] for r in conn.execute("SELECT version FROM schema_migrations "
                                       "ORDER BY version")][-10:] == [16, 17, 18, 19, 20, 21, 22, 23, 24, 25]
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = connect(fresh_dir)
    migrate(fresh, MIGRATIONS_DIR)
    assert _schema(conn) == _schema(fresh)
    conn.close()
    fresh.close()


def test_018_applies_on_a_database_that_already_has_019(tmp_path: Path):
    """`develop` shipped 019 (memory-remember, #61) before 018 (code-run, #63): a database it
    made has the gap at 018. 018 then applies alone, adds only `workspace_runs` and its
    indexes, and the end is the schema of a fresh database."""
    from harness.storage.database import MIGRATIONS_DIR, connect, migrate

    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    earlier = migrate(conn, _migrations_without(tmp_path, "develop-at-019", 18, 20))
    assert earlier[-6:] == [19, 21, 22, 23, 24, 25] and 18 not in earlier  # 021, 022 memory-recall; 023 memory-capture; 024 memory-curator
    before = set(_schema(conn))
    assert migrate(conn) == [18, 20]  # 020 rebuilds 018's table (third review of #63)
    after = set(_schema(conn))
    assert before <= after
    assert {row[1] for row in after - before} == {
        "workspace_runs", "idx_workspace_runs_session", "idx_workspace_runs_state"}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = connect(fresh_dir)
    migrate(fresh, MIGRATIONS_DIR)
    assert _schema(conn) == _schema(fresh)
    conn.close()
    fresh.close()
