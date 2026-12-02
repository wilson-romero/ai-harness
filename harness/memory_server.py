"""The second memory as an internal server of the plan catalogue (memory-recall, cut B, design
D9-D13, D16, D17): `memory.search` and `memory.read`.

Like the work folder's `workspace` (`harness/workspace/server.py`): a literal table in code,
decided by the same policy, bound by the same entry hash, audited in `tool_calls`, never
started as a process. It exists only while a vault is configured and `/recall` is on for the
session: otherwise no `memory` server is in the catalogue and a plan that names it is refused
as `server_not_allowed`. Its name is reserved: a local MCP list that declares `memory` is
refused when it is read.

Both tools are reads with every argument bounded (a pattern and at most 64 characters, or an
integer range; memory-search-ranking gives the search two more such strings, `synonyms` and
`translation`, rather than one longer `terms`), so inside the agent they run by rule, without a box (code-mode A3-12), and
their results go to the provider without the send box (`unboxed_servers`, as the work folder:
the owner's decision of 2026-11-29, D11). What they return is foreign text, built by the pure
functions of `harness/memory/tools.py`; the loop puts it inside its results block, marked as
data. The audit keeps codes, counts and a keyed hash of the vault path: never a term, a path
or a line of a note (D13).
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from harness.mcp.audit import PlanLink, new_call_id
from harness.mcp.config import InternalServer, ToolEntry
from harness.mcp.policy import ParsedArguments
from harness.memory import tools
from harness.memory_provenance import checker
from harness.storage.database import transaction, utc_now
from harness.workspace.rules import name_refusal
from harness.workspace.server import bounded

if TYPE_CHECKING:
    from harness.mcp.client import StopSignal

SERVER = "memory"
PATH_DOMAIN = b"ai-harness/memory-read-path/v1\n"
VAULT_DOMAIN = b"ai-harness/memory-vault/v1\n"
# Refusals decided from the arguments alone: audited as a denied call (`argument_invalid`).
ARGUMENT_CODES = frozenset({"bad_arguments", "unsafe_path", "denied_name"})
PATH_HINT = ("Un path válido es relativo al vault, con / entre sus partes y hasta "
             f"{tools.PATH_MAX_CHARS} caracteres (por ejemplo Memoria-CC/MEMORY.md); para un "
             "nombre más largo usa el id note-… que imprime memory.search.")

TOOLS: dict[str, ToolEntry] = {
    "search": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": tools.SEARCH_MAX_OUTPUT_BYTES + 1024,
        "description": "notes of the second memory with any of the words, best first: layer, "
                       "path and id of each",
        "arguments": {
            "terms": {"type": "string", "max_length": tools.TERMS_MAX_CHARS,
                      "pattern": tools.TERMS_PATTERN, "required": True},
            "synonyms": {"type": "string", "max_length": tools.TERMS_MAX_CHARS,
                         "pattern": tools.TERMS_PATTERN, "required": False},
            "translation": {"type": "string", "max_length": tools.TERMS_MAX_CHARS,
                            "pattern": tools.TERMS_PATTERN, "required": False},
            "limit": {"type": "integer", "minimum": 1, "maximum": tools.SEARCH_MAX_LIMIT},
        },
    }),
    "read": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": tools.READ_MAX_OUTPUT_BYTES + 1024,
        "description": "numbered lines of one note of the second memory, by path or by id "
                       "(mem-… or the note-… a search printed)",
        "arguments": {
            "path": {"type": "string", "max_length": tools.PATH_MAX_CHARS,
                     "pattern": tools.PATH_PATTERN, "required": False},
            "id": {"type": "string", "max_length": 21, "pattern": tools.ID_PATTERN,
                   "required": False},
            "offset": {"type": "integer", "minimum": 1, "maximum": tools.READ_MAX_OFFSET},
            "limit": {"type": "integer", "minimum": 1, "maximum": tools.READ_MAX_LINES},
        },
    }),
}


def _hmac(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def path_hmac(key: bytes, relative: str) -> str:
    return _hmac(key, PATH_DOMAIN + relative.encode("utf-8", errors="surrogatepass"))


def denied(parts: tuple[str, ...]) -> bool:
    """D17: the names the harness never reads: the work folder's closed list, and the
    vault's own rule on the name without `.md` (`tools.denied_name`)."""
    return name_refusal(parts) is not None or tools.denied_name(parts)


def run_tool(root: Path, tool: str, arguments: Mapping[str, Any],
             provenance=None, *, prefs_off: bool = False,
             session_id: str | None = None) -> tools.ToolAnswer:
    """One call of the table, as text for a plan's result block."""
    if tool == "search":
        return tools.search_notes(root, arguments["terms"],
                                  arguments.get("limit", tools.SEARCH_DEFAULT_LIMIT),
                                  synonyms=arguments.get("synonyms"),
                                  translation=arguments.get("translation"),
                                  provenance=provenance, denied=denied, prefs_off=prefs_off,
                                  session_id=session_id)
    if tool == "read":
        return tools.read_note(root, path=arguments.get("path"), ident=arguments.get("id"),
                               offset=arguments.get("offset", 1),
                               limit=arguments.get("limit", tools.READ_DEFAULT_LINES),
                               provenance=provenance, denied=denied, prefs_off=prefs_off)
    return tools.ToolAnswer("bad_arguments", f"refused: {tool} is not a read of the memory")


