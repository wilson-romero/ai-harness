"""One command run in the work folder, from its box to its rows (code-run design D8, D9).

`run_command` is the whole of one run, for `/run` typed by the person and for a run step the
model proposes in the loop (`run_step`): check the command (`run.prepare`, nothing started),
show its box (the exact words, the program found, the folder, the working directory, the
environment names, the limits and the warning that there is no sandbox), decide it through
the same guard as the writes (`write_flow.ask`: a grant only on an interactive terminal,
answered before the expiry, with no Ctrl+C), check the folder, the working directory and the
program again, and only then run it in a worker thread (`run.run_bounded`), where Ctrl+C ends its
tree. Every outcome leaves its two rows (`tool_calls` and `workspace_runs`, migration 018);
a run in course holds its call lock, so that one cut by a dead process becomes `uncertain`
at the next run and is never started again.

There is no "allow always" in this cut (design D10): every run asks its box.
"""

from __future__ import annotations

import functools
import json
import re
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath

from harness.mcp.audit import PlanLink, call_lock, forget_lock, new_call_id
from harness.outcome import DONE, NOT_DONE, UNCERTAIN, Outcome
from harness.storage.database import transaction, utc_now
from harness.text.safe_text import terminal_safe
from harness.workspace import allowances, permission, run
from harness.workspace.audit import SERVER, _hmac, path_hmac
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.paths import Root, check_root_unchanged
from harness.workspace.render import visible
from harness.workspace.server import Folder, folder_hmac
from harness.workspace.write_flow import (
    ALREADY_REJECTED,
    Asker,
    Notice,
    RunGuard,
    ask,
    record_unasked,
)

RUN_BUTTON_QUESTION = ("Approve runs this one command now, exactly as shown; Reject runs "
                       "nothing.")
RUN_STATES = ("refused", "not_approved", "running", "completed", "uncertain")
# The box's first field, one sentence (independent review of #63, BLOQUEA-1: it is in the
# first rows at any size); the rest of what it means follows in `risks:`.
WARNING = ("NO sandbox: it runs as your account and can read, change and delete your files "
           "and use the network")
RISKS = ("it can read your credential files under HOME (~/.ssh, ~/.aws, ~/.npmrc, ~/.netrc), "
         "also the files the harness itself never reads; pytest, npm test or make run this "
         "folder's code, which the model may have written: approving the command approves that "
         "code too; the refused names (shells, sudo) are a convenience, not a control")
PERSON = "/run, typed by you"
SHOWN_ONLY = "its output is shown here only, sent nowhere"
# ALTA-1 c: what a model's run box says of where its output goes, and why that matters.
READS_ANYTHING = ("a command can read any file your account can, including ones the harness "
                  "itself never reads")
NEVER_READ_CODE = "denied_name_in_argv"
NEVER_READ_DETAIL = ("a word or the folder names a file the harness never reads (.env, keys, "
                     ".git and the like), or is a pattern that can match one (.e*, *.pem, *); "
                     "a command the model proposes may not name one")
ARGV_DOMAIN = b"ai-harness/workspace-run-argv/v1\n"
_PLAIN_NAME = re.compile(r"[A-Za-z0-9._+-]{1,64}")


@dataclass(frozen=True)
class RunRequest:
    """What is asked to run, and who asks (`person` or `model`) and how the box says so."""

    argv: tuple[str, ...]
    cwd: str | None = None
    timeout_s: int = run.TIMEOUT_DEFAULT_S
    source: str = "person"
    source_label: str = PERSON
    output_to: str = SHOWN_ONLY
    link: PlanLink | None = None  # the loop's plan and step that proposed it (code-run D11)


# What one loop must not ask again (code-run D11): `write_flow.RunGuard`.
Guard = RunGuard


@dataclass(frozen=True)
class RunOutcome:
    status: str  # completed, refused, not_approved, uncertain
    code: str  # ok, timeout, interrupted, a refusal's code, the decision, uncertain
    detail: str
    call_id: str
    argv: tuple[str, ...]
    command: run.Command | None = None
    result: run.RunResult | None = None
    shown: run.Shown | None = None


