"""The audit of a work-folder call: one `tool_calls` row and one `workspace_events` row.

Design B1-5. No column holds a path, a name or any text of a file: the arguments are kept as
the HMAC of their canonical JSON (the same key and function as `mcp call`), the relative path
as an HMAC under its own domain. Reads have no effect to reconcile, so the rows are written
once, finished, in one transaction (no `running` state).
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from harness.mcp.audit import PlanLink, new_call_id
from harness.storage.database import transaction, utc_now
from harness.workspace.codes import CALL_CODES, EVENT_CODES, OK, STRING_CODES, WRITE_RESULT_CODES

SERVER = "workspace"
WRITE_STATES = ("refused", "not_approved", "applying", "applied", "uncertain")
PATH_DOMAIN = b"ai-harness/workspace-path/v1\n"


def _hmac(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def path_hmac(key: bytes, relative: str) -> str:
    return _hmac(key, PATH_DOMAIN + relative.encode("utf-8", errors="surrogatepass"))


def record_call(
    conn: sqlite3.Connection,
    key: bytes,
    *,
    tool: str,
    canonical_args: bytes,
    code: str,
    relative: str | None,
    result_bytes: int | None,
    duration_ms: int,
    root_refused: bool = False,
    plan: PlanLink | None = None,
) -> str:
    """Write the two rows of one call and return its id. `plan` is the plan the call is a
    step of (B2: `/plan` and `/agent`), None for the CLI."""
    assert code in EVENT_CODES
    call_id = new_call_id()
    now = utc_now()
    args_hmac = _hmac(key, canonical_args) if canonical_args else None
    if code == OK:
        decision, reason, status, error = "allowed", "allowed", "completed", None
    elif root_refused:  # the CLI's `--root` refused before any call (B1-5)
        decision, reason, status, error = "denied", "server_not_allowed", "denied", None
    elif code in CALL_CODES:  # cut by its timeout or by the stop (B2-9)
        decision, reason = "allowed", "allowed"
        status, error = ("timeout", "timeout") if code == "timeout" else ("failed", "interrupted")
    elif code in STRING_CODES:
        decision, reason, status, error = "denied", "argument_invalid", "denied", None
    else:
        decision, reason, status, error = "allowed", "allowed", "failed", "tool_error"
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, ?, 'read', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, SERVER, tool, decision, reason, args_hmac, len(canonical_args), status,
             error, result_bytes, duration_ms, now, now,
             plan.plan_id if plan is not None else None,
             plan.position if plan is not None else None),
        )
        conn.execute(
            "INSERT INTO workspace_events (call_id, code, path_hmac, created_at) "
            "VALUES (?, ?, ?, ?)",
            (call_id, code, path_hmac(key, relative) if relative else None, now),
        )
    return call_id


# -- writes and edits (workspace-write D8, migration 012) --------------------------------------


@dataclass(frozen=True)
class WriteCall:
    """What the two rows of one `write` or `edit` say besides its outcome."""

    tool: str  # write or edit
    canonical_args: bytes
    relative: str | None
    plan: PlanLink | None = None


def _tool_row(code: str, state: str) -> tuple[str, str, str, str | None]:
    """(decision, reason, status, error_code) of the `tool_calls` row of a write."""
    if state == "applying":
        return "allowed", "allowed", "running", None
    if state == "applied":
        return "allowed", "allowed", "completed", None
    if state == "not_approved":
        return "denied", "write_requires_approval", "denied", None
    if state == "refused" and code in STRING_CODES:
        return "denied", "argument_invalid", "denied", None
    return "allowed", "allowed", "failed", "tool_error"  # refused on the disk, or uncertain


def record_write(conn: sqlite3.Connection, key: bytes, call: WriteCall, *, kind: str, code: str,
                 state: str, approval: str = "not_asked", means: str | None = None,
                 approval_hash: str | None = None, old_bytes: int | None = None,
                 new_bytes: int | None = None, diff_bytes: int | None = None,
                 duration_ms: int = 0, call_id: str | None = None) -> str:
    """Write the two rows of one write call and return its id. `applying` leaves them open
    (`tool_calls` running, the code `uncertain`) for `finish_write`; its caller holds the
    call's lock (`mcp.audit.call_lock`) from before this call, so that `recover_writes` never
    takes a live write for a dead one."""
    assert code in WRITE_RESULT_CODES and state in WRITE_STATES
    assert state != "applying" or code == "uncertain"
    call_id = call_id or new_call_id()
    now = utc_now()
    decision, reason, status, error = _tool_row(code, state)
    finished = None if state == "applying" else now
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, ?, 'write', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (call_id, SERVER, call.tool, decision, reason,
             _hmac(key, call.canonical_args) if call.canonical_args else None,
             len(call.canonical_args), status, error, duration_ms, now, finished,
             call.plan.plan_id if call.plan is not None else None,
             call.plan.position if call.plan is not None else None))
        conn.execute(
            "INSERT INTO workspace_writes (call_id, kind, code, approval, means, approval_hash, "
            "state, path_hmac, old_bytes, new_bytes, diff_bytes, created_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, kind, code, approval, means, approval_hash, state,
             path_hmac(key, call.relative) if call.relative else None, old_bytes, new_bytes,
             diff_bytes, now, finished))
    return call_id


def finish_write(conn: sqlite3.Connection, call_id: str, *, code: str, state: str,
                 duration_ms: int) -> None:
    """Close the rows `record_write(..., state="applying")` left open."""
    assert state in ("applied", "refused", "uncertain") and code in WRITE_RESULT_CODES
    decision, reason, status, error = _tool_row(code, state)
    now = utc_now()
    with transaction(conn):
        conn.execute("UPDATE tool_calls SET status = ?, error_code = ?, duration_ms = ?, "
                     "finished_at = ? WHERE call_id = ? AND status = 'running'",
                     (status, error, duration_ms, now, call_id))
        conn.execute("UPDATE workspace_writes SET code = ?, state = ?, finished_at = ? "
                     "WHERE call_id = ? AND state = 'applying'", (code, state, now, call_id))


def recover_writes(conn: sqlite3.Connection, data_dir: Path) -> int:
    """Every write left `applying` by a process that is gone (its call lock is free) becomes
    `uncertain`: its file may or may not have changed, and it is never applied again (SEC-07)."""
    from harness.mcp.audit import call_lock, forget_lock

    open_rows = [row[0] for row in conn.execute(
        "SELECT call_id FROM workspace_writes WHERE state = 'applying'").fetchall()]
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
                    "UPDATE workspace_writes SET state = 'uncertain', code = 'uncertain', "
                    "finished_at = ? WHERE call_id = ? AND state = 'applying'", (now, call_id))
            recovered += cursor.rowcount
        finally:
            lock.release()
            forget_lock(data_dir, call_id)
    return recovered