def record_call(conn: sqlite3.Connection, key: bytes, *, tool: str, canonical_args: bytes,
                answer: tools.ToolAnswer, result_bytes: int | None, duration_ms: int,
                plan: PlanLink | None) -> str:
    """The two rows of one call, in one transaction, finished (a read has no effect)."""
    code = answer.code
    assert code in tools.CODES, code
    call_id = new_call_id()
    now = utc_now()
    if code == tools.OK:
        decision, reason, status, error = "allowed", "allowed", "completed", None
    elif code == "timeout":
        decision, reason, status, error = "allowed", "allowed", "timeout", "timeout"
    elif code == "interrupted":
        decision, reason, status, error = "allowed", "allowed", "failed", "interrupted"
    elif code in ARGUMENT_CODES:
        decision, reason, status, error = "denied", "argument_invalid", "denied", None
    elif code == "recall_off":  # the server is no longer offered: as a plan naming it
        decision, reason, status, error = "denied", "server_not_allowed", "denied", None
    else:
        decision, reason, status, error = "allowed", "allowed", "failed", "tool_error"
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, ?, 'read', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, SERVER, tool, decision, reason,
             _hmac(key, canonical_args) if canonical_args else None, len(canonical_args),
             status, error, result_bytes, duration_ms, now, now,
             plan.plan_id if plan is not None else None,
             plan.position if plan is not None else None))
        conn.execute(
            "INSERT INTO memory_reads (call_id, code, skip, path_hmac, results, redactions, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (call_id, code, answer.skip if code == "skipped" else None,
             path_hmac(key, answer.relative) if answer.relative else None,
             answer.results, answer.redactions, now))
    return call_id


class MemoryServer(InternalServer):
    """The `memory` server of one conversation's vault."""

    tools = TOOLS

    def __init__(self, root: Path, key: bytes, session_id: str | None = None) -> None:
        self.root = root
        self.session_id = session_id
        self.vault = _hmac(key, VAULT_DOMAIN + str(root).encode("utf-8", "surrogatepass"))

    def _switches(self, conn: sqlite3.Connection) -> tuple[bool, bool]:
        """(`/recall` on, `/recall prefs` off) for the session now, read again on each call:
        another terminal may have switched them while a loop runs (independent review of
        #73, BAJA 6d). Without a session (a test of the server alone): on, on."""
        if self.session_id is None:
            return True, False
        row = conn.execute("SELECT recall, prefs FROM sessions WHERE session_id = ?",
                           (self.session_id,)).fetchone()
        if row is None:
            return False, True
        return row[0] == "on", row[1] == "off"

    def refusal_hint(self, tool: str, reason: str, detail: str) -> str | None:
        if tool == "read" and reason == "argument_invalid" and detail.startswith(
                "argument path "):
            return PATH_HINT
        return None

    def bound(self) -> dict[str, Any]:
        return {"internal": SERVER, "vault": self.vault}

    def call(self, conn: sqlite3.Connection, key: bytes, tool: str, parsed: ParsedArguments,
             plan: PlanLink | None, stop: StopSignal | None = None):
        from harness.mcp.client import Outcome
        from harness.mcp.gateway import COMPLETED, FAILED, TIMEOUT, CallReport
        from harness.mcp.policy import Decision
        from harness.mcp.render import Rendered

        started = time.monotonic()
        allowed = Decision(True, "allowed", operation="read")
        recall_on, prefs_off = self._switches(conn)
        if not recall_on:  # nothing of the vault is read or sent
            answer = tools.ToolAnswer("recall_off", "refused: recall_off: /recall off holds "
                                      "for this session now; nothing of the vault was read")
            call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                                  answer=answer, result_bytes=None, duration_ms=0, plan=plan)
            outcome = Outcome(phase="done", call_bytes=0, duration_ms=0, call_sent=False)
            return CallReport(FAILED, allowed, outcome, "tool_error",
                              Rendered(answer.text, 0), call_id)
        # Read in this thread: the connection belongs to it. Once per call (D1's checker).
        provenance = checker(conn, key)
        arguments = dict(parsed.value)
        finished, answer = bounded(
            lambda: run_tool(self.root, tool, arguments, provenance, prefs_off=prefs_off,
                             session_id=self.session_id),
            self.call_timeout_s, stop)
        duration = int((time.monotonic() - started) * 1000)
        if not finished:
            code = "interrupted" if stop is not None and stop.is_set() else "timeout"
            call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                                  answer=tools.ToolAnswer(code, ""), result_bytes=None,
                                  duration_ms=duration, plan=plan)
            outcome = Outcome(phase="call", error_code=code, call_sent=True,
                              interrupted=code == "interrupted", duration_ms=duration)
            if code == "interrupted":
                interrupt = KeyboardInterrupt()
                interrupt.outcome = outcome  # type: ignore[attr-defined]
                raise interrupt
            return CallReport(TIMEOUT, allowed, outcome, "timeout", call_id=call_id)
        # The tools leave no surrogate; should one still come, it is replaced, never raised.
        text = answer.text.encode("utf-8", "replace").decode("utf-8")
        answer = dataclasses.replace(answer, text=text)
        data = text.encode("utf-8")
        call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                              answer=answer,
                              result_bytes=len(data) if answer.code == tools.OK else None,
                              duration_ms=duration, plan=plan)
        outcome = Outcome(phase="done", call_bytes=len(data), duration_ms=duration,
                          call_sent=True)
        rendered = Rendered(answer.text, answer.redactions)
        if answer.code == tools.OK:
            return CallReport(COMPLETED, allowed, outcome, None, rendered, call_id)
        return CallReport(FAILED, allowed, outcome, "tool_error", rendered, call_id)


def with_memory(config, root: Path | None, key: bytes, session_id: str | None = None):
    """The policy view of a question plus the `memory` server, when the vault is offered."""
    if root is None:
        return config
    return dataclasses.replace(config, internal={**config.internal,
                                                 SERVER: MemoryServer(root, key, session_id)})