def parse_words(words: tuple[str, ...] | list[str]) -> tuple[tuple[str, ...], str | None, int]:
    """`/run`'s words: `--cwd DIR` and `--timeout S` first (each once), `--` to end them, then
    the command. A timeout that is not a number is kept as invalid, so its refusal has a row."""
    from harness.core.errors import UsageError

    rest = list(words)
    cwd: str | None = None
    timeout_s: int | None = None
    while rest and rest[0] in ("--cwd", "--timeout"):
        option = rest.pop(0)
        if not rest:
            raise UsageError(f"/run {option} needs a value; nothing was run")
        value = rest.pop(0)
        if option == "--cwd":
            if cwd is not None:
                raise UsageError("/run takes --cwd once; nothing was run")
            cwd = value
        else:
            if timeout_s is not None:
                raise UsageError("/run takes --timeout once; nothing was run")
            timeout_s = int(value) if value.isascii() and value.isdigit() else -1
    if rest and rest[0] == "--":
        rest.pop(0)
    return tuple(rest), cwd, run.TIMEOUT_DEFAULT_S if timeout_s is None else timeout_s


# -- the rows (migration 018) ---------------------------------------------------------------------


def _tool_row(code: str, state: str) -> tuple[str, str, str, str | None]:
    """(decision, reason, status, error_code) of the `tool_calls` row of a run."""
    if state == "running":
        return "allowed", "allowed", "running", None
    if state == "completed":
        if code == "timeout":
            return "allowed", "allowed", "timeout", "timeout"
        if code == "interrupted":
            return "allowed", "allowed", "failed", "interrupted"
        return "allowed", "allowed", "completed", None  # whatever its exit code
    if state == "not_approved":
        return "denied", "write_requires_approval", "denied", None
    if state == "refused" and code in run.ARGUMENT_CODES:
        return "denied", "argument_invalid", "denied", None
    if code == "start_failed":
        return "allowed", "allowed", "failed", "spawn_failed"
    return "allowed", "allowed", "failed", "tool_error"


def _canonical_args(argv: tuple[str, ...], cwd: str | None, timeout_s: int | None) -> bytes:
    value = {"argv": list(argv), "cwd": cwd or ".", "timeout_s": timeout_s}
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                      ).encode("ascii")


def record_run(conn: sqlite3.Connection, key: bytes, *, session_id: str, source: str,
               code: str, state: str, argv: tuple[str, ...], approval: str = "not_asked",
               means: str | None = None, approval_hash: str | None = None,
               command: run.Command | None = None, cwd: str | None = None,
               timeout_s: int | None = None, written_here: bool | None = None,
               duration_ms: int = 0, call_id: str | None = None,
               link: PlanLink | None = None) -> str:
    """Write the two rows of one run and return its id. `running` leaves them open for
    `finish_run`; its caller holds the call's lock from before this call. The argv is kept
    as its keyed hash, the program as its file name when that is a plain name."""
    assert code in run.RUN_RESULT_CODES and state in RUN_STATES
    assert state != "running" or code == "uncertain"
    call_id = call_id or new_call_id()
    now = utc_now()
    decision, reason, status, error = _tool_row(code, state)
    finished = None if state == "running" else now
    if command is not None:
        cwd, timeout_s = command.cwd_relative, command.timeout_s
    arguments = _canonical_args(argv, cwd, timeout_s)
    argv_json = json.dumps(list(argv), separators=(",", ":"), ensure_ascii=True).encode("ascii")
    program = inside = None
    if command is not None:
        name = command.program.found.name
        program = name if _PLAIN_NAME.fullmatch(name) else None
        inside = int(command.program.inside is not None)
    if timeout_s is not None and not 1 <= timeout_s <= run.TIMEOUT_MAX_S:
        timeout_s = None  # a refused timeout is not a timeout the run had
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, 'run', 'write', ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)",
            (call_id, SERVER, decision, reason, _hmac(key, arguments), len(arguments), status,
             error, duration_ms, now, finished, link.plan_id if link else None,
             link.position if link else None))
        conn.execute(
            "INSERT INTO workspace_runs (call_id, session_id, source, code, approval, means, "
            "approval_hash, state, program, argv_hmac, argv_items, argv_bytes, cwd_hmac, "
            "inside_folder, written_here, timeout_s, duration_ms, created_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, str(session_id), source, code, approval, means, approval_hash, state,
             program, _hmac(key, ARGV_DOMAIN + argv_json) if argv else None, len(argv),
             len(argv_json), path_hmac(key, cwd or ".") if cwd is not None or command else None,
             inside, None if written_here is None else int(written_here), timeout_s,
             duration_ms, now, finished))
    return call_id


