"""Parameterised queries. Callers own the transaction."""

from __future__ import annotations

import sqlite3
from uuid import UUID, uuid7

from harness.core.contracts import IN_FLIGHT, HistoryEntry, RequestStatus, Session, SessionStatus
from harness.core.response_mode import ResponseMode
from harness.storage.database import utc_now


def insert_session(conn: sqlite3.Connection, session: Session) -> None:
    conn.execute(
        "INSERT INTO sessions (session_id, name, project_id, provider, remote_ref, status,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            str(session.session_id),
            session.name,
            session.project_id,
            session.provider,
            session.remote_ref,
            session.status.value,
            session.created_at.isoformat(),
            session.updated_at.isoformat(),
        ),
    )
    # A new session starts in `auto`, the column's default (migration 008).
    if session.response_mode is not ResponseMode.AUTO:
        set_session_mode(conn, session.session_id, session.response_mode)
    if session.capture != "on":  # memory-capture D10: `on` is the column's default
        set_capture(conn, session.session_id, session.capture)


def get_session(conn: sqlite3.Connection, session_id: UUID) -> Session | None:
    row = conn.execute(
        "SELECT * FROM sessions WHERE session_id = ?", (str(session_id),)
    ).fetchone()
    return Session(**dict(row)) if row else None


def list_sessions(conn: sqlite3.Connection) -> list[Session]:
    rows = conn.execute("SELECT * FROM sessions ORDER BY updated_at DESC, session_id DESC")
    return [Session(**dict(row)) for row in rows]


def recent_sessions(conn: sqlite3.Connection, limit: int) -> list[Session]:
    """The newest `limit` sessions, in the order of `list_sessions`."""
    rows = conn.execute(
        "SELECT * FROM sessions ORDER BY updated_at DESC, session_id DESC LIMIT ?", (limit,))
    return [Session(**dict(row)) for row in rows]


def set_session_status(conn: sqlite3.Connection, session_id: UUID, status: SessionStatus) -> None:
    conn.execute(
        "UPDATE sessions SET status = ?, updated_at = ? WHERE session_id = ?",
        (status.value, utc_now(), str(session_id)),
    )


def set_session_mode(conn: sqlite3.Connection, session_id: UUID, mode: ResponseMode) -> None:
    conn.execute(
        "UPDATE sessions SET response_mode = ?, updated_at = ? WHERE session_id = ?",
        (mode.value, utc_now(), str(session_id)),
    )


def set_output_style(conn: sqlite3.Connection, session_id: UUID, style: str) -> None:
    """loop-prompt-economy D6: the session's output style (display only; the column's CHECK
    refuses any other word)."""
    conn.execute(
        "UPDATE sessions SET output_style = ?, updated_at = ? WHERE session_id = ?",
        (style, utc_now(), str(session_id)),
    )


def insert_request(
    conn: sqlite3.Connection,
    request_id: UUID,
    session_id: UUID,
    mode: ResponseMode | None = None,
) -> None:
    conn.execute(
        "INSERT INTO requests (request_id, session_id, status, started_at, requested_mode)"
        " VALUES (?, ?, ?, ?, ?)",
        (str(request_id), str(session_id), RequestStatus.PENDING.value, utc_now(),
         mode.value if mode is not None else None),
    )


def set_confirmed_mode(conn: sqlite3.Connection, request_id: UUID, mode: ResponseMode) -> None:
    """The mode the provider confirmed on its page; a later report replaces it (the page
    changed mode during the answer, response-mode D4)."""
    conn.execute(
        "UPDATE requests SET confirmed_mode = ? WHERE request_id = ?",
        (mode.value, str(request_id)),
    )


def set_request_status(
    conn: sqlite3.Connection,
    request_id: UUID,
    status: RequestStatus,
    *,
    error_code: str | None = None,
    duration_ms: int | None = None,
) -> None:
    finished_at = None if status in IN_FLIGHT else utc_now()
    conn.execute(
        "UPDATE requests SET status = ?, error_code = ?, duration_ms = ?, finished_at = ?"
        " WHERE request_id = ?",
        (status.value, error_code, duration_ms, finished_at, str(request_id)),
    )


