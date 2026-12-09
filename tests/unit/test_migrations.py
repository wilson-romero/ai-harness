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
    assert migrate(conn, MIGRATIONS_DIR)[0] == 24  # 025 (permission-modes) follows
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
    # Review of #79, item 8: exactly the shape `utc_now()` writes, nothing after it.
    {"created_at": NOW + " libre"},
    {"created_at": "2026-12-01T17:05:12.123456+00:00xx"},
    {"created_at": "2026-12-01T17:05:12+05:00"},
    {"created_at": "2026-12-01T17:05:12.123+00:00"},
    {"created_at": "2026-12-01T17:05"},
    {"updated_at": "2026-12-01T17:yy:12.123456+00:00"},
    {"day": "2026-99-01"},
    {"session_id": "no es una sesión"},
    {"kind": "run", "session_id": SID},
    {"kind": "digest", "session_id": None},
    {"kind": "lesson", "session_id": None},
])
def test_the_checks_refuse_what_is_not_in_their_closed_lists(tmp_path, values):
    conn = _fresh(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        _digest_row(conn, **values)


@pytest.mark.parametrize("value", ["2026-12-01T17:05:12+00:00", NOW])
def test_both_shapes_of_utc_now_are_taken(tmp_path, value):
    conn = _fresh(tmp_path)
    _digest_row(conn, created_at=value, updated_at=value)


@pytest.mark.parametrize("session", ["x" * 36, SID.upper(), SID.replace("-", "_"),
                                     "0190aaaa-0000-7000-8000-00000000000g"])
def test_a_session_id_is_a_uuid_by_its_own_check(tmp_path, session):
    """The reference to `sessions` binds it only while foreign keys are on; the CHECK binds it
    by itself (review of #79, item 8)."""
    conn = _fresh(tmp_path)
    conn.execute("PRAGMA foreign_keys = OFF")
    with pytest.raises(sqlite3.IntegrityError):
        _digest_row(conn, session_id=session)


# Second review of #79, item 1: every row the design names for D2-D7, by kind, session and
# outcome. Only a pass has no session; a lesson that was refused or is uncertain may have none
# (an answer off the format, an uncertain distill turn, a `source` that is not one of the
# digests sent: there is no source digest, so no session), and a written lesson always has the
# session of its one source digest (D16). `running` is a pass's state only.
ACCEPTED = [
    ("run", None, "running", "running"),
    ("run", None, "applied", "ok"),
    ("run", None, "refused", "busy"),
    ("run", None, "uncertain", "uncertain"),
    ("digest", SID, "pending", "pending"),
    ("digest", SID, "applied", "ok"),
    ("digest", SID, "refused", "unsafe_target"),
    ("digest", SID, "refused", "conflict"),
    ("digest", SID, "refused", "write_failed"),
    ("digest", SID, "refused", "too_large"),
    ("digest", SID, "refused", "cap_day"),
    ("digest", SID, "refused", "credential"),
    ("digest", SID, "uncertain", "uncertain"),
    ("context", SID, "pending", "pending"),
    ("context", SID, "applied", "ok"),
    ("context", SID, "refused", "conflict_context"),
    ("context", SID, "refused", "lost"),
    ("context", SID, "uncertain", "uncertain"),
    ("archive", SID, "pending", "pending"),
    ("archive", SID, "applied", "ok"),
    ("archive", SID, "refused", "changed_outside"),
    ("archive", SID, "refused", "missing"),
    ("lesson", SID, "pending", "pending"),
    ("lesson", SID, "applied", "ok"),
    ("lesson", SID, "refused", "evidence"),
    ("lesson", SID, "refused", "credential"),
    ("lesson", None, "refused", "format"),
    ("lesson", None, "refused", "evidence"),
    ("lesson", None, "uncertain", "uncertain"),
    ("forget", SID, "pending", "pending"),
    ("forget", SID, "applied", "ok"),
    ("forget", SID, "refused", "declined"),
    ("forget", SID, "refused", "changed_outside"),
]
REJECTED = [
    ("run", SID, "running", "running"),
    ("run", SID, "applied", "ok"),
    ("digest", None, "applied", "ok"),
    ("digest", None, "refused", "conflict"),
    ("context", None, "applied", "ok"),
    ("archive", None, "refused", "missing"),
    ("forget", None, "applied", "ok"),
    ("lesson", None, "applied", "ok"),
    ("lesson", None, "pending", "pending"),
    ("digest", SID, "running", "running"),
    ("lesson", None, "running", "running"),
]


def _row(kind, session, state, code) -> dict:
    written = state in ("pending", "applied") and kind != "run"
    return {"curation_id": "cur-00000000000000aa", "kind": kind, "session_id": session,
            "state": state, "code": code, "path_hmac": HEX if written else None,
            "content_hmac": HEX if written else None, "note_bytes": 700 if written else None}


@pytest.mark.parametrize(("kind", "session", "state", "code"), ACCEPTED)
def test_each_row_the_design_names_is_taken(tmp_path, kind, session, state, code):
    conn = _fresh(tmp_path)
    _digest_row(conn, **_row(kind, session, state, code))


@pytest.mark.parametrize(("kind", "session", "state", "code"), REJECTED)
def test_a_row_without_its_session_or_with_one_it_cannot_have_is_refused(
        tmp_path, kind, session, state, code):
    conn = _fresh(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        _digest_row(conn, **_row(kind, session, state, code))


def test_archived_takes_only_its_states(tmp_path):
    conn = _fresh(tmp_path)
    for state in ("no", "linked", "yes", "changed_outside", "missing"):
        conn.execute("UPDATE memory_captures SET archived = ?", (state,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE memory_captures SET archived = 'borrada'")


# -- no column of free text (oracle of task 1.4) -------------------------------------------------
#
# Behavioural since the review of #79 (item 8): a TEXT column is bound when the database
# refuses every probe of free text for it in an otherwise valid row; a CHECK that names the
# column in some `length(...)` no longer counts by itself. A column that references another
# table's key is probed with foreign keys on: the reference binds it.

_SOURCES_ROW = {"curation_id": "cur-0123456789abcdef", "capture_id": "cap-0000000000000001"}


def _probes(valid: str) -> list[str]:
    return ["texto libre de una nota", valid + " libre", valid + "x", "x" * len(valid),
            valid[:-1] + "x", "Z" + valid[1:], valid.upper()]


def free_text_columns(conn: sqlite3.Connection, table: str, valid: dict) -> list[str]:
    """TEXT columns of `table` for which some probe of free text is stored."""
    conn.execute("PRAGMA foreign_keys = ON")
    free = []
    for column in conn.execute(f"PRAGMA table_info({table})").fetchall():
        name = column["name"]
        if column["type"].upper() != "TEXT":
            continue
        for probe in _probes(valid[name]):
            if probe == valid[name]:
                continue
            row = {**valid, name: probe}
            conn.execute("SAVEPOINT probe")
            try:
                conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES "
                             f"({', '.join('?' for _ in row)})", tuple(row.values()))
            except sqlite3.IntegrityError:
                stored = False
            else:
                stored = True
            conn.execute("ROLLBACK TO probe")
            conn.execute("RELEASE probe")
            if stored:
                free.append(name)
                break
    return free


def _digest_values() -> dict:
    return {"curation_id": "cur-0123456789abcdef", "kind": "digest", "session_id": SID,
            "state": "applied", "code": "ok", "path_hmac": HEX, "content_hmac": HEX,
            "note_bytes": 775, "day": "2026-12-01", "created_at": NOW, "updated_at": NOW}


def test_no_column_of_the_curation_s_record_holds_free_text(tmp_path):
    conn = _fresh(tmp_path)
    assert free_text_columns(conn, "memory_curations", _digest_values()) == []
    _digest_row(conn)
    conn.execute("DELETE FROM memory_curation_sources")
    assert free_text_columns(conn, "memory_curation_sources", _SOURCES_ROW) == []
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
    assert free_text_columns(conn, "mutant_curations",
                             {**_digest_values(), "title": "un título"}) == ["title"]


def test_the_oracle_says_no_to_a_check_that_only_counts_characters(tmp_path):
    """The review's case: a CHECK on `length(...)` alone binds no text."""
    conn = _fresh(tmp_path)
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'memory_curations'"
                          ).fetchone()
    mutated = sql.replace("memory_curations", "mutant_curations", 1).replace(
        "curation_id ", "title TEXT CHECK (length(title) <= 40),\n    curation_id ", 1)
    conn.execute(mutated)
    assert free_text_columns(conn, "mutant_curations",
                             {**_digest_values(), "title": "un título"}) == ["title"]
