"""The work folder as an internal server of the plan catalogue (workspace-tools D6, D7, B2).

`read`, `list`, `glob` and `grep` (workspace-search) become tools of a server named
`workspace` that the harness itself is: a
literal table in code, under the same policy (`decide_before_start`), the same entry hash
(`policy.entry_sha256`, which here binds a keyed hash of the folder) and the same `tool_calls`
audit as an MCP server, and never started as a process. It exists only while the person has
set a work folder for the session (`/workspace <path>`): without one, no `workspace` server is
in the catalogue and a plan that names it is `server_not_allowed`.

The `path` argument counts as bounded under the loop's rule (code-mode A3-12): a pattern and at
most 64 characters (`BOUNDED_STRING_MAX_LENGTH`), on top of the confinement of D2 and the
fixed rules of D3, which still decide every path. So inside `/agent` the reads run by rule;
see design B2-2 for why that is acceptable and what still leaves the machine.

What a call returns is foreign text made visible, redacted and bounded by `tools`, every file
line or listed name after `| `; the harness's own line goes first and never holds file text.
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from harness.mcp.audit import PlanLink
from harness.mcp.config import BOUNDED_STRING_MAX_LENGTH, InternalServer, ToolEntry
from harness.mcp.policy import ParsedArguments
from harness.workspace.audit import SERVER, record_call
from harness.workspace.codes import OK, WorkspaceRefused
from harness.workspace.paths import Root
from harness.workspace.render import prefixed
from harness.workspace.search import (
    PATTERN_MAX_CHARS,
    SEARCH_MAX_OUTPUT_BYTES,
    glob_files,
    grep_files,
    head,
    notes,
)
from harness.workspace.tools import (
    LIST_MAX_DEPTH,
    READ_DEFAULT_LINES,
    READ_MAX_LINES,
    READ_MAX_OUTPUT_BYTES,
    list_folder,
    read_file,
)
from harness.workspace.write import Reads

if TYPE_CHECKING:
    from harness.mcp.client import StopSignal

# A relative path the model may name: components of ASCII letters, digits, `.`, `_` and `-`,
# none `.` or `..` (each starts with an optional dot and then a letter, a digit or `_`), `/`
# between them. A name outside it (a space, an accent) cannot be read by a plan in this
# version; `main.py workspace read` reads any name the confinement accepts.
PATH_PATTERN = r"\.?[A-Za-z0-9_][A-Za-z0-9._-]*(/\.?[A-Za-z0-9_][A-Za-z0-9._-]*)*"
PATH_MAX_CHARS = BOUNDED_STRING_MAX_LENGTH
# How a plan may name the work folder itself where `path` is optional: the same as leaving
# `path` out (workspace-search, owner's trial). Exactly these three; `..`, `/`, `~` and the
# rest are checked against PATH_PATTERN as before.
WHOLE_FOLDER = frozenset({"", ".", "./"})
# What the correction of a plan whose `path` was refused adds (owner's trial; review of #70,
# BAJA 5): fixed text, and «omit path» only where `path` may be left out.
PATH_HINT_REQUIRED = ("Un path válido es relativo a la carpeta de trabajo, sin ./ ni / al "
                      "principio y sin .. (por ejemplo src/app.py).")
PATH_HINT_OPTIONAL = PATH_HINT_REQUIRED.removesuffix(".") + "; para toda la carpeta, omite path."
MAX_OFFSET = 1_000_000
RESULT_MAX_BYTES = READ_MAX_OUTPUT_BYTES + 1024  # the rows plus the harness's two lines
FOLDER_DOMAIN = b"ai-harness/workspace-folder/v1\n"

_PATH = {"type": "string", "max_length": PATH_MAX_CHARS, "pattern": PATH_PATTERN}
# The patterns of `glob` and `grep` (workspace-search D2): 64 characters, so that they count as
# bounded; a glob in its own characters, a regex in printable ASCII.
GLOB_PATTERN = r"[A-Za-z0-9_.*?/-]+"
REGEX_PATTERN = r"[ -~]+"
_GLOB = {"type": "string", "max_length": PATTERN_MAX_CHARS, "pattern": GLOB_PATTERN}
# What one line of new content may be in a plan (workspace-write D2): the plan's own 16 KiB
# bound is the real limit; these only keep one argument from taking all of it in one string.
LINES_MAX_ITEMS = 400
LINE_MAX_CHARS = 500
_LINES = {"type": "lines", "max_items": LINES_MAX_ITEMS, "max_length": LINE_MAX_CHARS}
WRITE_TOOLS = frozenset({"write", "edit"})
# code-run D11: the agent's third kind of step. An effect like a write (operation `write`: the
# policy denies it, so neither the gateway nor `execute_plan` can run it); only the agent's
# runner (`run_step`), after the command's own box, runs it. In the agent's view only.
RUN_TOOL = "run"
RUN_TIMEOUT_MAX_S = 600  # `run.TIMEOUT_MAX_S`, not imported: `run` loads the MCP SDK
RUN_ARGV_MAX_ITEMS = 32
RUN_ARG_MAX_CHARS = 256
RUN_ENTRY = ToolEntry.model_validate({
    "operation": "write",
    "description": "run ONE program in the work folder (argv: program, words; no shell); "
                   "the person approves it",
    "arguments": {
        "argv": {"type": "lines", "min_items": 1, "max_items": RUN_ARGV_MAX_ITEMS,
                 "max_length": RUN_ARG_MAX_CHARS, "required": True},
        "cwd": {**_PATH, "required": False},
        "timeout": {"type": "integer", "minimum": 1, "maximum": RUN_TIMEOUT_MAX_S},
    },
})
TOOLS: dict[str, ToolEntry] = {
    "list": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": RESULT_MAX_BYTES,
        "description": "names in a folder of the work folder (path relative to it, none for "
                       "its top); links and denied names are marked",
        "arguments": {
            "path": {**_PATH, "required": False},
            "depth": {"type": "integer", "minimum": 1, "maximum": LIST_MAX_DEPTH},
        },
    }),
    "read": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": RESULT_MAX_BYTES,
        "description": "numbered lines of one text file of the work folder (path relative to "
                       f"it), {READ_DEFAULT_LINES} unless limit says otherwise",
        "arguments": {
            "path": {**_PATH, "required": True},
            "offset": {"type": "integer", "minimum": 1, "maximum": MAX_OFFSET},
            "limit": {"type": "integer", "minimum": 1, "maximum": READ_MAX_LINES},
        },
    }),
    # workspace-search (D2): reads like the two above, every argument bounded so that they run
    # by rule inside `/agent` too; the descriptions are short (each one is sent every turn).
    "glob": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": RESULT_MAX_BYTES,
        "description": "files whose path matches (* ? **; without / at any depth); "
                       "no path: the whole folder",
        "arguments": {
            "pattern": {**_GLOB, "required": True},
            "path": {**_PATH, "required": False},
        },
    }),
    "grep": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": RESULT_MAX_BYTES,
        "description": "lines matching a Python regex in text files; glob filters them; "
                       "no path: the whole folder",
        "arguments": {
            "pattern": {"type": "string", "max_length": PATTERN_MAX_CHARS,
                        "pattern": REGEX_PATTERN, "required": True},
            "path": {**_PATH, "required": False},
            "glob": {**_GLOB, "required": False},
        },
    }),
    # workspace-write: never auto_read, never run by the gateway (the policy denies every
    # write); only `write_flow`, after the box of each file, writes.
    "write": ToolEntry.model_validate({
        "operation": "write",
        "description": "create one NEW text file (its folder must exist) from its lines; "
                       "the person approves its exact diff",
        "arguments": {
            "path": {**_PATH, "required": True},
            "lines": {**_LINES, "min_items": 1, "required": True},
        },
    }),
    "edit": ToolEntry.model_validate({
        "operation": "write",
        "description": "replace old_lines (found exactly once) by new_lines in a file read "
                       "in this session; the person approves the diff",
        "arguments": {
            "path": {**_PATH, "required": True},
            "old_lines": {**_LINES, "min_items": 1, "required": True},
            "new_lines": {**_LINES, "required": True},
        },
    }),
}


def folder_hmac(key: bytes, root: Root) -> str:
    """The folder as a keyed hash of its resolved path and its identity: what `/workspace
    send off` (B2-12) and the plan's entry hash bind, never the path itself (D7)."""
    data = f"{root.path}\n{root.device}:{root.inode}".encode("utf-8", errors="surrogatepass")
    return hmac.new(key, FOLDER_DOMAIN + data, hashlib.sha256).hexdigest()