def in_flight_requests(conn: sqlite3.Connection) -> dict[UUID, list[UUID]]:
    """Requests still pending or running, grouped by session."""
    rows = conn.execute(
        "SELECT session_id, request_id FROM requests WHERE status IN (?, ?) ORDER BY started_at",
        tuple(status.value for status in IN_FLIGHT),
    )
    grouped: dict[UUID, list[UUID]] = {}
    for row in rows:
        grouped.setdefault(UUID(row["session_id"]), []).append(UUID(row["request_id"]))
    return grouped


def insert_message(
    conn: sqlite3.Connection,
    *,
    session_id: UUID,
    request_id: UUID,
    role: str,
    content: str | None,
) -> None:
    conn.execute(
        "INSERT INTO messages (message_id, session_id, request_id, role, content, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (str(uuid7()), str(session_id), str(request_id), role, content, utc_now()),
    )


def history(conn: sqlite3.Connection, session_id: UUID) -> list[HistoryEntry]:
    rows = conn.execute(
        "SELECT m.request_id, r.status AS request_status, m.role, m.content, m.created_at,"
        " r.requested_mode, r.confirmed_mode"
        " FROM messages m JOIN requests r ON r.request_id = m.request_id"
        " WHERE m.session_id = ? ORDER BY m.created_at, m.message_id",
        (str(session_id),),
    )
    return [HistoryEntry(**dict(row)) for row in rows]


def insert_audit(
    conn: sqlite3.Connection,
    *,
    event_type: str,
    outcome: str,
    actor: str,
    session_id: UUID | None = None,
    request_id: UUID | None = None,
    run_id: str | None = None,
    detail: str | None = None,
) -> None:
    """Record what happened. There is deliberately no free-text column for content.

    `detail` is structured and built only from identifiers, hashes, counts and fixed names
    (step, attempt, limit), never from an input, a template or a model output.
    """
    conn.execute(
        "INSERT INTO audit_events (event_id, session_id, request_id, event_type, outcome, actor,"
        " created_at, run_id, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            str(uuid7()),
            str(session_id) if session_id else None,
            str(request_id) if request_id else None,
            event_type,
            outcome,
            actor,
            utc_now(),
            run_id,
            detail,
        ),
    )


def insert_request_context(
    conn: sqlite3.Connection,
    *,
    request_id: UUID,
    note_path: str,
    sha256: str,
    size_bytes: int,
    truncated: bool,
    part: str = "project",
) -> None:
    """Record that a note went out with a request, and in which part of its memory
    (memory-recall D13: `preference`, `start` or `project`). Path and hash only, never the
    text."""
    conn.execute(
        "INSERT INTO request_context (request_id, part, note_path, sha256, bytes, truncated)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (str(request_id), part, note_path, sha256, size_bytes, int(truncated)),
    )


def set_recall(conn: sqlite3.Connection, session_id: UUID, column: str, value: str) -> None:
    """memory-recall D8: `/recall [prefs] on|off` for the session (the column's CHECK refuses
    any other word)."""
    params = (value, utc_now(), str(session_id))
    if column == "recall":
        conn.execute("UPDATE sessions SET recall = ?, updated_at = ? WHERE session_id = ?",
                     params)
    elif column == "prefs":
        conn.execute("UPDATE sessions SET prefs = ?, updated_at = ? WHERE session_id = ?",
                     params)
    else:
        raise ValueError(f"unknown recall column: {column}")


def set_capture(conn: sqlite3.Connection, session_id: UUID, value: str) -> None:
    """memory-capture D10: `/capture on|off` for the session (the column's CHECK refuses any
    other word)."""
    conn.execute("UPDATE sessions SET capture = ?, updated_at = ? WHERE session_id = ?",
                 (value, utc_now(), str(session_id)))


class RemoteRefTaken(Exception):
    """The remote conversation is already bound to another session (migration 007)."""


def bind_remote_ref(conn: sqlite3.Connection, session_id: UUID, remote_ref: str) -> bool:
    """Store the remote conversation of a session that has none. False if it already has one:
    a reference, once bound, never changes. Raises RemoteRefTaken if another session holds
    it: one remote conversation belongs to one session at most."""
    try:
        cursor = conn.execute(
            "UPDATE sessions SET remote_ref = ?, updated_at = ?"
            " WHERE session_id = ? AND remote_ref IS NULL",
            (remote_ref, utc_now(), str(session_id)),
        )
    except sqlite3.IntegrityError:
        raise RemoteRefTaken from None
    return cursor.rowcount == 1