def finish_run(conn: sqlite3.Connection, call_id: str, *, code: str, state: str,
               duration_ms: int, result: run.RunResult | None = None,
               redactions: int | None = None) -> None:
    """Close the rows `record_run(..., state="running")` left open."""
    assert state in ("completed", "refused", "uncertain") and code in run.RUN_RESULT_CODES
    decision, reason, status, error = _tool_row(code, state)
    now = utc_now()
    values = (None, None, None, None, None)
    if result is not None:
        values = (result.exit_code, result.stop, int(result.tree_ended), result.stdout.total,
                  result.stderr.total)
    with transaction(conn):
        conn.execute("UPDATE tool_calls SET status = ?, error_code = ?, duration_ms = ?, "
                     "server_stopped = ?, finished_at = ? WHERE call_id = ? AND status = "
                     "'running'", (status, error, duration_ms, values[2], now, call_id))
        conn.execute("UPDATE workspace_runs SET code = ?, state = ?, exit_code = ?, "
                     "stop_reason = ?, tree_ended = ?, stdout_bytes = ?, stderr_bytes = ?, "
                     "redactions = ?, duration_ms = ?, finished_at = ? WHERE call_id = ? AND "
                     "state = 'running'",
                     (code, state, *values, redactions, duration_ms, now, call_id))


def refuse_run(conn: sqlite3.Connection, key: bytes, request: RunRequest, *, session_id,
               code: str, detail: str) -> RunOutcome:
    """A refusal decided outside `run_command` (the loop's `run_limit`): its rows, no box."""
    argv = tuple(request.argv)
    call_id = record_run(conn, key, session_id=str(session_id), source=request.source,
                         code=code, state="refused", argv=_bounded(argv), cwd=request.cwd,
                         timeout_s=request.timeout_s, link=request.link)
    return RunOutcome("refused", code, detail, call_id, argv)


def recover_runs(conn: sqlite3.Connection, data_dir: Path) -> int:
    """Every run left `running` by a process that is gone becomes `uncertain` (SEC-07): what
    it did is not known, its tree may still be alive (POSIX, the harness killed), and it is
    never started again."""
    open_rows = [row[0] for row in conn.execute(
        "SELECT call_id FROM workspace_runs WHERE state = 'running'").fetchall()]
    recovered = 0
    for call_id in open_rows:
        lock = call_lock(data_dir, call_id)
        if not lock.acquire():
            continue  # a live process is running it
        try:
            now = utc_now()
            with transaction(conn):
                conn.execute("UPDATE tool_calls SET status = 'failed', error_code = "
                             "'interrupted', finished_at = ? WHERE call_id = ? AND status = "
                             "'running'", (now, call_id))
                cursor = conn.execute(
                    "UPDATE workspace_runs SET state = 'uncertain', code = 'uncertain', "
                    "finished_at = ? WHERE call_id = ? AND state = 'running'", (now, call_id))
            recovered += cursor.rowcount
        finally:
            lock.release()
            forget_lock(data_dir, call_id)
    return recovered


def written_here(conn: sqlite3.Connection, key: bytes, session_id: str,
                 relative: str | None) -> bool:
    """Whether a write of this session (`/plan`) may have changed this file of the folder."""
    if relative is None:
        return False
    row = conn.execute(
        "SELECT 1 FROM workspace_writes w JOIN tool_calls c ON c.call_id = w.call_id "
        "JOIN plan_runs p ON p.plan_id = c.plan_id WHERE p.session_id = ? AND w.path_hmac = ? "
        "AND w.state IN ('applied', 'uncertain', 'applying') LIMIT 1",
        (str(session_id), path_hmac(key, relative))).fetchone()
    return row is not None


# -- the box --------------------------------------------------------------------------------------


def _outside(value: str) -> bool:
    if not value:
        return False
    posix, windows = PurePosixPath(value), PureWindowsPath(value)
    return bool(posix.is_absolute() or windows.is_absolute() or windows.drive
                or value.startswith("~") or ".." in posix.parts or ".." in windows.parts)


def outside_words(argv: tuple[str, ...]) -> list[int]:
    """The positions (after the program) of words that name a path outside the folder: an
    absolute path, a home path or a `..` component, also after a `=` (`--out=/x`, `x=/etc`)
    or a leading `@` (`@/etc/passwd`). A notice only, best-effort: a program may read a path
    from any word in any form."""
    found = []
    for position, word in enumerate(argv[1:], start=1):
        values = [word, word.split("=", 1)[1] if "=" in word else "", word[1:]
                  if word.startswith("@") else ""]
        if any(_outside(value) for value in values):
            found.append(position)
    return found


