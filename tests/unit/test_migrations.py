"""memory-curator D11: migration 024 (`memory_curations`, `memory_curation_sources`,
`memory_captures.archived`). It applies over a database at 023 that already holds captures,
changes none of their data, and adds no column that could hold free text: every TEXT column of
the curation's record is bound by a CHECK (a closed list, a fixed length, hex only), as the
convention «SQLite without text» of migration 023 says."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from harness.storage.database import MIGRATIONS_DIR, connect, migrate

SID = "0190aaaa-0000-7000-8000-00000000000a"
NOW = "2026-12-01T17:05:12.123456+00:00"
HEX = "ab" * 32


def _shipped(tmp_path: Path, upto: int) -> Path:
    folder = tmp_path / "shipped"
    folder.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
        if int(path.name[:3]) <= upto:
            (folder / path.name).write_text(path.read_text("utf-8"), "utf-8")
    return folder


def _at_023(tmp_path: Path) -> sqlite3.Connection:
    data = tmp_path / "data"
    data.mkdir()
    conn = connect(data)
    migrate(conn, _shipped(tmp_path, 23))
    conn.execute("INSERT INTO sessions (session_id, name, provider, status, created_at, "
                 "updated_at) VALUES (?, 'x', 'mock', 'active', ?, ?)", (SID, NOW, NOW))
    conn.execute("INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
                 "path_hmac, content_hmac, note_bytes, created_at) VALUES "
                 "('cap-0000000000000001', ?, 1, '2026-12-01', 'applied', 'ok', ?, ?, 700, ?)",
                 (SID, HEX, HEX, NOW))
    conn.commit()
    return conn


def _fresh(tmp_path: Path) -> sqlite3.Connection:
    conn = _at_023(tmp_path)
    migrate(conn, MIGRATIONS_DIR)
    return conn


def test_024_applies_over_023_and_keeps_every_capture(tmp_path):
    conn = _at_023(tmp_path)
    before = [tuple(r) for r in conn.execute("SELECT * FROM memory_captures")]
    assert migrate(conn, MIGRATIONS_DIR) == [24]
    after = conn.execute("SELECT * FROM memory_captures").fetchall()
    assert [tuple(r)[:-1] for r in after] == before
    assert [r["archived"] for r in after] == ["no"]
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(memory_curations)")}
    assert columns == {"curation_id", "kind", "session_id", "state", "code", "path_hmac",
                       "content_hmac", "note_bytes", "day", "created_at", "updated_at"}
    sources = {r["name"] for r in conn.execute("PRAGMA table_info(memory_curation_sources)")}
    assert sources == {"curation_id", "capture_id"}


def _digest_row(conn, **values):
    row = {"curation_id": "cur-0123456789abcdef", "kind": "digest", "session_id": SID,
           "state": "applied", "code": "ok", "path_hmac": HEX, "content_hmac": HEX,
           "note_bytes": 775, "day": "2026-12-01", "created_at": NOW, "updated_at": NOW,
           **values}
    conn.execute(f"INSERT INTO memory_curations ({', '.join(row)}) VALUES "
                 f"({', '.join('?' for _ in row)})", tuple(row.values()))


def test_a_digest_row_and_its_sources(tmp_path):
    conn = _fresh(tmp_path)
    _digest_row(conn)
    conn.execute("INSERT INTO memory_curation_sources VALUES "
                 "('cur-0123456789abcdef', 'cap-0000000000000001')")
    (row,) = conn.execute("SELECT kind, state, code, length(path_hmac) AS n "
                          "FROM memory_curations").fetchall()
    assert tuple(row) == ("digest", "applied", "ok", 64)
    with pytest.raises(sqlite3.IntegrityError):  # a source that is not a capture of the harness
        conn.execute("INSERT INTO memory_curation_sources VALUES "
                     "('cur-0123456789abcdef', 'cap-ffffffffffffffff')")


@pytest.mark.parametrize("values", [
    {"curation_id": "cur-0123"},
    {"curation_id": "cap-0123456789abcdef"},
    {"curation_id": "cur-0123456789ABCDEF"},
    {"kind": "preference"},
    {"state": "done"},
    {"code": "anything"},
    {"state": "applied", "code": "conflict"},
    {"state": "refused", "code": "ok"},
    {"state": "pending", "code": "ok"},
    {"path_hmac": "projects/demo-alpha/sessions/harness/2026-12-01-090001-harness-ab.md"[:64]},
    {"path_hmac": "z" * 64},
    {"content_hmac": "ab" * 31},
    {"note_bytes": -1},
    {"day": "ayer"},
    {"created_at": "texto libre de una nota"},
    {"session_id": "no es una sesión"},
    {"kind": "run", "session_id": SID},
    {"kind": "digest", "session_id": None},
])
def test_the_checks_refuse_what_is_not_in_their_closed_lists(tmp_path, values):
    conn = _fresh(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        _digest_row(conn, **values)


def test_archived_takes_only_its_states(tmp_path):
    conn = _fresh(tmp_path)
    for state in ("no", "linked", "yes", "changed_outside", "missing"):
        conn.execute("UPDATE memory_captures SET archived = ?", (state,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE memory_captures SET archived = 'borrada'")


# -- no column of free text (oracle of task 1.4) -------------------------------------------------

_CHECK_RE = re.compile(r"CHECK\s*\(", re.IGNORECASE)
_BINDS = re.compile(r"\bIN\s*\(|\blength\(|\bGLOB\b")


def _checks(sql: str) -> list[str]:
    """The text of every CHECK (...) of a CREATE TABLE, parentheses balanced."""
    found = []
    for match in _CHECK_RE.finditer(sql):
        depth, start = 1, match.end()
        for index in range(start, len(sql)):
            depth += {"(": 1, ")": -1}.get(sql[index], 0)
            if depth == 0:
                found.append(sql[start:index])
                break
    return found


def free_text_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    """TEXT columns of `table` that no CHECK binds by a closed list, a length or a pattern;
    a column that only references another table's key is bound by it."""
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
    checks = _checks(sql)
    referenced = {r["from"] for r in conn.execute(f"PRAGMA foreign_key_list({table})")}
    free = []
    for column in conn.execute(f"PRAGMA table_info({table})"):
        if column["type"].upper() != "TEXT" or column["name"] in referenced:
            continue
        name = re.compile(rf"\b{column['name']}\b")
        if not any(name.search(check) and _BINDS.search(check) for check in checks):
            free.append(column["name"])
    return free


def test_no_column_of_the_curation_s_record_holds_free_text(tmp_path):
    conn = _fresh(tmp_path)
    for table in ("memory_curations", "memory_curation_sources"):
        assert free_text_columns(conn, table) == [], table
    archived = [r for r in conn.execute("PRAGMA table_info(memory_captures)")
                if r["name"] == "archived"]
    assert len(archived) == 1


def test_the_oracle_says_no_to_a_title_column(tmp_path):
    """M7: a `title TEXT` without a CHECK makes the oracle above fail."""
    conn = _fresh(tmp_path)
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'memory_curations'"
                          ).fetchone()
    mutated = sql.replace("memory_curations", "mutant_curations", 1).replace(
        "curation_id ", "title TEXT,\n    curation_id ", 1)
    conn.execute(mutated)
    assert free_text_columns(conn, "mutant_curations") == ["title"]
