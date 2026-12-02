"""`/undo`: the last write the agent applied in this session, back to its pre-image, one level
(workspace-undo D1-D8). Since agent-by-default the writes come from the agent (a plain message
or `/agent`), not from `/plan`; a write of any plan of the session counts (D6 there).

`run_undo` is the whole of one `/undo`: pick the write (`pick`: the newest that is not a creation), refuse what cannot be
undone, load and check its pre-image (`undo.load`), check the folder again, build the change
back (`undo.prepare_undo`), show its exact diff in the box of the writes
(`write_flow.ask`), and only on a grant answered before the expiry apply it through the
writes' own path (`write.apply_change`, with no pre-image of its own: there is no redo).
Every outcome leaves its rows (`record_undo`); an undo being applied holds its call lock, so
that one cut by a dead process is marked `uncertain` by the next `/undo` and never applied
again. It is a command of the person only: `undo` is no tool of the work folder's table.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from pathlib import Path

from harness.mcp.audit import call_lock, forget_lock, new_call_id
from harness.outcome import Outcome, of_status
from harness.storage.database import transaction, utc_now
from harness.text.safe_text import terminal_safe
from harness.workspace import undo
from harness.workspace.audit import SERVER, _hmac, _tool_row, path_hmac, recover_writes
from harness.workspace.codes import OK, UNDO_RESULT_CODES, WorkspaceRefused
from harness.workspace.paths import Root, check_root_unchanged
from harness.workspace.server import Folder, folder_hmac
from harness.workspace.write import Change, WriteUncertain, apply_change
from harness.workspace.write_flow import (
    WARNING,
    Asker,
    Notice,
    after_publishing,
    ask,
    details_lines,
)

UNDO_BUTTON_QUESTION = ("Approve puts this one file back now, exactly as the diff shows; Reject "
                        "writes nothing.")
UNDO_STATES = ("refused", "not_approved", "applying", "applied", "uncertain")
# The undo rows that keep a write from being undone again (D4); the unique index of 015 lists
# the same three.
HOLDING = ("applying", "applied", "uncertain")


@dataclass(frozen=True)
class Target:
    """The last write of the session that may have changed a file (D1)."""

    call_id: str
    kind: str
    state: str
    path_hmac: str | None
    old_bytes: int | None = None
    new_bytes: int | None = None


@dataclass(frozen=True)
class UndoOutcome:
    status: str  # applied, refused, not_approved, uncertain
    code: str
    detail: str
    call_id: str
    path: str | None = None
    sha256: str | None = None


# -- the rows (migration 015) --------------------------------------------------------------------


def record_undo(conn: sqlite3.Connection, key: bytes, *, session_id: str, target: str | None,
                code: str, state: str, approval: str = "not_asked", means: str | None = None,
                approval_hash: str | None = None, relative: str | None = None,
                old_bytes: int | None = None, new_bytes: int | None = None,
                diff_bytes: int | None = None, duration_ms: int = 0,
                call_id: str | None = None, hashed_path: str | None = None) -> str:
    """Write the two rows of one `/undo` and return its id. The path is kept as its keyed
    hash only: of `relative`, or `hashed_path` (the write's row) before the path is known.
    `applying` leaves the rows open for `finish_undo`; its caller holds the call's lock from
    before this call."""
    assert code in UNDO_RESULT_CODES and state in UNDO_STATES
    assert state != "applying" or code == "uncertain"
    call_id = call_id or new_call_id()
    now = utc_now()
    decision, reason, status, error = _tool_row(code, state)
    finished = None if state == "applying" else now
    arguments = json.dumps({"undoes": target} if target else {}, sort_keys=True,
                           separators=(",", ":")).encode("ascii")
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, 'undo', 'write', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL, NULL)",
            (call_id, SERVER, decision, reason, _hmac(key, arguments), len(arguments), status,
             error, duration_ms, now, finished))
        conn.execute(
            "INSERT INTO workspace_undos (call_id, session_id, target_call_id, code, approval, "
            "means, approval_hash, state, path_hmac, old_bytes, new_bytes, diff_bytes, "
            "created_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, str(session_id), target, code, approval, means, approval_hash, state,
             path_hmac(key, relative) if relative else hashed_path, old_bytes, new_bytes,
             diff_bytes,
             now, finished))
    return call_id


def finish_undo(conn: sqlite3.Connection, call_id: str, *, code: str, state: str,
                duration_ms: int) -> None:
    """Close the rows `record_undo(..., state="applying")` left open."""
    assert state in ("applied", "refused", "uncertain") and code in UNDO_RESULT_CODES
    decision, reason, status, error = _tool_row(code, state)
    now = utc_now()
    with transaction(conn):
        conn.execute("UPDATE tool_calls SET status = ?, error_code = ?, duration_ms = ?, "
                     "finished_at = ? WHERE call_id = ? AND status = 'running'",
                     (status, error, duration_ms, now, call_id))
        conn.execute("UPDATE workspace_undos SET code = ?, state = ?, finished_at = ? "
                     "WHERE call_id = ? AND state = 'applying'", (code, state, now, call_id))


def recover_undos(conn: sqlite3.Connection, data_dir: Path) -> int:
    """Every undo left `applying` by a process that is gone becomes `uncertain` (SEC-07)."""
    open_rows = [row[0] for row in conn.execute(
        "SELECT call_id FROM workspace_undos WHERE state = 'applying'").fetchall()]
    recovered = 0
    for call_id in open_rows:
        lock = call_lock(data_dir, call_id)
        if not lock.acquire():
            continue  # a live process is applying it
        try:
            now = utc_now()
            with transaction(conn):
                conn.execute("UPDATE tool_calls SET status = 'failed', error_code = "
                             "'interrupted', finished_at = ? WHERE call_id = ? AND status = "
                             "'running'", (now, call_id))
                cursor = conn.execute(
                    "UPDATE workspace_undos SET state = 'uncertain', code = 'uncertain', "
                    "finished_at = ? WHERE call_id = ? AND state = 'applying'", (now, call_id))
            recovered += cursor.rowcount
        finally:
            lock.release()
            forget_lock(data_dir, call_id)
    return recovered


# -- what is undone (D1, D4) ---------------------------------------------------------------------


def writes(conn: sqlite3.Connection, session_id: str) -> list[Target]:
    """The writes of the plans of this session that may have changed a file, newest first: a
    plan of the agent's loop is a plan of the session like any other (agent-by-default D6)."""
    rows = conn.execute(
        "SELECT w.call_id, w.kind, w.state, w.path_hmac, w.old_bytes, w.new_bytes "
        "FROM workspace_writes w "
        "JOIN tool_calls c ON c.call_id = w.call_id "
        "JOIN plan_runs p ON p.plan_id = c.plan_id "
        "WHERE p.session_id = ? AND w.state IN ('applied', 'uncertain', 'applying') "
        "ORDER BY w.rowid DESC", (str(session_id),)).fetchall()
    return [Target(*row) for row in rows]


def last_write(conn: sqlite3.Connection, session_id: str) -> Target | None:
    """The newest write of this session that may have changed a file."""
    found = writes(conn, session_id)
    return found[0] if found else None


def pick(conn: sqlite3.Connection, session_id: str) -> tuple[Target | None, list[Target]]:
    """agent-by-default D6 (independent review of #60, MEDIA-2; owner decision taken by
    default, 2026-11-29): what `/undo` undoes. A creation is never undone (the owner's rule:
    /undo never deletes), so it is passed over and named: the target is the newest write that
    is not an applied creation. An uncertain write is never passed over: it is the target, and
    it is refused. Returns (the target or None, the creations passed over, newest first)."""
    skipped: list[Target] = []
    for target in writes(conn, session_id):
        if target.kind == "create" and target.state == "applied":
            skipped.append(target)
            continue
        return target, skipped
    return None, skipped


def undo_state(conn: sqlite3.Connection, call_id: str) -> str | None:
    """The state of the undo that holds this write (applying, applied, uncertain), if any."""
    row = conn.execute(
        "SELECT state FROM workspace_undos WHERE target_call_id = ? AND state IN "
        "(?, ?, ?) ORDER BY rowid DESC LIMIT 1", (call_id, *HOLDING)).fetchone()
    return row[0] if row is not None else None


# -- the box -------------------------------------------------------------------------------------


UNDO_SHOWN_NOTE = ("the diff above is exactly what is written; the + lines are the file's own "
                   "earlier text, written back byte for byte: their invisible characters (a "
                   "tab, a bidirectional mark) show as <U+XXXX>")


def header_lines(change: Change, *, where: str, folder: str, target: str, approval_hash: str,
                 expires: str) -> Notice:
    """The harness's notice of an undo, laid out as a write's (`write_flow.Notice`): never a
    line of the file."""
    old = change.old_raw or b""
    before = old == b"" or old.endswith(b"\n")
    after = "yes" if change.final_newline else "no"
    head = [
        "Undo approval requested",
        f"  file:     {terminal_safe(change.relative)}: back to what it was before the write "
        f"{target[:8]}",
        f"  warning:  {WARNING}",
        f"  bytes:    {len(old)} -> {len(change.new_raw)}; lines +{change.added} "
        f"-{change.removed}",
    ]
    format_line = (f"newline {change.newline}, bom {'yes' if change.bom else 'no'}, final "
                   f"newline {'yes' if before else 'no'} -> {after}, mode {change.mode:o} kept")
    return Notice(head, *details_lines(
        where=where, folder=folder, format_line=format_line,
        source="/undo, typed by you; one level: this undo cannot be undone",
        shown=UNDO_SHOWN_NOTE, approval_hash=approval_hash, expires=expires))


# -- one /undo -----------------------------------------------------------------------------------


def run_undo(conn: sqlite3.Connection, *, key: bytes, data_dir: Path, session_id,
             folder: Folder | None, recheck: Callable[[Root], Root],
             asker: Asker, busy: bool = False) -> UndoOutcome:
    """One `/undo`, from the pick to its rows. `recheck` runs `check_root` on the folder's
    path again (the conversation's own, with its vault); `busy`, a plan or a loop is in course
    (`workspace_busy`). An error the harness did not foresee never ends the conversation:
    before the publication it is a `write_failed` refusal; once the publication has begun,
    `uncertain` (review of #56, finding 1)."""
    try:
        return _run_undo(conn, key=key, data_dir=data_dir, session_id=str(session_id),
                         folder=folder, recheck=recheck, asker=asker, busy=busy)
    except Exception as exc:  # noqa: BLE001 - recorded, never re-raised into the conversation
        detail = f"an unexpected error ({type(exc).__name__})"  # the line adds the rest
        try:
            call_id = record_undo(conn, key, session_id=str(session_id), target=None,
                                  code="write_failed", state="refused")
        except Exception:  # noqa: BLE001 - the database itself failed: say so, no row
            call_id = ""
        return UndoOutcome("refused", "write_failed", detail, call_id)


def _checked_folder(folder: Folder, recheck: Callable[[Root], Root], key: bytes,
                    pre: undo.PreImage) -> str:
    """D5 step 4: the folder is still the one chosen, `check_root` still accepts it, and it is
    the folder of the write. Returns its keyed hash."""
    root = folder.root
    if folder.suspended:
        raise WorkspaceRefused("workspace_changed", "the work folder was replaced since it "
                               "was chosen; choose it again with /workspace PATH")
    try:
        check_root_unchanged(root)
    except WorkspaceRefused:
        folder.suspended = True
        raise
    again = recheck(root)
    if (again.path, again.device, again.inode) != (root.path, root.device, root.inode):
        folder.suspended = True
        raise WorkspaceRefused("workspace_changed", "the work folder is not the one chosen")
    hashed = folder_hmac(key, root)
    if pre.folder != hashed:
        raise WorkspaceRefused("other_folder", "the last write of this session was in another "
                               "work folder; /undo only writes in the current one")
    return hashed


def _run_undo(conn: sqlite3.Connection, *, key: bytes, data_dir: Path, session_id: str,
              folder: Folder | None, recheck: Callable[[Root], Root],
              asker: Asker, busy: bool) -> UndoOutcome:
    recover_writes(conn, data_dir)
    recover_undos(conn, data_dir)
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    def refuse(code: str, detail: str, target: Target | None = None,
               path: str | None = None, **row) -> UndoOutcome:
        call_id = record_undo(conn, key, session_id=session_id,
                              target=target.call_id if target else None, code=code,
                              state="refused", relative=path, duration_ms=took(),
                              hashed_path=target.path_hmac if target else None, **row)
        return UndoOutcome("refused", code, detail, call_id, path)

    if busy:
        return refuse("workspace_busy", "/undo cannot run while a plan or a loop is in course")
    if folder is None:
        return refuse("no_workspace", "no work folder is set; /workspace PATH sets one")
    target, skipped = pick(conn, session_id)
    for created in skipped:
        where = undo.created_path(data_dir, created.call_id, key=key,
                                  row_path_hmac=created.path_hmac)
        asker.say(f"created by the agent, not removed: "
                  f"{terminal_safe(where) if where else f'(write {created.call_id[:8]})'}; "
                  "delete it by hand if unwanted")
    if target is None and skipped:
        return refuse("created_file", "the writes of this session only created files; /undo "
                      "never deletes files: delete them yourself if you do not want them",
                      skipped[0])
    if target is None:
        return refuse("nothing_to_undo", "no write of the agent was applied in this session")
    if target.state != "applied":
        return refuse("last_write_uncertain", "the last write of this session is uncertain: "
                      "its file may or may not have changed; check it by hand", target)
    holding = undo_state(conn, target.call_id)
    if holding == "applied":
        return refuse("nothing_to_undo", "the last write of this session was already undone; "
                      "there is one level and no redo", target)
    if holding is not None:
        return refuse("nothing_to_undo", "the undo of the last write of this session is "
                      "uncertain; check the file", target)
    pre: undo.PreImage | None = None
    try:
        pre = undo.load(data_dir, target.call_id, key=key, row_path_hmac=target.path_hmac,
                        row_old_bytes=target.old_bytes)
        hashed = _checked_folder(folder, recheck, key, pre)
        change = undo.prepare_undo(folder.root, pre)
        if len(change.old_raw or b"") != target.new_bytes:  # finding 7: sha checked already
            raise WorkspaceRefused("pre_image_invalid", "the write recorded another size than "
                                   "the file has; nothing is written")
    except WorkspaceRefused as refused:
        return refuse(refused.code, refused.detail, target, pre.path if pre else None)
    root = folder.root
    asker.say(f"undo: the last write of this session: {terminal_safe(change.relative)} (edit, "
              f"call {target.call_id[:8]})")
    approval_hash = undo.undo_hash(change, session=session_id, target=target.call_id,
                                   folder=hashed)
    asked = asker.clock()
    expires = (asked + timedelta(seconds=asker.ttl_s)).astimezone(UTC).isoformat()
    sizes = {"old_bytes": len(change.old_raw or b""), "new_bytes": len(change.new_raw),
             "diff_bytes": change.diff_bytes}
    header = header_lines(change, where=str(root.path), folder=hashed, target=target.call_id,
                          approval_hash=approval_hash, expires=expires)
    state, means = ask(asker, header, list(change.diff), approval_hash, asked,
                       button_question=UNDO_BUTTON_QUESTION)
    if state != "granted":
        call_id = record_undo(conn, key, session_id=session_id, target=target.call_id,
                              code=OK, state="not_approved", approval=state, means=means,
                              approval_hash=approval_hash, relative=change.relative,
                              duration_ms=took(), **sizes)
        return UndoOutcome("not_approved", state, "nothing was written", call_id,
                           change.relative)
    call_id = new_call_id()
    lock = call_lock(data_dir, call_id)
    lock.acquire()
    granted = {"approval": "granted", "means": means, "approval_hash": approval_hash,
               "relative": change.relative, **sizes}
    try:
        try:
            record_undo(conn, key, session_id=session_id, target=target.call_id,
                        code="uncertain", state="applying", duration_ms=took(),
                        call_id=call_id, **granted)
        except sqlite3.IntegrityError:
            if undo_state(conn, target.call_id) is None:
                raise
            # Finding 3: another /undo of this write won while this box was open; the unique
            # index of 015 refused this one. Recorded as what it was: approved, not applied.
            record_undo(conn, key, session_id=session_id, target=target.call_id,
                        code="already_undone", state="refused", duration_ms=took(),
                        call_id=call_id, **granted)
            return UndoOutcome("refused", "already_undone", "another /undo of this write was "
                               "applied while this box was open", call_id, change.relative)
        try:
            return _apply(conn, call_id, root, change, folder, took)
        except Exception as exc:  # noqa: BLE001 - finding 1: the file may already be written
            return UndoOutcome("uncertain", "uncertain", after_publishing(exc), call_id,
                               change.relative)
    finally:
        lock.release()
        forget_lock(data_dir, call_id)


def _apply(conn: sqlite3.Connection, call_id: str, root: Root, change: Change, folder: Folder,
           took: Callable[[], int]) -> UndoOutcome:
    """Publish an approved undo and close its rows; whatever leaves here is `uncertain`."""
    try:
        applied = apply_change(root, change)  # no pre-image of an undo: no redo (D4)
    except WorkspaceRefused as refused:
        finish_undo(conn, call_id, code=refused.code, state="refused", duration_ms=took())
        return UndoOutcome("refused", refused.code, refused.detail, call_id,
                           change.relative)
    except WriteUncertain as uncertain:
        finish_undo(conn, call_id, code="uncertain", state="uncertain", duration_ms=took())
        return UndoOutcome("uncertain", "uncertain", uncertain.detail, call_id,
                           change.relative)
    except Exception as exc:  # noqa: BLE001 - mid-write: the file may or may not have changed
        finish_undo(conn, call_id, code="uncertain", state="uncertain", duration_ms=took())
        return UndoOutcome("uncertain", "uncertain",
                           f"an unexpected error ({type(exc).__name__})", call_id,
                           change.relative)
    finish_undo(conn, call_id, code=OK, state="applied", duration_ms=took())
    folder.reads.record(change.relative, applied.sha256, applied.device, applied.inode)
    return UndoOutcome("applied", OK, f"{applied.size} bytes", call_id, change.relative,
                       applied.sha256)


def outcome_line(outcome: UndoOutcome) -> Outcome:
    """What the harness says of one `/undo`, in one short line: never file text."""
    where = terminal_safe(outcome.path) if outcome.path else "undo"
    state = of_status(outcome.status)
    if outcome.status == "applied":
        return Outcome(f"undone: {where}, back to sha256 {outcome.sha256[:12]}, "
                       f"{outcome.detail}", state)
    if outcome.status == "not_approved":
        return Outcome(f"not undone: {where}: {outcome.code}; nothing was written", state)
    if outcome.status == "uncertain":
        return Outcome(f"uncertain: undo of {where}: {outcome.detail}; it is never written "
                       "again on its own; check the file", state)
    return Outcome(f"refused: undo: {outcome.code}: {outcome.detail}; nothing was written",
                   state)