def file_paths(command: run.Command, root: Root) -> list[tuple[int, str]]:
    """(position after the program, path relative to the folder) of each word that names an
    existing file of the work folder, relative to the working directory: read when the
    command runs, so its content is not part of the approval (review of #63, finding 6). A
    notice only."""
    found = []
    base = root.path.resolve()
    for position, word in enumerate(command.argv[1:], start=1):
        if not word or word.startswith("-") or _outside(word):
            continue
        try:
            path = (command.cwd / word).resolve(strict=True)
        except (OSError, ValueError):
            continue
        if path.is_file() and path.is_relative_to(base):
            found.append((position, PurePosixPath(*path.relative_to(base).parts).as_posix()))
    return found


def file_words(command: run.Command, root: Root) -> list[int]:
    return [position for position, _ in file_paths(command, root)]


# -- the names the harness never reads (independent review of #63, ALTA-1 a) -------------------

_PIECES = re.compile(r"[=:,]")
_SEPARATORS = re.compile(r"[\\/]+")


def _components(value: str) -> tuple[str, ...]:
    """A path's components as the file system would take them, by both separators: `.` and
    empty ones dropped, `..` taken back, the trailing dots and spaces Windows ignores cut."""
    parts: list[str] = []
    for part in _SEPARATORS.split(value):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part.rstrip(". ") or part)
    return tuple(parts)


def names_never_read(value: str) -> bool:
    """Whether a word names a file the harness never reads (`rules.name_refusal`: `.env`, key
    files, `.git/...`), as it is, after a `=`, `:` or `,`, or after a leading `@`, in any
    relative or absolute form. Best-effort: a program can build a name the word does not
    show, and a look-alike letter is another name."""
    from harness.workspace.rules import name_refusal

    pieces = {value, *_PIECES.split(value)}
    pieces |= {piece.lstrip("@") for piece in pieces}
    return any(name_refusal(parts) is not None or _glob_can_name(parts)
               for parts in map(_components, pieces) if parts)


_GLOB = re.compile(r"[*?\[]")


def _never_read_samples() -> tuple[str, ...]:
    """A name of each never-read kind, for a pattern to be tried on: the components and names
    as they are, each prefix and suffix with a letter after or before it."""
    from harness.workspace import rules

    return (*rules.DENIED_COMPONENTS, *rules.DENIED_NAMES,
            *(prefix + "x" for prefix in rules.DENIED_PREFIXES), *rules.DENIED_PREFIXES,
            *("x" + suffix for suffix in rules.DENIED_SUFFIXES))


def _glob_can_name(parts: tuple[str, ...]) -> bool:
    """Third review of #63, MEDIA-1: a component with `*`, `?` or `[` (a pattern that `find
    -name`, `grep --include` or a program expands) that CAN match a never-read name: `.e*`,
    `*.pem`, `id_*`, `.g?t`. Case-insensitive, as the rules are; `*` alone can match `.env`."""
    from fnmatch import fnmatchcase

    samples = _never_read_samples()
    return any((_GLOB.search(part) and any(fnmatchcase(sample, part.casefold())
                                           for sample in samples))
               or (_REGEX.search(part) and _regex_can_name(part, samples))
               for part in parts)


# Review of #65, BAJA-4: a regular expression (`find -regex '.+/.+nv'`, `grep -r` with a
# pattern) names files as a glob does; `+`, `{` or a `.` before a repeat mark one.
_REGEX = re.compile(r"[+{]|\.[*+?]")


def _regex_can_name(part: str, samples: tuple[str, ...]) -> bool:
    try:
        pattern = re.compile(part, re.IGNORECASE)
    except re.error:
        return False  # not a regular expression: nothing it could match
    return any(pattern.fullmatch(sample) for sample in samples)


def never_read_words(argv: tuple[str, ...]) -> list[int]:
    """The positions (the program is 0) of words that name a file the harness never reads."""
    return [n for n, word in enumerate(argv) if isinstance(word, str) and names_never_read(word)]


def _positions(numbers: list[int]) -> tuple[str, bool]:
    return ", ".join(str(n) for n in numbers), len(numbers) > 1


def _how(command: run.Command) -> str:
    return ("named by its path" if "/" in command.argv[0] or "\\" in command.argv[0]
            else "found on the PATH of the start")


def _words(numbers: list[int], one: str, many: str) -> str:
    """`word 2 names a file`, `words 1, 3 name files`: the field's subject and verb agree."""
    listed, plural = _positions(numbers)
    return f"words {listed} name {many}" if plural else f"word {listed} names {one}"