def completed_in_remote(conn: sqlite3.Connection, session_id: UUID) -> int:
    """Completed requests that went into the session's remote conversation: from the request
    that bound it onwards. Questions completed before the binding (when the identifier did
    not arrive) are in other remote conversations, not in this one."""
    row = conn.execute(
        "SELECT count(*) FROM requests WHERE session_id = ? AND status = ? AND started_at >= ("
        " SELECT r.started_at FROM audit_events a JOIN requests r ON r.request_id = a.request_id"
        " WHERE a.session_id = ? AND a.event_type = 'session.bound' AND a.outcome = 'ok'"
        " ORDER BY a.created_at DESC LIMIT 1)",
        (str(session_id), RequestStatus.COMPLETED.value, str(session_id)),
    ).fetchone()
    return int(row[0])


def preferences_received(conn: sqlite3.Connection, session_id: UUID, *,
                         bound_only: bool) -> frozenset[tuple[str, str]] | None:
    """memory-recall D14: the preferences (path, sha256) of the last section the session's
    remote conversation received, or None when it received none. Read from the provenance
    rows (D13), never text. Only a request the provider got or may have got counts
    (`completed`, `uncertain`), and only within the conversation in use: from the request
    that bound it onwards; with none bound, every request of the session when the provider
    keeps one conversation per session (`bound_only` False: it reports none), and none when
    it reports them (`bound_only` True: each such question opened its own)."""
    sid = str(session_id)
    rows = conn.execute(
        "WITH conversation AS (SELECT r.request_id, r.started_at FROM requests r"
        " WHERE r.session_id = ? AND r.status IN (?, ?) AND CASE"
        "  WHEN (SELECT remote_ref FROM sessions WHERE session_id = ?) IS NULL THEN NOT ?"
        "  ELSE r.started_at >= ("
        "   SELECT b.started_at FROM audit_events a JOIN requests b ON b.request_id = a.request_id"
        "   WHERE a.session_id = ? AND a.event_type = 'session.bound' AND a.outcome = 'ok'"
        "   ORDER BY a.created_at DESC LIMIT 1) END)"
        " SELECT note_path, sha256 FROM request_context WHERE part = 'preference'"
        " AND request_id = (SELECT v.request_id FROM conversation v"
        "  WHERE EXISTS (SELECT 1 FROM request_context x WHERE x.request_id = v.request_id"
        "   AND x.part = 'preference') ORDER BY v.started_at DESC LIMIT 1)",
        (sid, RequestStatus.COMPLETED.value, RequestStatus.UNCERTAIN.value, sid,
         int(bound_only), sid),
    ).fetchall()
    return frozenset((row[0], row[1]) for row in rows) if rows else None


def completed_requests(conn: sqlite3.Connection, session_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) FROM requests WHERE session_id = ? AND status = ?",
        (str(session_id), RequestStatus.COMPLETED.value),
    ).fetchone()
    return int(row[0])


def request_modes(
    conn: sqlite3.Connection, session_id: UUID
) -> dict[str, tuple[ResponseMode | None, ResponseMode | None]]:
    """(requested, confirmed) mode of every request of a session, by request id."""
    rows = conn.execute(
        "SELECT request_id, requested_mode, confirmed_mode FROM requests WHERE session_id = ?",
        (str(session_id),),
    )
    return {
        row["request_id"]: (
            ResponseMode(row["requested_mode"]) if row["requested_mode"] else None,
            ResponseMode(row["confirmed_mode"]) if row["confirmed_mode"] else None,
        )
        for row in rows
    }


def session_requests(conn: sqlite3.Connection, session_id: UUID) -> list[tuple[str, str, str]]:
    """(request id, status, started at) of every request of a session, oldest first."""
    rows = conn.execute(
        "SELECT request_id, status, started_at FROM requests WHERE session_id = ?"
        " ORDER BY started_at, request_id",
        (str(session_id),),
    )
    return [(row["request_id"], row["status"], row["started_at"]) for row in rows]
