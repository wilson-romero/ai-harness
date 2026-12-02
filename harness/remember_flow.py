"""One `/remember` (or `memory remember`): the owner's text, checked, shown whole in the box of
the work folder's writes and, only on a grant answered before the expiry, written as a new
note of the vault (memory-remember D1-D8).

`run_remember` is the whole of one attempt: check the configuration (the vault and
`HARNESS_MEMORY_MACHINE`), the arguments and the text (a known credential refuses the note,
it is never masked), render the note (`harness.memory.remember`), look at `Memoria-CC/`
through the writer's confined look (a link or a duplicate is refused before any box), show it
as a new file's diff with `write_flow.ask`, and only on `granted` write it with the vault
writer (`decisions.write_note`: exclusive temporary file, hard link, never a replacement).
Every attempt leaves one row in `memory_notes` (migration 019) with keyed hashes only; a note
being written holds its call lock, so that one cut by a dead process is marked `uncertain` by
the next attempt and never written again on its own.

It sends nothing to the provider and is a command of the person only: no tool of the MCP list
or of the work folder, no plan, reply or file can start it. Outside `harness/memory/` because
it opens the database and the box; the memory package keeps its read-only allowlist with the
writer as its one exemption.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from pathlib import Path

from harness.core.errors import (
    DataDirInsideVault,
    InvalidProject,
    MemoryNotConfigured,
    ProjectNotFound,
)
from harness.mcp.audit import call_lock, forget_lock, new_call_id
from harness.outcome import Outcome, of_status
from harness.memory import remember as notes
from harness.memory.config import CONTEXT_DEFAULT_BYTES, load_memory_settings
from harness.memory.context import NOTE_MAX_BYTES
from harness.memory.decisions import (
    DecisionRefused,
    DecisionUncertain,
    find_notes,
    inspect_note_dir,
    temp_name_for,
    write_note,
)
from harness.memory.paths import resolve_project
from harness.memory.recall import PREFERENCE_TYPES
from harness.text.credential_lines import credential_line
from harness.memory_provenance import (  # noqa: F401 - re-exported: the names tests use
    CONTENT_DOMAIN,
    ID_DOMAIN,
    PATH_DOMAIN,
    content_hmac,
    memory_hmac,
    path_hmac,
)
from harness.skills.approvals import is_invisible
from harness.storage.database import transaction, utc_now
from harness.text.redaction import secret_kinds
from harness.text.safe_text import terminal_safe
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.write import render_diff
from harness.workspace.write_flow import Asker, Notice, after_publishing, ask, details_lines

REMEMBER_BUTTON_QUESTION = ("Approve writes this one note now, exactly as shown; Reject writes "
                            "nothing.")
APPROVAL_FORMAT = "ai-harness/memory-note/1"
APPROVAL_DOMAIN = b"ai-harness/memory-note-approval/v1\n"
STATES = ("refused", "not_approved", "applying", "applied", "uncertain")
CODES = ("ok", "no_vault", "data_dir_in_vault", "machine_not_set", "machine_invalid",
         "bad_type", "bad_project", "project_not_found", "empty_text", "text_too_long",
         "invisible_in_note", "credential_in_note", "unsafe_target", "conflict",
         "duplicate_memory", "write_failed", "uncertain", "too_large_for_recall")
SURFACES = ("chat", "cli")


@dataclass(frozen=True)
class RememberRequest:
    """What the person typed, and where."""

    text: str
    kind: str = notes.DEFAULT_TYPE
    project: str | None = None  # the note's project tag; None: a global note
    session: str = ""  # the session id, or `cli:<uuid>` for the command line
    surface: str = "chat"  # chat or cli
    source: str = "/remember, typed by you"


@dataclass(frozen=True)
class RememberOutcome:
    status: str  # applied, refused, not_approved, uncertain
    code: str  # ok, a refusal's code, the decision (rejected, expired, undecided), uncertain
    detail: str
    call_id: str
    relative: str | None = None
    sha256: str | None = None
    project: str | None = None
    kind: str = notes.DEFAULT_TYPE


# -- the keyed hashes (no column holds text): `harness.memory_provenance`, which recall reads too.


# -- the rows (migration 019) --------------------------------------------------------------------


@dataclass(frozen=True)
class _Row:
    request: RememberRequest
    key: bytes
    call_id: str
    kind: str | None = None
    relative: str | None = None
    ident: str | None = None
    data: bytes | None = None


def record_note(conn: sqlite3.Connection, row: _Row, *, code: str, state: str,
                approval: str = "not_asked", means: str | None = None,
                approval_hash: str | None = None, written: bool = False) -> str:
    """Write the one row of an attempt; `applying` leaves it open for `finish_note`. The
    caller of `applying` holds the call's lock from before this call."""
    assert code in CODES and state in STATES
    assert state != "applying" or code == "uncertain"
    request, key = row.request, row.key
    now = utc_now()
    session = request.session if request.surface == "chat" and request.session else None
    with transaction(conn):
        conn.execute(
            "INSERT INTO memory_notes (call_id, session_id, surface, kind, origin, code, "
            "approval, means, approval_hash, state, path_hmac, content_hmac, memory_hmac, "
            "note_bytes, created_at, finished_at) "
            "VALUES (?, ?, ?, ?, 'owner', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row.call_id, session, request.surface, row.kind, code, approval, means,
             approval_hash, state,
             path_hmac(key, row.relative) if row.relative else None,
             content_hmac(key, row.data) if row.data is not None and written else None,
             memory_hmac(key, row.ident) if row.ident else None,
             len(row.data) if row.data is not None else None,
             now, None if state == "applying" else now))
    return row.call_id