def header_lines(command: run.Command, request: RunRequest, *, folder: str,
                 approval_hash: str, expires: str, written: bool,
                 files: list[int] | None = None, written_words: list[int] | None = None
                 ) -> Notice:
    """The harness's notice of a run, in the shared layout of the boxes (#62's `Notice`): above
    the command, the warning first (independent review of #63, BLOQUEA-1: in the first rows
    at any size), who proposed it, where its output goes and what in its words deserves a
    look; below it, the environment, the limits, the hash and the expiry. No path and no word
    of the command here (review of #63, finding 11): the program's and the folder's full paths
    are the first rows of the content."""
    program = command.program
    copied = " ".join(name for name in run.ENV_NAMES
                      if name in command.env and name not in run.FIXED_ENV)
    fixed = " ".join(f"{name}={value}" for name, value in run.FIXED_ENV.items())
    lines = [
        "Run approval requested",
        f"  warning:  {WARNING}",
        f"  source:   {request.source_label}",
        f"  output:   {request.output_to}",
        f"  risks:    {RISKS}",
        f"  program:  {terminal_safe(program.real.name)[:64]}, {_how(command)}; its full "
        "path and the folder's are the first rows below",
    ]
    if program.inside is not None:
        extra = ("; the harness wrote it in this session (its own box showed it)" if written
                 else "")
        lines.append(f"  inside:   the program is a file of this work folder "
                     f"({terminal_safe(program.inside)}){extra}")
    outside = outside_words(command.argv)
    if outside:
        lines.append(f"  paths:    {_words(outside, 'a path', 'paths')} outside the work "
                     "folder (best-effort)")
    never = [n for n in never_read_words(command.argv) if n > 0]
    if never:
        lines.append(f"  names:    {_words(never, 'a file', 'files')} the harness never "
                     "reads; the command reads it, and its output is shown here only")
    if files:
        lines.append(f"  files:    {_words(files, 'a file', 'files')} of the folder, read when "
                     "the command runs: "
                     + ("their content is not" if len(files) > 1 else "its content is not")
                     + " part of this approval")
    if written_words:
        lines.append(f"  written:  {_words(written_words, 'a file', 'files')} of the folder "
                     "written by the agent in this session (its own box showed it)")
    # loop-prompt-economy D5 (#62): the box's shared layout, the technical fields below.
    details = [
        f"  env:      {copied or '-'}, and {fixed}; nothing else",
        f"  limits:   timeout {command.timeout_s} s, then its process group is ended (a program "
        f"that leaves the group is not tracked); stdin closed; output kept to "
        f"{run.STREAM_MAX_LINES} lines a stream",
        f"  details:  work folder keyed hash {folder[:16]}",
        f"  hash:     {approval_hash}",
        f"  expires:  {expires} (UTC)",
    ]
    return Notice(lines, details, details)


def content_rows(command: run.Command, *, where: str) -> list[str]:
    """The command on one line, the program and the folder in full, then one row per word
    exactly as it is passed (the words may be the model's). It scrolls: any length fits."""
    program = command.program
    real = (f" -> {terminal_safe(str(program.real))}" if program.real != program.found else "")
    cwd = "." if command.cwd_relative == "." else terminal_safe(command.cwd_relative)
    return [f"command: {run.shown_argv(command.argv)}",
            f"program: {terminal_safe(str(program.found))}{real} ({_how(command)})",
            f"cwd:     {cwd} in {terminal_safe(where)}",
            # One JSON string a word (independent review of #63, BAJA-7): its quotes bound it,
            # so a word with spaces that wraps cannot pass for a row of its own; all of it
            # ASCII (third review, BAJA-4): a look-alike quote is `\uff02`, never a quote.
            *(f"argv[{n}]  {json.dumps(word, ensure_ascii=True)}"
              for n, word in enumerate(command.argv))]


# -- one run --------------------------------------------------------------------------------------


Runner = Callable[..., run.RunResult]


async def run_command(conn: sqlite3.Connection, request: RunRequest, *, key: bytes,
                      data_dir: Path, session_id, folder: Folder | None,
                      environ: Mapping[str, str], asker: Asker, busy: bool = False,
                      plan_mode: bool = False, recheck: Callable[[Root], Root] | None = None,
                      runner: Runner = run.run_bounded, guard: Guard | None = None
                      ) -> RunOutcome:
    """One run, from its words to its rows (see the module docstring). `environ` is the
    environment the conversation had at start (its PATH is the one searched); `busy`, a plan
    or a loop is in course; `plan_mode`, nothing may run; `recheck`, `check_root` on the
    folder's path again; `guard`, the loop's memory of the runs the person rejected (one
    is never asked again). An error the harness did not foresee never ends the conversation."""
    session = str(session_id)
    argv = tuple(request.argv)
    try:
        return await _run_command(conn, request, argv, key=key, data_dir=data_dir,
                                  session=session, folder=folder, environ=environ, asker=asker,
                                  busy=busy, plan_mode=plan_mode, recheck=recheck,
                                  runner=runner, guard=guard)
    except Exception as exc:  # noqa: BLE001 - recorded, never re-raised into the conversation
        detail = f"an unexpected error ({type(exc).__name__}); nothing was run"
        try:
            call_id = record_run(conn, key, session_id=session, source=request.source,
                                 code="run_failed", state="refused", argv=_bounded(argv),
                                 link=request.link)
        except Exception:  # noqa: BLE001 - the database itself failed: say so, no row
            call_id = ""
        return RunOutcome("refused", "run_failed", detail, call_id, argv)


