"""One attempt to capture a completed turn into the vault, without asking (memory-capture D4,
D5, D10-D12).

This is the one write of the harness in the vault that no box precedes (owner decision 1 of
memory-capture, named in SECURITY.md like the `/copy` exception): a NEW note, in
`projects/<project>/sessions/` (the session's project) or `daily/`, under a name the harness
chooses, written by the vault writer (`decisions.write_capture`: exclusive temporary file,
hard link, never a replacement, no link followed). What it holds is `memory.capture`'s:
the person's message, the answer and a short trace, cleaned, with credential lines withheld,
inert for Obsidian and bounded.

Nothing is written, and nothing is recorded, when there is no vault, when the data folder is
inside it, when `HARNESS_MEMORY_CAPTURE` is not `on` (unset is on), when
`HARNESS_MEMORY_MACHINE` is missing or invalid, when the session said `/capture off`, or when
the session's project has no folder in the vault. Otherwise each attempt leaves one row of
`memory_captures` (migration 023) with keyed hashes only, and the bounds per session and per
day count those rows.

`capture_turn` never raises: whatever happens, the turn the person saw is complete, and the
conversation says what happened at most once per code (D11). Outside `harness/memory/`
because it opens the database; the memory package keeps its read-only allowlist with the
writer as its one exemption.
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from harness.core.contracts import Session
from harness.core.errors import (
    DataDirInsideVault,
    HarnessError,
    MemoryNotConfigured,
)
from harness.mcp.audit import args_key
from harness.memory import capture
from harness.memory.decisions import (
    DecisionRefused,
    DecisionUncertain,
    temp_name_for,
    write_capture,
)
from harness.memory.paths import resolve_project
from harness.memory.remember import MACHINE_ENV, RememberRefused, check_machine
from harness.memory.tools import denied_name
from harness.storage.database import transaction, utc_now

PATH_DOMAIN = b"ai-harness/capture-path/v1\n"
CONTENT_DOMAIN = b"ai-harness/capture-content/v1\n"
STATES = ("applied", "refused", "uncertain")
# Codes stored in `memory_captures` (migration 023's closed list).
CODES = ("ok", "cap_session", "cap_day", "too_large", "unsafe_target", "conflict",
         "write_failed", "uncertain")
# Codes of an attempt that wrote nothing and left no row.
SKIPS = ("no_vault", "data_dir_in_vault", "capture_off_env", "machine_not_set",
         "machine_invalid", "capture_off_session", "project_not_found")
SESSION_OFF = "/capture off in this session"


@dataclass(frozen=True)
class CaptureOutcome:
    state: str  # applied, refused, uncertain, or skipped (no row)
    code: str
    detail: str
    relative: str | None = None  # the vault path written (applied only)
    capture_id: str | None = None

    @property
    def written(self) -> bool:
        return self.state == "applied"


def _hmac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def capture_state(session: Session, environ: Mapping[str, str]) -> tuple[bool, str | None]:
    """Whether a completed turn of this session is written to the vault (when it has one),
    and why not: the environment first, then the machine, then the session's switch."""
    on, why = capture.capture_setting(environ)
    if not on:
        return False, why
    try:
        check_machine(environ.get(MACHINE_ENV))
    except RememberRefused as refused:
        return False, f"{MACHINE_ENV} is {'not set' if refused.code == 'machine_not_set' else 'not valid'}"
    if session.capture != "on":
        return False, SESSION_OFF
    return True, None


def turn_of_loop(message: str, answer: str, steps: Iterable, reason: str, *,
                 exit_code: Callable[[str], int | None]) -> capture.Turn:
    """The capture's view of a completed loop: every tool that ran (once per step), the
    files a completed write or edit of the work folder wrote, and the PROGRAM of each command
    a completed run ran (no argument) with its exit code. A path or a word that names what is never sent (a `.env`,
    a key file) is left out whole."""
    tools: list[str] = []
    files: list[str] = []
    commands: list[capture.Command] = []
    for step in steps:
        tools.append(f"{step.server}.{step.tool}")
        if step.status != "completed" or step.server != "workspace":
            continue
        if step.tool in ("write", "edit") and step.path:
            if not denied_name(tuple(step.path.split("/"))) and step.path not in files:
                files.append(step.path)
        elif step.tool == "run" and step.argv:
            if denied_name(tuple(step.argv)):
                continue
            code = exit_code(step.call_id) if step.call_id else None
            # Review of #75, M1: the program's name only; an argument may be a password.
            commands.append(capture.Command(capture.program_name(step.argv[0]), code))
    return capture.Turn(message=message, answer=answer, tools=tuple(tools),
                        files=tuple(files), commands=tuple(commands), kind="agent",
                        outcome=reason)


def project_missing(root: Path, project: str) -> str | None:
    """Why the session's project cannot hold a capture (no folder `projects/<project>/` in
    the vault), or None; the same words for the opening line and the skipped capture."""
    try:
        resolve_project(root, project)
    except HarnessError:
        return f"the session's project has no folder projects/{project}/ in the vault"
    return None


def run_exit_code(conn: sqlite3.Connection) -> Callable[[str], int | None]:
    def read(call_id: str) -> int | None:
        row = conn.execute("SELECT exit_code FROM workspace_runs WHERE call_id = ?",
                           (call_id,)).fetchone()
        return None if row is None or row[0] is None else int(row[0])

    return read