class Folder:
    """The work folder of one conversation, shared by every policy view built from it. Once
    a call finds the folder replaced (`workspace_changed`), it stays suspended, even if the
    same folder comes back, until the person chooses one again (D1)."""

    def __init__(self, root: Root) -> None:
        self.root = root
        self.suspended = False
        # What this session read of this folder (workspace-write D4): a new folder, a new
        # (empty) record.
        self.reads = Reads()


@dataclass(frozen=True)
class Answer:
    code: str
    text: str
    redactions: int = 0
    relative: str | None = None
    # A successful `read`: (relative path, SHA-256 of the whole file, st_dev, st_ino).
    mark: tuple[str, str, int, int] | None = None


def run_tool(root: Root, tool: str, arguments: dict[str, Any]) -> Answer:
    """One call of the table, as text for a plan's result block. Raises nothing it expects:
    a refusal is an `Answer` with its code and the harness's reason."""
    relative = arguments.get("path")
    if tool not in ("read", "list", "glob", "grep"):  # never: the policy denies every write
        return Answer("not_found", f"refused: {tool} is not a read of the work folder")
    try:
        if tool in ("glob", "grep"):
            return _search(root, tool, arguments)
        if tool == "read":
            result = read_file(root, relative, arguments.get("offset", 1),
                               arguments.get("limit", READ_DEFAULT_LINES))
            span = (f"lines {result.first}-{result.last} of {result.total}" if result.rows
                    else f"no lines of {result.total}")
            lines = [f"read: {result.relative}, {span}, sha256 {result.sha256[:12]}, newline "
                     f"{result.newline}, bom {'yes' if result.bom else 'no'}",
                     *(prefixed(row) for row in result.rows)]
            if result.output_cut:
                lines.append(f"[output cut at {READ_MAX_OUTPUT_BYTES} bytes; continue with "
                             f"offset {result.last + 1}]")
            return Answer(OK, "\n".join(lines), result.redactions, relative,
                          (result.relative, result.sha256, result.device, result.inode))
        listed = list_folder(root, relative, arguments.get("depth", 1))
        marks = ", ".join(f"{count} {name}" for name, count in sorted(listed.marks.items()))
        head = (f"list: {listed.relative}, {len(listed.rows)} entries"
                f"{', ' + marks if marks else ''}")
        rows, used, cut = [], len(head.encode("utf-8")) + 1, False
        for row in listed.rows:
            line = prefixed(row)
            size = len(line.encode("utf-8")) + 1
            if used + size > READ_MAX_OUTPUT_BYTES:
                cut = True
                break
            rows.append(line)
            used += size
        tail = []
        more = len(listed.rows) - len(rows) + listed.missing
        more_shown = f"more than {more}" if listed.missing_capped else str(more)
        if cut:
            tail.append(f"[listing cut at {READ_MAX_OUTPUT_BYTES} bytes after {len(rows)} "
                        f"entries; {more_shown} more not shown; list a subfolder]")
        elif listed.stopped:
            tail.append(f"[listing stopped at 500 entries; {more_shown} more not listed]")
        return Answer(OK, "\n".join([head, *rows, *tail]), listed.redactions, relative)
    except WorkspaceRefused as refused:
        detail = f": {refused.detail}" if refused.detail else ""
        return Answer(refused.code, f"refused: {refused.code}{detail}", 0, relative)