def _bounded(argv: tuple[str, ...]) -> tuple[str, ...]:
    """What a refused argv is hashed as: any text, as long as it is bounded and encodable."""
    return tuple(word.encode("utf-8", "replace").decode("utf-8")[: run.ARG_MAX_CHARS]
                 for word in argv[: run.ARGV_MAX_ITEMS] if isinstance(word, str))


async def _run_command(conn, request: RunRequest, argv: tuple[str, ...], *, key: bytes,
                       data_dir: Path, session: str, folder: Folder | None,
                       environ: Mapping[str, str], asker: Asker, busy: bool, plan_mode: bool,
                       recheck: Callable[[Root], Root] | None, runner: Runner,
                       guard: Guard | None = None) -> RunOutcome:
    recovered = recover_runs(conn, data_dir)
    if recovered:
        asker.say(f"run: {recovered} earlier run(s) were cut when a harness stopped: marked "
                  "uncertain, never run again; what they did is not known")
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    def refuse(code: str, detail: str, command: run.Command | None = None,
               **granted) -> RunOutcome:
        call_id = record_run(conn, key, session_id=session, source=request.source, code=code,
                             state="refused", argv=_bounded(argv), command=command,
                             cwd=request.cwd, timeout_s=request.timeout_s, duration_ms=took(),
                             link=request.link, **granted)
        return RunOutcome("refused", code, detail, call_id, argv, command)

    if plan_mode:
        return refuse("plan_mode", "plan mode runs nothing; ask without /plan to run commands")
    if request.source == "model" and (
            never_read_words(argv) or (request.cwd and names_never_read(request.cwd))):
        # ALTA-1 a: before any box, before the folder is even looked at. Typed by the person
        # (`source` person) it runs, and its box says so (`names:`).
        return refuse(NEVER_READ_CODE, NEVER_READ_DETAIL)
    if busy:
        return refuse("workspace_busy", "a plan or a loop is in course")
    with run.one_at_a_time() as free:
        if not free:
            return refuse("workspace_busy", "another command is running")
    if folder is None:
        return refuse("no_workspace", "no work folder is set; /workspace PATH sets one")
    try:
        root = _checked_root(folder, recheck)
        command = run.prepare(root, list(argv), cwd=request.cwd, timeout_s=request.timeout_s,
                              environ=environ)
    except run.RunRefused as refused:
        return refuse(refused.code, refused.detail)
    written = written_here(conn, key, session, command.program.inside)
    if guard is not None and guard.blocks(command):
        # Not asked: the person rejected this same command in this loop. Its row says it was
        # never asked (`not_asked`) and nothing ran.
        call_id = record_run(conn, key, session_id=session, source=request.source, code=run.OK,
                             state="not_approved", argv=argv, command=command,
                             written_here=written, duration_ms=took(), link=request.link)
        return RunOutcome("not_approved", ALREADY_REJECTED, "the person rejected this same "
                          "command in this loop; it is not asked again", call_id, argv, command)
    hashed = folder_hmac(key, root)
    approval_hash = run.command_hash(command, session=session, source=request.source,
                                     folder=hashed, nonce=run.box_nonce())
    # permission-modes (owner decision of 2026-12-09): in `auto`, a command of the model runs
    # without a box only when the read-only list or a pattern the person allowed lets it AND
    # no always-ask check fires (`_auto_rule`). A convenience, never a control.
    danger: str | None = None
    rule: str | None = None
    if permission.runs_unasked(asker.permission) and request.source == "model":
        rule, danger = _auto_rule(conn, key, session, command, root, data_dir, hashed)
    unasked = rule is not None and danger is None
    pattern = allowances.suggest(argv)
    if unasked:
        state, means = "granted", None
        asker.say(f"auto: running without a box ({rule}): "
                  f"{terminal_safe(run.shown_argv(argv))[:200]}; {permission.NOT_A_CONTROL}")
    else:
        asked = asker.clock()
        expires = (asked + timedelta(seconds=asker.ttl_s)).astimezone(UTC).isoformat()
        paths = file_paths(command, root)
        header = header_lines(command, request, folder=hashed, approval_hash=approval_hash,
                              expires=expires, written=written,
                              files=[position for position, _ in paths],
                              written_words=[position for position, relative in paths
                                             if written_here(conn, key, session, relative)])
        if danger is not None:
            header.head.insert(1, f"  auto:     asked although the permission mode is auto: "
                                  f"{danger}")
        elif permission.runs_unasked(asker.permission) and request.source == "model":
            header.head.insert(1, "  auto:     asked: not on the read-only list, and no "
                                  "pattern you allowed matches it")
        state, means = ask(asker, header, content_rows(command, where=str(root.path)),
                           approval_hash, asked,
                           button_question=always_question(pattern), always=f'"{pattern}"')
        if state == "always":
            state = "granted"
            if allowances.add(data_dir, hashed, pattern):
                asker.say(f'permissions: "{terminal_safe(pattern)}" is allowed from now on in '
                          "this work folder: in auto mode it runs without a box unless an "
                          "always-ask check fires; /permissions forget removes it")
    if state == "rejected" and guard is not None:
        guard.reject(command)
    if state != "granted":
        call_id = record_run(conn, key, session_id=session, source=request.source, code=run.OK,
                             state="not_approved", argv=argv, approval=state, means=means,
                             approval_hash=approval_hash, command=command,
                             written_here=written, duration_ms=took(), link=request.link)
        return RunOutcome("not_approved", state, "nothing was run", call_id, argv, command)
    granted = {"approval": "granted", "means": means, "approval_hash": approval_hash,
               "written_here": written}
    with run.one_at_a_time() as free:
        if not free:
            return refuse("workspace_busy", "another command started while this box was open",
                          command, **granted)
        try:
            _checked_root(folder, recheck, same=root)
            run.recheck(root, command)
        except run.RunRefused as refused:
            return refuse(refused.code, refused.detail, command, **granted)
        # Said before the start: "starting", never "running", since the start can still
        # fail (outcome-always-visible); what became of it is the outcome line after it.
        how = "auto (no box)" if unasked else "approved"
        asker.say(f"run: {how}; starting {terminal_safe(run.shown_argv(argv))[:200]} in "
                  f"{terminal_safe(command.cwd_relative)}, {command.timeout_s} s at most "
                  "(Ctrl+C stops it and ends its process group)")
        call_id = new_call_id()
        lock = call_lock(data_dir, call_id)
        lock.acquire()
        try:
            record_run(conn, key, session_id=session, source=request.source, code="uncertain",
                       state="running", argv=argv, command=command, call_id=call_id,
                       duration_ms=took(), link=request.link, **granted)
            if unasked:
                record_unasked(conn, call_id, session=session, mode=asker.permission,
                               tool="run")
            return await _execute(conn, call_id, command, argv, runner, took)
        finally:
            lock.release()
            forget_lock(data_dir, call_id)