def capture_turn(conn: sqlite3.Connection, *, data_dir: Path, session: Session,
                 environ: Mapping[str, str], vault: Callable[[], Path], turn: capture.Turn,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> CaptureOutcome:
    """One attempt (see the module docstring). `vault` gives the resolved root, or raises
    MemoryNotConfigured or DataDirInsideVault. Never raises."""
    try:
        return _capture(conn, data_dir=data_dir, session=session, environ=environ,
                        vault=vault, turn=turn, now=now)
    except Exception as exc:  # noqa: BLE001 - the turn is complete; this never ends it
        return CaptureOutcome("uncertain", "uncertain",
                              f"an unexpected error ({type(exc).__name__}); the capture may "
                              "or may not be in the vault")


def _capture(conn: sqlite3.Connection, *, data_dir: Path, session: Session,
             environ: Mapping[str, str], vault: Callable[[], Path], turn: capture.Turn,
             now: Callable[[], datetime]) -> CaptureOutcome:
    try:
        root = vault()
    except MemoryNotConfigured:
        return CaptureOutcome("skipped", "no_vault", "no vault is configured")
    except DataDirInsideVault as exc:
        return CaptureOutcome("skipped", "data_dir_in_vault", str(exc))
    on, why = capture.capture_setting(environ)
    if not on:
        return CaptureOutcome("skipped", "capture_off_env", why or "")
    try:
        machine = check_machine(environ.get(MACHINE_ENV))
    except RememberRefused as refused:
        return CaptureOutcome("skipped", refused.code, str(refused))
    if session.capture != "on":
        return CaptureOutcome("skipped", "capture_off_session", SESSION_OFF)
    project = session.project_id
    if project is not None:
        missing = project_missing(root, project)
        if missing:
            return CaptureOutcome("skipped", "project_not_found", missing)
    key = args_key(data_dir)
    moment = now().astimezone()  # local: the name, the heading and the day bound
    day = moment.strftime("%Y-%m-%d")
    ident = capture.new_capture_id()
    sid = str(session.session_id)

    def finish(state: str, code: str, relative: str | None = None,
               data: bytes | None = None) -> None:
        with transaction(conn):
            conn.execute(
                "UPDATE memory_captures SET state = ?, code = ?, path_hmac = ?, "
                "content_hmac = ?, note_bytes = ? WHERE capture_id = ? AND state = 'pending'",
                (state, code,
                 _hmac(key, PATH_DOMAIN, relative.encode("utf-8")) if relative else None,
                 _hmac(key, CONTENT_DOMAIN, data) if data is not None else None,
                 len(data) if data is not None else None, ident))

    def refuse(code: str, detail: str, relative: str | None = None) -> CaptureOutcome:
        finish("refused", code, relative)
        return CaptureOutcome("refused", code, detail, relative, ident)

    # Review of #75, B4: the turn's number, the count of both bounds and the row that holds
    # the place are one BEGIN IMMEDIATE transaction; the row is `pending` until the outcome.
    # Pending and applied rows count, so processes at once never write past a bound.
    with transaction(conn):
        (taken,) = conn.execute(
            "SELECT COUNT(*) FROM memory_captures WHERE session_id = ?", (sid,)).fetchone()
        number = int(taken) + 1
        (in_session,) = conn.execute(
            "SELECT COUNT(*) FROM memory_captures WHERE session_id = ? "
            "AND state IN ('applied', 'pending')", (sid,)).fetchone()
        (in_day,) = conn.execute(
            "SELECT COUNT(*) FROM memory_captures WHERE day = ? "
            "AND state IN ('applied', 'pending')", (day,)).fetchone()
        conn.execute(
            "INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
            "created_at) VALUES (?, ?, ?, ?, 'pending', 'pending', ?)",
            (ident, sid, number, day, utc_now()))
    if in_session >= capture.SESSION_MAX:
        return refuse("cap_session", f"this session already wrote {capture.SESSION_MAX} "
                      "captures, the most one session writes")
    if in_day >= capture.DAY_MAX:
        return refuse("cap_day", f"{capture.DAY_MAX} captures were already written today, the "
                      "most one day writes")
    try:
        note = capture.render_capture(turn, session_id=sid, project=project, machine=machine,
                                      ident=ident, number=number, moment=moment)
    except ValueError as exc:
        return refuse("too_large", str(exc))
    temp = temp_name_for(ident, "capture")
    try:
        relative = write_capture(root, project, note.name, note.data, temp)
    except DecisionRefused as refused:
        code = refused.code if refused.code in CODES else "write_failed"
        return refuse(code, str(refused), note.relative)
    except DecisionUncertain as exc:
        finish("uncertain", "uncertain", note.relative, note.data)
        return CaptureOutcome("uncertain", "uncertain", str(exc), note.relative, ident)
    finish("applied", "ok", relative, note.data)
    return CaptureOutcome("applied", "ok", f"{relative} ({len(note.data)} bytes)", relative,
                          ident)


def outcome_line(outcome: CaptureOutcome) -> str:
    """What the conversation says of an attempt that did not write (once per code)."""
    return f"memory: this turn was not captured ({outcome.code}): {outcome.detail}"