def finish_note(conn: sqlite3.Connection, row: _Row, *, code: str, state: str) -> None:
    """Close the row `record_note(..., state="applying")` left open. `applied` keeps the
    keyed hash of the bytes written; an uncertain write keeps it too (the bytes may be there)."""
    assert state in ("applied", "refused", "uncertain") and code in CODES
    written = state != "refused" and row.data is not None
    with transaction(conn):
        conn.execute(
            "UPDATE memory_notes SET code = ?, state = ?, content_hmac = ?, finished_at = ? "
            "WHERE call_id = ? AND state = 'applying'",
            (code, state, content_hmac(row.key, row.data) if written else None, utc_now(),
             row.call_id))


def recover_notes(conn: sqlite3.Connection, data_dir: Path) -> int:
    """Every note left `applying` by a process that is gone becomes `uncertain` (SEC-07)."""
    open_rows = [r[0] for r in conn.execute(
        "SELECT call_id FROM memory_notes WHERE state = 'applying'").fetchall()]
    recovered = 0
    for call_id in open_rows:
        lock = call_lock(data_dir, call_id)
        if not lock.acquire():
            continue  # a live process is writing it
        try:
            with transaction(conn):
                cursor = conn.execute(
                    "UPDATE memory_notes SET state = 'uncertain', code = 'uncertain', "
                    "finished_at = ? WHERE call_id = ? AND state = 'applying'",
                    (utc_now(), call_id))
            recovered += cursor.rowcount
        finally:
            lock.release()
            forget_lock(data_dir, call_id)
    return recovered


# -- the checks ---------------------------------------------------------------------------------


def check_text(raw: str) -> str:
    """The owner's text as it will be written: normalised, not empty, at most 1500
    characters, no credential of a known form (refused, never masked) and nothing that the
    box would show otherwise than it is written."""
    text = notes.normalise_text(raw)
    if not text:
        raise notes.RememberRefused("empty_text", "there is no text to remember")
    if len(text) > notes.TEXT_MAX_CHARS:
        raise notes.RememberRefused(
            "text_too_long", f"the note has {len(text)} characters; the limit is "
            f"{notes.TEXT_MAX_CHARS}: shorten it (nothing is cut on its own)")
    if secret_kinds(text) or secret_kinds("".join(c for c in text if not is_invisible(c))) or \
            any(credential_line(line) for line in text.split("\n")):
        # A line `/run` would withhold from an output (`DB_PASSWORD=…`) is refused too: the
        # recall would withhold it anyway (independent review of #68, MEDIA-2).
        raise notes.RememberRefused(
            "credential_in_note", "the text holds a credential of a known form: a note never "
            "keeps one, masked or not; write it again without the secret")
    if any(is_invisible(c) for c in text) or any(
            terminal_safe(line) != line for line in text.split("\n")):
        raise notes.RememberRefused(
            "invisible_in_note", "the text has an invisible or control character (a tab, a "
            "zero-width or bidirectional mark): it could not be shown as it would be written")
    return text