ALWAYS_QUESTION = ('Approve runs this one command now, exactly as shown; Always allow also '
                   'lets {pattern} run without a box in auto mode, in this work folder; '
                   'Reject runs nothing.')


def always_question(pattern: str) -> str:
    """The Run box's question with its third choice (permission-modes), one short line more
    for a pattern that runs code of the folder."""
    question = ALWAYS_QUESTION.format(pattern=f'"{pattern}"')
    if allowances.runner_like(pattern):
        question += f" Note: {allowances.RUNNER_NOTE}."
    return question


SCRIPT_INTERPRETERS = frozenset({"python", "py", "node", "ruby", "perl", "bash", "sh", "zsh",
                                 "pwsh", "powershell", "deno", "bun", "php", "lua", "rscript"})


def _auto_rule(conn, key: bytes, session: str, command: run.Command, root: Root,
               data_dir: Path, folder: str) -> tuple[str | None, str | None]:
    """(what lets this command run without a box, why it asks anyway): the read-only list or
    a pattern of this folder the person allowed; the always-ask layer (`run_danger`, the
    program or the script of an interpreter being a file the agent wrote in this session)."""
    argv = tuple(command.argv)
    real = command.program.real.name
    danger = permission.run_danger(argv, cwd_relative=command.cwd_relative, real=real)
    if danger is None and command.program.inside is not None and written_here(
            conn, key, session, command.program.inside):
        danger = "the program is a file the agent wrote in this session"
    if danger is None and permission.program_name(real) in SCRIPT_INTERPRETERS:
        # The script is the first word after the options (`python -X dev evil.py`: a word
        # after an option may be its value, so every word up to the first file counts).
        first = next((n for n, word in enumerate(argv[1:], start=1)
                      if not word.startswith("-")), None)
        files = dict(file_paths(command, root))
        module = any(word.startswith("-m") and not word.startswith("--")
                     for word in argv[1:first])  # `python -m pytest tests/x.py`: no script
        script = None if module else next(
            (files[n] for n in sorted(files) if first is not None and n >= first), None)
        if script is not None and written_here(conn, key, session, script):
            danger = "an interpreter given a script the agent wrote in this session"
    if permission.read_only(argv, real=real):
        return "read-only command", danger
    allowed = allowances.match(data_dir, folder, argv)
    if allowed is not None:
        return f'you allowed "{allowed}"', danger
    return None, danger


