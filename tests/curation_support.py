"""Shared helpers of the curator's tests (memory-curator, slice D2): sessions, captures made by
the capture's own flow or rendered by its own renderer and planted with their rows, and the
age of a session. Synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from harness import capture_flow
from harness.core.contracts import Session, SessionStatus
from harness.mcp.audit import args_key
from harness.memory import capture
from harness.storage import repositories as repo
from harness.storage.database import transaction

ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo"}
NOW = datetime(2026, 12, 1, 9, 5, 12, tzinfo=UTC)


def new_session(conn, project: str | None = "demo-alpha", **fields) -> Session:
    made = Session(session_id=uuid4(), name="Prueba", project_id=project, provider="mock",
                   status=SessionStatus.ACTIVE, created_at=NOW, updated_at=NOW, **fields)
    with transaction(conn):
        repo.insert_session(conn, made)
    return made


def make_capture(conn, data_dir: Path, vault: Path, held: Session, *, message="hola",
                 answer="ok", now=NOW, turn: capture.Turn | None = None) -> str:
    """A capture written by the capture's REAL flow (`capture_flow.capture_turn`)."""
    outcome = capture_flow.capture_turn(
        conn, data_dir=data_dir, session=held, environ=ENV, vault=lambda: vault.resolve(),
        turn=turn or capture.Turn(message=message, answer=answer), now=lambda: now)
    assert outcome.state == "applied", outcome
    return outcome.relative


def age(conn, held: Session | str, hours: float = 2, *, now: datetime | None = None) -> None:
    """The session's capture attempts were made `hours` before `now` (the clock of a later
    pass)."""
    sid = held if isinstance(held, str) else str(held.session_id)
    then = ((now or datetime.now(UTC)) - timedelta(hours=hours)).isoformat()
    with transaction(conn):
        conn.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                     (then, sid))


def plant_session(conn, data_dir: Path, vault: Path, *, project: str | None = "demo-alpha",
                  turns: int = 3, start: datetime = NOW, message: str = "pregunta {n}",
                  answer: str = "respuesta {n}", created: datetime | None = None) -> Session:
    """A session of `turns` captures rendered by the capture's own renderer and planted with
    the rows the capture's flow would have written (same key and domains): fast, for the
    bounds. Their rows are `created` (default: two hours ago, so the session is closed)."""
    held = new_session(conn, project)
    key = args_key(data_dir)
    folder = vault.joinpath(*capture.capture_folder(project))
    folder.mkdir(parents=True, exist_ok=True)
    when = (created or datetime.now(UTC) - timedelta(hours=2)).isoformat()
    rows = []
    for number in range(1, turns + 1):
        ident = capture.new_capture_id()
        note = capture.render_capture(
            capture.Turn(message.format(n=number), answer.format(n=number)),
            session_id=str(held.session_id), project=project, machine="equipo-demo",
            ident=ident, number=number, moment=(start + timedelta(seconds=number)).replace(
                tzinfo=None))
        (folder / note.name).write_bytes(note.data)
        rows.append((ident, str(held.session_id), number, start.strftime("%Y-%m-%d"),
                     capture_flow._hmac(key, capture_flow.PATH_DOMAIN,
                                        note.relative.encode()),
                     capture_flow._hmac(key, capture_flow.CONTENT_DOMAIN, note.data),
                     len(note.data), when))
    with transaction(conn):
        conn.executemany(
            "INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
            "path_hmac, content_hmac, note_bytes, created_at) VALUES (?, ?, ?, ?, 'applied', "
            "'ok', ?, ?, ?, ?)", rows)
    return held


def digests(vault: Path) -> list[str]:
    """The vault paths of every digest directly in a capture folder."""
    found = []
    for folder in [vault / "daily" / "harness", *(vault / "projects").glob("*/sessions/harness")]:
        if folder.is_dir():
            found += [p.relative_to(vault).as_posix() for p in sorted(folder.iterdir())
                      if capture.is_digest_name(p.name)]
    return sorted(found)