def _check_project(vault: Path, project: str | None) -> str | None:
    if project is None:
        return None
    try:
        resolve_project(vault, project)
    except InvalidProject as exc:
        raise notes.RememberRefused("bad_project", str(exc)) from None
    except ProjectNotFound as exc:
        raise notes.RememberRefused("project_not_found", str(exc)) from None
    return project


def approval_hash(*, session: str, source: str, vault_hmac: str, relative: str, data: bytes,
                  shown: tuple[str, ...]) -> str:
    """What one approval binds: where (session, source, the vault's keyed hash, the path),
    the exact bytes and what the box showed."""
    payload = {
        "format": APPROVAL_FORMAT,
        "session": session,
        "source": source,
        "vault": vault_hmac,
        "path": relative,
        "new_sha256": hashlib.sha256(data).hexdigest(),
        "new_bytes": len(data),
        "shown_sha256": hashlib.sha256("\n".join(shown).encode("utf-8")).hexdigest(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(APPROVAL_DOMAIN + canonical.encode("utf-8")).hexdigest()


def recall_said(project: str | None, kind: str = notes.DEFAULT_TYPE) -> str:
    """What the conversation's recall will do with the note (memory-recall D1): a feedback or
    user note is a preference (of its project, or of every question); another type is data
    of its project's block, or of no question."""
    if kind in PREFERENCE_TYPES:
        if project:
            return (f"tagged {project}: it enters the questions of a session of project "
                    f"{project} as a preference (/recall prefs off stops it)")
        return ("a global note: it enters every question as a preference (/recall prefs off "
                "stops it)")
    if project:
        return (f"tagged {project}: today's memory sends it with the questions of a session of "
                f"project {project}, as data")
    return "a global note (no project) of this type: no question sends it"


def recall_line(project: str | None, recalled: int, budget: int,
                kind: str = notes.DEFAULT_TYPE) -> str:
    """What recall will do with the note: the bytes it takes of the project's context when
    it is data there; a preference goes in its own section."""
    if project and kind not in PREFERENCE_TYPES:
        return (f"enters the context of {project} ({recalled} of {budget} bytes): today's "
                f"memory sends it with the questions of a session of project {project}")
    return recall_said(project, kind)


SHOWN_NOTE = "the diff above is exactly what is written"


def header_lines(*, relative: str, vault: Path, vault_hmac: str, draft: notes.NoteDraft,
                 data: bytes, added: int, source: str, approval_hash_: str, expires: str,
                 recall: str | None = None) -> Notice:
    """The harness's notice, laid out as a write's (`write_flow.Notice`, loop-prompt-economy
    D5): what the note is, where it goes and whether it enters a context above the note, the
    same in every output style; the technical fields below it. Never a line of the note
    (those are the box's content rows)."""
    head = [
        "Memory note approval requested",
        f"  file:     {terminal_safe(relative)}: a new note (no file has that name; nothing "
        "is replaced)",
        f"  note:     type {draft.kind}, machine {draft.machine}, origin {draft.origin}",
        f"  recall:   {recall or recall_said(draft.project, draft.kind)}",
        f"  bytes:    0 -> {len(data)}; lines +{added} -0",
    ]
    return Notice(head, *details_lines(
        where=str(vault), folder=vault_hmac,
        format_line="UTF-8, newline LF, final newline yes, created exclusively in Memoria-CC/",
        source=f"{source}; nothing is sent to the provider", shown=SHOWN_NOTE,
        approval_hash=approval_hash_, expires=expires))


def _context_budget(environ: Mapping[str, str]) -> int:
    """The context size recall uses (`HARNESS_MEMORY_CONTEXT_MAX_BYTES`), for the box only."""
    try:
        return load_memory_settings(environ).context_max_bytes
    except MemoryNotConfigured:
        return CONTEXT_DEFAULT_BYTES


# -- one attempt ---------------------------------------------------------------------------------


def run_remember(conn: sqlite3.Connection, *, key: bytes, data_dir: Path,
                 vault: Callable[[], Path], environ: Mapping[str, str],
                 request: RememberRequest, asker: Asker,
                 today: Callable[[], date] = date.today) -> RememberOutcome:
    """One attempt, from the text to its row (see the module docstring). `vault` gives the
    resolved vault root, or raises MemoryNotConfigured or DataDirInsideVault. An error the
    harness did not foresee never ends the conversation: before the publication it is a
    `write_failed` refusal; once the publication has begun, `uncertain`."""
    call_id = new_call_id()
    try:
        return _run(conn, key=key, data_dir=data_dir, vault=vault, environ=environ,
                    request=request, asker=asker, today=today, call_id=call_id)
    except Exception as exc:  # noqa: BLE001 - recorded, never re-raised into the conversation
        detail = f"an unexpected error ({type(exc).__name__})"
        try:
            exists = conn.execute("SELECT 1 FROM memory_notes WHERE call_id = ?",
                                  (call_id,)).fetchone()
            if exists is None:
                record_note(conn, _Row(request, key, call_id), code="write_failed",
                            state="refused")
        except Exception:  # noqa: BLE001 - the database itself failed: say so, no row
            call_id = ""
        return RememberOutcome("refused", "write_failed", detail, call_id)


def _run(conn: sqlite3.Connection, *, key: bytes, data_dir: Path, vault: Callable[[], Path],
         environ: Mapping[str, str], request: RememberRequest, asker: Asker,
         today: Callable[[], date], call_id: str) -> RememberOutcome:
    recover_notes(conn, data_dir)
    row = _Row(request, key, call_id)

    def refuse(code: str, detail: str, current: _Row | None = None) -> RememberOutcome:
        current = current or row
        record_note(conn, current, code=code, state="refused")
        return RememberOutcome("refused", code, detail, call_id, current.relative,
                               project=request.project)

    try:
        root = vault()
    except MemoryNotConfigured as exc:
        return refuse("no_vault", str(exc))
    except DataDirInsideVault as exc:
        return refuse("data_dir_in_vault", str(exc))
    try:
        machine = notes.check_machine(environ.get(notes.MACHINE_ENV))
        kind = notes.check_type(request.kind)
        row = _Row(request, key, call_id, kind)
        project = _check_project(root, request.project)
        text = check_text(request.text)
    except notes.RememberRefused as refused:
        return refuse(refused.code, str(refused), row)
    draft = notes.NoteDraft(kind=kind, text=text, project=project, machine=machine)
    ident = notes.memory_id(kind, project, text)
    name = notes.note_file_name(kind, text, ident)
    relative = f"{notes.MEMORY_DIR}/{name}"
    note = notes.render_note(draft, today(), call_id)
    data = note.encode("utf-8")
    row = _Row(request, key, call_id, kind, relative, ident, data)
    body_bytes, recalled = notes.recall_size(note, relative, kind, today(), project)
    if not notes.fits_recall(body_bytes):
        return refuse("too_large_for_recall",
                      f"the note's body is {body_bytes} bytes once written (`&`, `<`, `#` and "
                      f"the like take several); recall sends at most {NOTE_MAX_BYTES} bytes "
                      "of a note: shorten it (nothing is cut on its own)", row)
    try:
        folder = inspect_note_dir(root, notes.MEMORY_DIR)
        if folder is not None:
            found = find_notes(folder, ident, "memory_id")
            if found:
                raise DecisionRefused("duplicate_memory", "the same note is already in "
                                      f"{notes.MEMORY_DIR}/{found[0][0]}")
            if (folder / name).exists() or (folder / name).is_symlink():
                raise DecisionRefused("conflict", f"{relative} already exists; nothing is "
                                      "replaced")
        shown = render_diff(relative, None, note)
    except DecisionRefused as refused:
        return refuse(refused.code, str(refused), row)
    except WorkspaceRefused:
        return refuse("invisible_in_note", "a line of the note cannot be shown as it is", row)
    vault_hmac = path_hmac(key, str(root))
    approval = approval_hash(session=request.session, source=request.source,
                             vault_hmac=vault_hmac, relative=relative,
                             data=data, shown=shown)
    asked = asker.clock()
    expires = (asked + timedelta(seconds=asker.ttl_s)).astimezone(UTC).isoformat()
    added = sum(1 for line in shown[2:] if line.startswith("+"))
    header = header_lines(relative=relative, vault=root, vault_hmac=vault_hmac, draft=draft,
                          data=data, added=added,
                          source=request.source, approval_hash_=approval, expires=expires,
                          recall=recall_line(project, recalled, _context_budget(environ),
                                             kind))
    state, means = ask(asker, header, list(shown), approval, asked,
                       button_question=REMEMBER_BUTTON_QUESTION)
    if state != "granted":
        record_note(conn, row, code="ok", state="not_approved", approval=state, means=means,
                    approval_hash=approval)
        return RememberOutcome("not_approved", state, "nothing was written", call_id,
                               relative, project=project)
    lock = call_lock(data_dir, call_id)
    lock.acquire()
    try:
        record_note(conn, row, code="uncertain", state="applying", approval="granted",
                    means=means, approval_hash=approval)
        try:
            return _apply(conn, row, root, name, project)
        except Exception as exc:  # noqa: BLE001 - the note may already be written
            return RememberOutcome("uncertain", "uncertain", after_publishing(exc), call_id,
                                   relative, project=project)
    finally:
        lock.release()
        forget_lock(data_dir, call_id)


def _apply(conn: sqlite3.Connection, row: _Row, root: Path, name: str,
           project: str | None) -> RememberOutcome:
    """Publish an approved note and close its row; whatever leaves here is `uncertain`."""
    assert row.data is not None and row.ident is not None
    try:
        relative = write_note(root, notes.MEMORY_DIR, name, row.data,
                              temp_name_for(row.call_id, "remember"), row.ident)
    except DecisionRefused as refused:
        code = refused.code if refused.code in CODES else "write_failed"
        finish_note(conn, row, code=code, state="refused")
        return RememberOutcome("refused", code, str(refused), row.call_id, row.relative,
                               project=project)
    except DecisionUncertain as uncertain:
        finish_note(conn, row, code="uncertain", state="uncertain")
        return RememberOutcome("uncertain", "uncertain", str(uncertain), row.call_id,
                               row.relative, project=project)
    except Exception as exc:  # noqa: BLE001 - mid-write: the note may or may not be there
        finish_note(conn, row, code="uncertain", state="uncertain")
        return RememberOutcome("uncertain", "uncertain",
                               f"an unexpected error ({type(exc).__name__})", row.call_id,
                               row.relative, project=project)
    finish_note(conn, row, code="ok", state="applied")
    return RememberOutcome("applied", "ok", f"{len(row.data)} bytes", row.call_id, relative,
                           hashlib.sha256(row.data).hexdigest(), project,
                           row.kind or notes.DEFAULT_TYPE)


def outcome_line(outcome: RememberOutcome) -> Outcome:
    """What the harness says of one attempt, in one short line: never the note's text."""
    where = terminal_safe(outcome.relative) if outcome.relative else "note"
    state = of_status(outcome.status)
    if outcome.status == "applied":
        return Outcome(f"remembered: {where}, sha256 {outcome.sha256[:12]}, {outcome.detail}; "
                       f"{recall_said(outcome.project, outcome.kind)}", state)
    if outcome.status == "not_approved":
        return Outcome(f"not remembered: {where}: {outcome.code}; nothing was written", state)
    if outcome.status == "uncertain":
        return Outcome(f"uncertain: {where}: {outcome.detail}; it is never written again on its "
                       "own; check the vault", state)
    return Outcome(f"refused: remember: {outcome.code}: {terminal_safe(outcome.detail)}; "
                   "nothing was written", state)