def _checked_root(folder: Folder, recheck: Callable[[Root], Root] | None,
                  same: Root | None = None) -> Root:
    """The folder is still the one chosen (and `check_root` still accepts it)."""
    root = folder.root
    if folder.suspended:
        raise run.RunRefused("workspace_changed", "the work folder was replaced since it was "
                             "chosen; choose it again with /workspace PATH")
    try:
        check_root_unchanged(root)
        if recheck is not None:
            again = recheck(root)
            if (again.path, again.device, again.inode) != (root.path, root.device, root.inode):
                raise WorkspaceRefused("workspace_changed", "the work folder is not the one "
                                       "chosen")
    except WorkspaceRefused as refused:
        folder.suspended = True
        raise run.RunRefused("workspace_changed", refused.detail) from None
    if same is not None and same != root:
        raise run.RunRefused("workspace_changed", "the work folder changed")
    return root


async def _execute(conn, call_id: str, command: run.Command, argv: tuple[str, ...],
                   runner: Runner, took: Callable[[], int]) -> RunOutcome:
    """Run an approved command in a worker thread and close its rows. Once the start was
    asked, an error that leaves here is `uncertain`: the program may have run."""
    from harness.mcp.plan_flow import run_in_thread

    try:
        result = await run_in_thread(functools.partial(runner, command))
    except run.RunRefused as refused:  # start_failed: nothing ran
        finish_run(conn, call_id, code=refused.code, state="refused", duration_ms=took())
        return RunOutcome("refused", refused.code, refused.detail, call_id, argv, command)
    except Exception as exc:  # noqa: BLE001 - it may have started
        detail = (f"an error once the start was asked ({type(exc).__name__}): the command may "
                  "or may not have run")
        try:
            finish_run(conn, call_id, code="uncertain", state="uncertain", duration_ms=took())
        except Exception:  # noqa: BLE001 - its row stays running: the next run recovers it
            pass
        return RunOutcome("uncertain", "uncertain", detail, call_id, argv, command)
    shown = run.render(result)
    code = run.OK if result.stop == "exit" else result.stop
    try:
        finish_run(conn, call_id, code=code, state="completed", duration_ms=took(),
                   result=result, redactions=shown.redactions)
    except Exception as exc:  # noqa: BLE001 - it ran: never say it did not
        return RunOutcome("uncertain", "uncertain", f"it ran, but its audit could not be "
                          f"closed ({type(exc).__name__})", call_id, argv, command, result,
                          shown)
    return RunOutcome("completed", code, run.status_line(command, result), call_id, argv,
                      command, result, shown)


def outcome_line(outcome: RunOutcome) -> Outcome:
    """What the harness says of one run, in one line: never output text. It is said after
    the output (outcome-always-visible), so no output, however long, comes after it. A run
    stopped by its timeout or Ctrl+C, or one that may have left something running, did part
    of its work at most: uncertain, and the line says what to check."""
    words = terminal_safe(run.shown_argv(outcome.argv))[:200] or "-"
    if outcome.status == "completed":
        result = outcome.result
        if result is not None and (result.stop != "exit" or not result.tree_ended):
            return Outcome(f"ran: {words}: {outcome.detail}; it may have done only part of its "
                           "work: check the folder; its output is above (foreign text)",
                           UNCERTAIN)
        return Outcome(f"ran: {words}: {outcome.detail}; its output is above (foreign text)",
                       DONE)
    if outcome.status == "not_approved":
        return Outcome(f"not run: {words}: {outcome.code}; nothing was run", NOT_DONE)
    if outcome.status == "uncertain":
        return Outcome(f"uncertain: {words}: {outcome.detail}; it is never run again on its "
                       "own; check the folder", UNCERTAIN)
    return Outcome(f"refused: run: {outcome.code}: {outcome.detail}; nothing was run", NOT_DONE)