def _search(root: Root, tool: str, arguments: dict[str, Any]) -> Answer:
    """`glob` or `grep` as text: the harness's line, the rows after `| ` up to the output
    bound, and its notes (workspace-search D5). Raises the refusals for `run_tool`."""
    relative = arguments.get("path")
    if tool == "glob":
        found = glob_files(root, arguments["pattern"], relative)
    else:
        found = grep_files(root, arguments["pattern"], relative, arguments.get("glob"))
    first = head(found, tool)
    rows, used = [], len(first.encode("utf-8")) + 1
    for row in found.rows:
        line = prefixed(row)
        size = len(line.encode("utf-8")) + 1
        if used + size > SEARCH_MAX_OUTPUT_BYTES:
            break
        rows.append(line)
        used += size
    return Answer(OK, "\n".join([first, *rows, *notes(found, tool, len(rows))]),
                  found.redactions, relative)


class WorkspaceServer(InternalServer):
    """The `workspace` server of one session's work folder."""

    tools = TOOLS
    writes_by_diff = True  # its writes go to `write_flow`, one box per file (workspace-write)

    def __init__(self, folder: Folder, key: bytes, *, writes: bool = True,
                 runs: bool = False) -> None:
        self.state = folder
        self.folder = folder_hmac(key, folder.root)
        if not writes:  # plan mode's view (workspace-write D6): the reads only, never a run
            self.tools = {name: entry for name, entry in TOOLS.items()
                          if name not in WRITE_TOOLS}
            self.writes_by_diff = False
        elif runs:  # the agent's view (code-run D11): the reads, the writes and `run`
            self.tools = {**TOOLS, RUN_TOOL: RUN_ENTRY}
            self.run_tools = frozenset({RUN_TOOL})

    def plan_arguments(self, tool: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        """workspace-search, owner's trial: for a tool whose `path` is optional (list, glob,
        grep), exactly `""`, `.` and `./` are the work folder itself, as when `path` is left
        out, so they are dropped before the checks. Any other value is checked as written; a
        required `path` (read, write, edit) is never touched."""
        entry = self.tools.get(tool)
        spec = entry.arguments.get("path") if entry is not None else None
        value = arguments.get("path")
        if spec is None or spec.required or not isinstance(value, str) \
                or value not in WHOLE_FOLDER:
            return arguments
        return {name: given for name, given in arguments.items() if name != "path"}

    def refusal_hint(self, tool: str, reason: str, detail: str) -> str | None:
        """What a refused `path` looks like when valid; «omit it» only where it is optional."""
        entry = self.tools.get(tool)
        spec = entry.arguments.get("path") if entry is not None else None
        if spec is None or reason != "argument_invalid" or \
                not detail.startswith("argument path "):
            return None
        return PATH_HINT_REQUIRED if spec.required else PATH_HINT_OPTIONAL

    def bound(self) -> dict[str, Any]:
        return {"internal": SERVER, "folder": self.folder}

    def call(self, conn: sqlite3.Connection, key: bytes, tool: str, parsed: ParsedArguments,
             plan: PlanLink | None, stop: StopSignal | None = None):
        from harness.mcp.client import Outcome
        from harness.mcp.gateway import COMPLETED, FAILED, TIMEOUT, CallReport
        from harness.mcp.policy import Decision
        from harness.mcp.render import Rendered

        started = time.monotonic()
        finished = False
        try:
            if self.state.suspended:
                raise WorkspaceRefused("workspace_changed", "the work folder is suspended since "
                                       "it was found replaced; choose it again with /workspace")
            # `locate` checks the root first (`check_root_unchanged`): a replaced folder gives
            # `workspace_changed`, which suspends it below.
            finished, answer = bounded(lambda: run_tool(self.state.root, tool,
                                                        dict(parsed.value)),
                                       self.call_timeout_s, stop)
        except WorkspaceRefused as refused:
            finished, answer = True, Answer(refused.code,
                                            f"refused: {refused.code}: {refused.detail}")
        duration = int((time.monotonic() - started) * 1000)
        allowed = Decision(True, "allowed", operation="read")
        relative = parsed.value.get("path") if isinstance(parsed.value, dict) else None
        if not finished:
            # Cut by its timeout or by the stop (Ctrl+C, the plan's deadline). The worker
            # thread may still be blocked in the file system; it holds no lock and writes
            # nothing, and what it reads later is dropped (design B2-9).
            code = "interrupted" if stop is not None and stop.is_set() else "timeout"
            call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                                  code=code, relative=relative, result_bytes=None,
                                  duration_ms=duration, plan=plan)
            outcome = Outcome(phase="call", error_code=code, call_sent=True,
                              interrupted=code == "interrupted", duration_ms=duration)
            if code == "interrupted":
                interrupt = KeyboardInterrupt()
                interrupt.outcome = outcome  # type: ignore[attr-defined]
                raise interrupt
            return CallReport(TIMEOUT, allowed, outcome, "timeout", call_id=call_id)
        if answer.code == "workspace_changed":
            self.state.suspended = True
        if answer.code == OK and answer.mark is not None:
            self.state.reads.record(*answer.mark)
        data = answer.text.encode("utf-8")
        call_id = record_call(
            conn, key, tool=tool, canonical_args=parsed.canonical, code=answer.code,
            relative=answer.relative, result_bytes=len(data) if answer.code == OK else None,
            duration_ms=duration, plan=plan)
        outcome = Outcome(phase="done", call_bytes=len(data), duration_ms=duration,
                          call_sent=True)
        rendered = Rendered(answer.text, answer.redactions)
        if answer.code == OK:
            return CallReport(COMPLETED, allowed, outcome, None, rendered, call_id)
        return CallReport(FAILED, allowed, outcome, "tool_error", rendered, call_id)


def bounded(work: Callable[[], Answer], timeout_s: float,
            stop: StopSignal | None) -> tuple[bool, Answer | None]:
    """Run `work` in a worker thread and wait for it at most `timeout_s`, or until `stop` is
    set: `(True, answer)` if it finished, `(False, None)` if it was cut. A read or a listing on
    a network mount that stops answering blocks inside the operating system, where no thread
    can be cancelled: the wait is what is bounded, not the system call (design B2-9)."""
    done = threading.Event()
    box: list[Answer | BaseException] = []

    def run() -> None:
        try:
            box.append(work())
        except BaseException as error:  # noqa: BLE001 - handed back to the caller's thread
            box.append(error)
        finally:
            done.set()

    worker = threading.Thread(target=run, name="workspace-call", daemon=True)
    if stop is not None:
        stop.bind(done.set)
    try:
        if stop is None or not stop.is_set():
            worker.start()
            done.wait(timeout_s)
    finally:
        if stop is not None:
            stop.unbind()
    if not box:
        return False, None
    if isinstance(box[0], BaseException):
        raise box[0]
    return True, box[0]
