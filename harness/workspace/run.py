"""One command in the work folder: what it is, and its bounded run (code-run design D1-D7).

The command model, in order:

- **argv, never a shell string** (D1): a list of 1 to `ARGV_MAX_ITEMS` words, each printable
  NFC text with no control, invisible or bidirectional character. A word that is exactly a
  shell operator (`|`, `>`, `&&`, `;`...) is refused, so that nobody believes there is a
  pipe: the harness starts the program directly and passes every word literally (`*`, `$HOME`
  and `a|b` reach it as written).
- **the program** (D2): a bare name is looked up by hand (`find_on_path`, never
  `shutil.which`, which on Windows tries the current directory first and reads the live
  PATHEXT) in the absolute entries of the PATH the conversation had when it started, with the
  PATHEXT it had then; a word with a separator is a path, relative to the working directory.
  The absolute path found is what is shown, hashed and started, and its identity (device,
  inode, size, mtime, ctime) is checked again just before the start. Shells, elevation and
  batch files (`.bat`, `.cmd`, which Windows hands to `cmd.exe`) are refused by name: a
  convenience against a shell string by another door, not a control (any program can start
  one, and a renamed copy is not seen).
- **the working directory** (D3): the work folder, or a folder inside it named as a relative
  path, confined like a read (`paths.check_relative`, `locate`, the deny rules): never a link,
  never outside.
- **the environment** (D4): only `ENV_NAMES`, copied from the conversation's environment at
  start, plus `FIXED_ENV`. No token, proxy, `HARNESS_*`, `VIRTUAL_ENV` or `PYTHONPATH`.

The run (D5-D7): started with the MCP SDK's helper in a kill scope of its own (a new process
group on POSIX, a Job Object on Windows; no branch by platform here), stdin closed at once,
both streams read while it runs and kept as a head and a tail within caps, the rest counted.
At the timeout, at a stop (Ctrl+C) or once the program has exited, its process group is
ended (`mcp.client._end_tree`: SIGTERM, 2 s, SIGKILL to the group; the job on Windows); a
program that left the group (`setsid`, a double fork) is not tracked. There is no sandbox: the
program runs with the person's account and can read, change and delete what the person can,
use the network and start programs outside the group.
"""

from __future__ import annotations

import codecs
import contextlib
import hashlib
import json
import locale
import re
import os
import secrets
import stat
import threading
import time
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import PIPE  # a constant only: the process is started by the SDK's helper

import anyio
from mcp.client.stdio import _close_pipe, _create_platform_compatible_process

from harness.core.errors import HarnessError
from harness.mcp.client import BASE_ENV_NAMES, StopSignal, _end_tree
from harness.memory.paths import is_within
from harness.skills.approvals import is_invisible
from harness.text.redaction import _PEM_BEGIN, _PEM_END, private_key_spans, redact
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.lookup import find_on_path  # noqa: F401 - also `run.find_on_path`
from harness.workspace.paths import (
    LINE_SEPARATORS,
    Root,
    check_relative,
    check_root_unchanged,
    locate,
)
from harness.workspace.render import prefixed, shown_line
from harness.workspace.rules import name_refusal

# -- limits ---------------------------------------------------------------------------------------

ARGV_MAX_ITEMS = 64
ARG_MAX_CHARS = 1024
ARGV_MAX_BYTES = 8 * 1024
TIMEOUT_DEFAULT_S = 120
TIMEOUT_MAX_S = 600
# Per stream: the first and the last bytes read are kept, the rest is read and counted only.
STREAM_HEAD_BYTES = 2 * 1024
STREAM_TAIL_BYTES = 6 * 1024
# Per stream, of the lines kept: at most this many are shown, the first and the last ones.
STREAM_MAX_LINES = 120
STREAM_HEAD_LINES = 30
LINE_MAX_CHARS = 400
# Every shown line is cut and made visible, so the whole rendering stays under this bound.
SHOWN_MAX_BYTES = 2 * (STREAM_HEAD_BYTES + STREAM_TAIL_BYTES) * 6 + 4096
POLL_S = 0.02
DRAIN_AFTER_EXIT_S = 1.0
# `_end_tree` takes at most its TREE_END_S (4 s); with the drain and slack, a run ends within
# its timeout plus this (the tests measure it).
TREE_END_BOUND_S = 6.0

# -- the closed codes (migration 018 lists exactly RUN_RESULT_CODES) ------------------------------

OK = "ok"
RUN_CODES = (
    "no_workspace",  # no work folder is set
    "workspace_changed",  # the work folder was replaced since it was chosen
    "workspace_busy",  # a plan, a loop or another command is in course
    "argv_empty",
    "argv_too_long",
    "argv_invalid_character",
    "shell_syntax",  # a word is a shell operator: there is no shell
    "timeout_invalid",
    "cwd_invalid",
    "cwd_outside",
    "cwd_not_found",
    "command_not_found",
    "not_executable",
    "program_refused",  # a shell, an elevation, an escape from the group, a batch file
    "executable_changed",  # the program or its folder changed between the box and the start
    "plan_mode",  # plan mode never runs anything
    "run_limit",  # the loop already ran its most commands
    "denied_name_in_argv",  # a model's command names a file the harness never reads
    "start_failed",
    "run_failed",  # an error the harness did not foresee, before the start
)
STOP_CODES = ("timeout", "interrupted")
RUN_RESULT_CODES = (OK, *RUN_CODES, *STOP_CODES, "uncertain")
# Decided from the words alone: audited as a denied call (`argument_invalid`).
ARGUMENT_CODES = frozenset({"argv_empty", "argv_too_long", "argv_invalid_character",
                            "shell_syntax", "timeout_invalid", "denied_name_in_argv"})

# `find`'s own terminator: after one of these, a lone `;` is a word `find` reads, not a shell
# operator (there is no shell to read it); one `;` per action.
FIND_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
SHELL_OPERATORS = frozenset({"|", "||", "&", "&&", ";", ";;", ">", ">>", "<", "<<", "<<<",
                             "2>", "2>>", "2>&1", ">&", "&>", "|&", "(", ")", "`"})
# Compared with the name's casefold, without `.exe`: of the path found and of what it resolves to.
# A convenience, not a control (review of #63, finding 9): a program can start a shell or
# leave the group by itself, and a renamed copy of `sh` is not seen. Only the names with a
# clear reason: a shell turns its argument back into a shell string (what D1 rules out), and
# an elevation asks a password on a stdin that is closed, or runs as another account.
REFUSED_PROGRAMS = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "cmd", "powershell", "pwsh",
    "sudo", "doas", "su", "runas",
})
REFUSED_SUFFIXES = (".bat", ".cmd")

# Copied when present, on every platform (a name a platform does not use is simply absent):
# the MCP servers' base list (the system directories, the home, the temporary folder) and the
# locale. PATH is replaced by its absolute entries; TERM by FIXED_ENV's.
ENV_NAMES = tuple(dict.fromkeys((*BASE_ENV_NAMES, "LANG", "LC_ALL", "LC_CTYPE")))
# Set by the harness: no terminal (TERM, NO_COLOR), no credential prompt (GIT_TERMINAL_PROMPT),
# and no Python bytecode cache written: its key is the source's mtime in whole seconds and its
# size, so an edit of the same size within the same second as a run (`a - b` -> `a + b`) would
# be hidden by the stale `.pyc` (found by the demo, 2026-11-29); pytest honours it too. And
# UTF-8 for a Python program's stdin, stdout and stderr only: on Windows its pipes otherwise
# take the ANSI code page (cp1252), so a program that prints a character outside it dies under
# `/run` while it works in a console (Windows run 14); the harness reads the output as UTF-8.
# With the `backslashreplace` error handler (owner decision, second review of #80): plain
# `utf-8` makes the handler `strict`, and in a C/POSIX locale (an IDE, cron, Docker) a program
# printing a file name that is not UTF-8 went from exit 0 to UnicodeEncodeError; with it such
# a character is written as a visible `\udcff` escape. Not PYTHONUTF8 (owner decision after the
# first review of #80): that one also changes how the program reads and writes files. Every
# Python the command starts inherits it.
FIXED_ENV = {"TERM": "dumb", "NO_COLOR": "1", "GIT_TERMINAL_PROMPT": "0",
             "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8:backslashreplace"}

HASH_DOMAIN = b"ai-harness/workspace-run/v1\n"


class RunRefused(HarnessError):
    """A controlled refusal of a command. `detail` is written by the harness."""

    def __init__(self, code: str, detail: str = "") -> None:
        assert code in RUN_CODES, code
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# -- argv (D1) ------------------------------------------------------------------------------------


def check_argv(argv: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """The words of a command, or `RunRefused` with the first rule broken."""
    words = tuple(argv)
    if not words or words[0] == "":
        raise RunRefused("argv_empty", "a command needs a program to run")
    if len(words) > ARGV_MAX_ITEMS:
        raise RunRefused("argv_too_long", f"a command has at most {ARGV_MAX_ITEMS} words")
    total = 0
    action_open = False  # a `find` action waits for its `;`
    for word in words:
        if not isinstance(word, str):
            raise RunRefused("argv_invalid_character", "every word of a command is text")
        if len(word) > ARG_MAX_CHARS:
            raise RunRefused("argv_too_long", f"a word is at most {ARG_MAX_CHARS} characters")
        try:
            total += len(word.encode("utf-8")) + 1
        except UnicodeEncodeError:
            raise RunRefused("argv_invalid_character", "a word is not valid text") from None
        if any(is_invisible(c) or c in LINE_SEPARATORS or c in "\n\x00" for c in word):
            raise RunRefused("argv_invalid_character",
                             "a word holds a control, invisible or bidirectional character")
        if any(_odd_space(c) for c in word):
            raise RunRefused("argv_invalid_character", "a word holds a space other than "
                             "U+0020 (it would look like two words)")
        if unicodedata.normalize("NFC", word) != word:
            raise RunRefused("argv_invalid_character", "a word is not in Unicode NFC form")
        if word in FIND_ACTIONS:
            action_open = True
        elif word == ";" and action_open:
            action_open = False
            continue
        if word in SHELL_OPERATORS:
            raise RunRefused("shell_syntax", f"{word!r} is a shell operator and the harness "
                             "runs no shell: no pipe, redirection or chaining; run one program")
    if total > ARGV_MAX_BYTES:
        raise RunRefused("argv_too_long", f"a command is at most {ARGV_MAX_BYTES} bytes")
    return words


def _odd_space(c: str) -> bool:
    """A blank that is not U+0020: a Unicode space separator or the braille blank."""
    return c != " " and (unicodedata.category(c) == "Zs" or c == "\u2800")


def check_timeout(timeout_s: int) -> int:
    if not isinstance(timeout_s, int) or isinstance(timeout_s, bool) or \
            not 1 <= timeout_s <= TIMEOUT_MAX_S:
        raise RunRefused("timeout_invalid", f"the timeout is 1 to {TIMEOUT_MAX_S} seconds")
    return timeout_s


# -- the environment (D4) -------------------------------------------------------------------------


def pinned_path(value: str | None) -> str:
    """The absolute entries of a PATH, in order: a relative one (`.`, `bin`) would be looked
    up from wherever the harness itself was started."""
    if not value:
        return ""
    entries = [entry for entry in value.split(os.pathsep) if entry and Path(entry).is_absolute()]
    return os.pathsep.join(dict.fromkeys(entries))


def command_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The allow-listed names present in `environ`, PATH pinned, plus `FIXED_ENV`."""
    env: dict[str, str] = {}
    for name in ENV_NAMES:
        value = environ.get(name)
        if value is None or value.startswith("()") or "\x00" in value:
            continue  # never a shell function
        if name == "PATH":
            value = pinned_path(value)
            if not value:
                continue
        env[name] = value
    env.update(FIXED_ENV)
    return env


# -- the program (D2) -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Program:
    found: Path  # absolute, as found: what is started (a venv's `python` must stay a link)
    real: Path  # what it resolves to, shown when it differs
    # st_dev, st_ino, st_size, st_mtime_ns, st_ctime_ns (following links). On POSIX the ctime
    # changes with any write or `utime`; on Windows st_ctime is the creation time, so a rewrite
    # in place that restores the mtime is seen there only by its size (known debt 20).
    identity: tuple[int, int, int, int, int]
    inside: str | None  # its path relative to the work folder, when it is a file of it


def _stem(name: str) -> str:
    name = name.casefold()
    return name[:-4] if name.endswith(".exe") else name


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)




def resolve_program(word: str, *, search_path: str, cwd: Path, root: Root,
                    pathext: str = "") -> Program:
    """The program a command's first word names (see the module docstring)."""
    if "/" in word or "\\" in word:
        candidate = Path(word)
        found = Path(os.path.normpath(candidate if candidate.is_absolute() else cwd / word))
    else:
        entries = tuple(entry for entry in search_path.split(os.pathsep) if entry)
        hit = find_on_path(word, entries=entries, pathext=pathext)
        if hit is None:
            raise RunRefused("command_not_found", "the program is not on the PATH the harness "
                             "had at start (only its absolute entries are searched)")
        found = Path(os.path.abspath(hit))
    try:
        info = os.stat(found)
        real = found.resolve(strict=True)
    except OSError:
        raise RunRefused("command_not_found", "no such program") from None
    if not stat.S_ISREG(info.st_mode) or not os.access(found, os.X_OK):
        raise RunRefused("not_executable", "the path is not an executable file")
    for name in (found.name, real.name):
        if name.casefold().endswith(REFUSED_SUFFIXES):
            raise RunRefused("program_refused", "a batch file runs through cmd.exe, a shell; "
                             "the harness runs no shell")
        if _stem(name) in REFUSED_PROGRAMS:
            raise RunRefused("program_refused", f"{_stem(name)!r} is a shell or an elevation; "
                             "run the program itself (this list of names is a convenience, not "
                             "a control)")
    inside = None
    for path in (real, found):
        if is_within(path, root.path):
            inside = path.relative_to(root.path).as_posix()
            break
    return Program(found, real, _identity(info), inside)


# -- the working directory (D3) -------------------------------------------------------------------

_CWD_OUTSIDE = frozenset({"absolute", "dot_component", "link", "outside_root"})


def locate_cwd(root: Root, relative: str | None) -> tuple[Path, str]:
    """The working directory and its relative form (`.` for the folder itself)."""
    try:
        check_root_unchanged(root)
        if relative in (None, "", "."):
            return root.path, "."
        parts = check_relative(relative)
        if name_refusal(parts) is not None:
            raise RunRefused("cwd_invalid", "this folder is never a working directory (.git, "
                             "credentials)")
        located = locate(root, parts)
    except WorkspaceRefused as refused:
        if refused.code == "workspace_changed":
            raise RunRefused("workspace_changed", refused.detail) from None
        if refused.code in _CWD_OUTSIDE:
            raise RunRefused("cwd_outside", "the working directory is a folder inside the work "
                             "folder, named relative to it, never a link") from None
        if refused.code == "not_found":
            raise RunRefused("cwd_not_found", "no such folder in the work folder") from None
        raise RunRefused("cwd_invalid", f"{refused.code}: {refused.detail}") from None
    if not stat.S_ISDIR(located.info.st_mode):
        raise RunRefused("cwd_invalid", "the working directory is not a folder")
    try:
        real = located.path.resolve(strict=True)
    except OSError:
        raise RunRefused("cwd_not_found", "the folder is gone") from None
    if not is_within(real, root.path):
        raise RunRefused("cwd_outside", "the working directory resolves outside the work folder")
    return located.path, located.relative


# -- the command ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Command:
    argv: tuple[str, ...]  # as given; argv[0] is replaced by `program.found` at the start
    program: Program
    cwd: Path
    cwd_relative: str
    cwd_identity: tuple[int, int]
    env: dict[str, str] = field(repr=False)
    timeout_s: int = TIMEOUT_DEFAULT_S


def prepare(root: Root, argv: list[str], *, cwd: str | None, timeout_s: int,
            environ: Mapping[str, str]) -> Command:
    """Check a command and find its program; nothing is started. Raises `RunRefused`."""
    words = check_argv(argv)
    check_timeout(timeout_s)
    directory, relative = locate_cwd(root, cwd)
    env = command_env(environ)
    program = resolve_program(words[0], search_path=env.get("PATH", ""), cwd=directory,
                              root=root, pathext=env.get("PATHEXT", ""))
    info = os.stat(directory)
    return Command(words, program, directory, relative, (info.st_dev, info.st_ino), env,
                   timeout_s)


def recheck(root: Root, command: Command) -> None:
    """Just before the start: the folder, the working directory and the program are still
    the ones shown in the box. Raises `RunRefused`."""
    directory, _ = locate_cwd(root, command.cwd_relative)
    try:
        here = os.stat(directory)
        program = os.stat(command.program.found)
        real = command.program.found.resolve(strict=True)
    except OSError:
        raise RunRefused("executable_changed", "the program or the folder is gone") from None
    if (here.st_dev, here.st_ino) != command.cwd_identity:
        raise RunRefused("executable_changed", "the working directory was replaced")
    if _identity(program) != command.program.identity or real != command.program.real:
        raise RunRefused("executable_changed", "the program changed since it was shown")


def canonical(command: Command) -> bytes:
    """What the approval binds, as canonical JSON (env values as their SHA-256)."""
    value = {
        "argv": list(command.argv),
        "program": str(command.program.found),
        "real": str(command.program.real),
        "identity": list(command.program.identity),
        "cwd": command.cwd_relative,
        "env": {name: hashlib.sha256(v.encode("utf-8", "surrogatepass")).hexdigest()
                for name, v in sorted(command.env.items())},
        "timeout_s": command.timeout_s,
        "caps": [STREAM_HEAD_BYTES, STREAM_TAIL_BYTES, STREAM_MAX_LINES],
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def box_nonce() -> str:
    """A value of one box: the same command asked twice gets two hashes, so the code of one
    box never approves another (review of #63, finding 8)."""
    return secrets.token_hex(16)


def command_hash(command: Command, *, session: str, source: str, folder: str,
                 nonce: str) -> str:
    data = json.dumps({"session": session, "source": source, "folder": folder,
                       "nonce": nonce},
                      sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    return hashlib.sha256(HASH_DOMAIN + data + canonical(command)).hexdigest()


def shown_argv(argv: tuple[str, ...] | list[str]) -> str:
    """The words on one line, a word with a blank or a quote between double quotes. For
    reading only: the words are passed as a list, never re-split."""
    shown = []
    for word in argv:
        safe = "".join(f"<U+{ord(c):04X}>" if is_invisible(c) or c == "\n" or _odd_space(c)
                       else c for c in word)
        shown.append(f'"{safe}"' if (not safe or any(c in safe for c in ' "\'\t')) else safe)
    return " ".join(shown)


# -- one command at a time (D6) -------------------------------------------------------------------

_RUNNING = threading.Lock()


@contextlib.contextmanager
def one_at_a_time() -> Iterator[bool]:
    """True while this caller holds the one run of this process; False if another holds it."""
    taken = _RUNNING.acquire(blocking=False)
    try:
        yield taken
    finally:
        if taken:
            _RUNNING.release()


# -- the run (D5, D6) -----------------------------------------------------------------------------


class Capture:
    """One stream: its first and last bytes, and how much there was."""

    def __init__(self, head_max: int = STREAM_HEAD_BYTES,
                 tail_max: int = STREAM_TAIL_BYTES) -> None:
        self.head_max, self.tail_max = head_max, tail_max
        self.head = bytearray()
        self.tail = bytearray()
        self.total = 0
        self.lines = 0

    def feed(self, chunk: bytes) -> None:
        self.total += len(chunk)
        self.lines += chunk.count(b"\n")
        room = self.head_max - len(self.head)
        if room > 0:
            self.head += chunk[:room]
            chunk = chunk[room:]
        if chunk:
            self.tail += chunk
            if len(self.tail) > self.tail_max:
                del self.tail[: len(self.tail) - self.tail_max]

    @property
    def dropped(self) -> int:
        return self.total - len(self.head) - len(self.tail)

    def text(self) -> str:
        """Everything kept, decoded (for tests and for a short output)."""
        return decode_output(bytes(self.head + self.tail))


def _is_utf8(raw: bytes) -> bool:
    """Valid UTF-8, allowing a character cut at either end (the head and tail bounds cut
    bytes, not characters)."""
    start = 0
    while start < min(3, len(raw)) and 0x80 <= raw[start] <= 0xBF:
        start += 1
    try:
        codecs.getincrementaldecoder("utf-8")().decode(raw[start:], final=False)
    except UnicodeDecodeError:
        return False
    return True


def _legacy_encodings() -> list[str]:
    """The code pages a program may write in when it does not write UTF-8, those this Python
    has (a capability check, not the platform's name): the console's OEM one (`oem`, what
    Windows console programs write to a pipe), the locale's, then the ANSI one (`mbcs`)."""
    found = []
    for name in ("oem", locale.getpreferredencoding(False), "mbcs"):
        try:
            canonical = codecs.lookup(name).name
        except LookupError:
            continue
        if canonical not in found and canonical != "utf-8":
            found.append(canonical)
    return found


def decode_output(raw: bytes) -> str:
    """A child's output as text: UTF-8 when it is UTF-8; else the first legacy code page that
    decodes it all (so the accents of Windows PowerShell's messages are not replacement
    characters);
    else UTF-8 with the bad bytes shown as escapes. Never raises."""
    if _is_utf8(raw):
        return raw.decode("utf-8", errors="replace")
    for name in _legacy_encodings():
        try:
            return raw.decode(name)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="backslashreplace")


@dataclass(frozen=True)
class RunResult:
    exit_code: int | None  # None: stopped before it exited
    stop: str  # exit, timeout, interrupted
    duration_ms: int
    stdout: Capture
    stderr: Capture
    tree_ended: bool  # the whole kill scope was seen to end


def run_bounded(command: Command, *, stop: StopSignal) -> RunResult:
    """Run an approved command to its end, its timeout or the stop. Blocking: the
    conversation calls it in a worker thread. Raises `RunRefused("start_failed")` when the
    program cannot be started (nothing ran)."""
    return anyio.run(_execute, command, stop, backend="asyncio")


async def _execute(command: Command, stop: StopSignal) -> RunResult:
    try:
        process = await _create_platform_compatible_process(
            command=str(command.program.found), args=list(command.argv[1:]),
            env=dict(command.env), errlog=PIPE, cwd=command.cwd)
    except OSError as error:
        raise RunRefused("start_failed", f"the program could not be started "
                         f"({type(error).__name__})") from None
    started = time.monotonic()
    out, err = Capture(), Capture()
    finished = {"out": anyio.Event(), "err": anyio.Event()}

    async def drain(stream, capture: Capture, done: anyio.Event) -> None:
        try:
            if stream is None:
                return
            while True:
                capture.feed(await stream.receive())
        except (OSError, anyio.EndOfStream, anyio.ClosedResourceError,
                anyio.BrokenResourceError):
            pass
        finally:
            done.set()

    reason, exit_code, duration = "exit", None, 0
    try:
        await _close_pipe(process.stdin)  # end of input at once: nothing is ever typed into it
        async with anyio.create_task_group() as group:
            group.start_soon(drain, process.stdout, out, finished["out"])
            group.start_soon(drain, getattr(process, "stderr", None), err, finished["err"])
            deadline = started + command.timeout_s
            while process.returncode is None:
                if stop.is_set():
                    reason = "interrupted"
                    break
                if time.monotonic() >= deadline:
                    reason = "timeout"
                    break
                await anyio.sleep(POLL_S)
            exit_code = process.returncode if reason == "exit" else None
            duration = int((time.monotonic() - started) * 1000)
            if reason == "exit":
                with anyio.move_on_after(DRAIN_AFTER_EXIT_S):
                    await finished["out"].wait()
                    await finished["err"].wait()
            group.cancel_scope.cancel()
    finally:
        with anyio.CancelScope(shield=True):
            ended = await _end_tree(process)  # also what the program left in its group
            stderr = getattr(process, "stderr", None)
            if stderr is not None:
                with contextlib.suppress(Exception):
                    await stderr.aclose()
    return RunResult(exit_code, reason, duration, out, err, ended)


# -- what is shown and sent (D7) ------------------------------------------------------------------


@dataclass(frozen=True)
class Shown:
    text: str  # harness lines, and the output's lines after `| `
    redactions: int


def _kept_lines(capture: Capture) -> tuple[list[str], list[str], int, int]:
    """(head lines, tail lines, bytes not kept, credentials masked). Lines cut by the head
    or tail bound are dropped whole, so no part of a credential is shown without the rest."""
    head = decode_output(bytes(capture.head))
    tail = decode_output(bytes(capture.tail))
    if capture.dropped == 0:
        rows, count = _lines(head + tail)
        return rows, [], 0, count
    open_key = (any(end == len(head) for _, end in private_key_spans(head))
                or _begin_cut(head))
    tail, masked = _key_across_the_cut(tail, open_key)
    head = head[: head.rfind("\n") + 1] if "\n" in head else ""
    if not masked:
        tail = tail[tail.find("\n") + 1:] if "\n" in tail else ""
    (first, one), (last, two) = _lines(head), _lines(tail)
    return first, last, capture.dropped, one + two + masked


_KEY_BODY = re.compile(r"[A-Za-z0-9+/=]{16,}")
KEY_MASK = "[REDACTED:private-key]"
_BEGIN = "-----BEGIN "
_BEGIN_CUT = re.compile(r"-----BEGIN [A-Z0-9 -]*$")  # a header the bound left unfinished


def _begin_cut(head: str) -> bool:
    """Whether the head bound cut a BEGIN line of a private key (independent review of #63,
    BAJA-2): its last, partial line is a start of `-----BEGIN ` or of a whole header. Then
    `private_key_spans` finds no header in the head, and the body after the cut is a key's.
    Wider on purpose: a cut certificate header is treated as a key's too."""
    last = head[head.rfind("\n") + 1:] if "\n" in head else head
    last = last.strip()
    if not last:
        return False
    return _BEGIN.startswith(last) or bool(_BEGIN_CUT.match(last))


def _key_across_the_cut(tail: str, open_key: bool) -> tuple[str, int]:
    """The tail, with the end of a private key cut by the head/tail bound masked (review of
    #63, finding 3): `redact` sees the head and the tail apart, so a tail that holds an END
    line before any BEGIN is a key's body up to it, and so are the base64 lines it starts with
    when the head left a key open. The PEM key is the only pattern of `redact` that spans
    lines; a one-line credential cut at the bound is dropped with its partial line."""
    end = _PEM_END.search(tail)
    begin = _PEM_BEGIN.search(tail)
    if end is not None and (begin is None or end.start() < begin.start()):
        stop = tail.find("\n", end.end())
        return KEY_MASK + ("\n" + tail[stop + 1:] if stop >= 0 else ""), 1
    if open_key:
        lines = tail.split("\n")
        body = 1  # the first line is partial: masked with the rest of the body
        while body < len(lines) and _KEY_BODY.fullmatch(lines[body].strip()):
            body += 1
        return "\n".join([KEY_MASK, *lines[body:]]), 1
    return tail, 0


def _lines(text: str) -> tuple[list[str], int]:
    text = text.replace("\r\n", "\n")
    redacted = redact(text)  # across lines first: a private key spans several
    rows = redacted.text.split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    return rows, redacted.count


def _stream(name: str, capture: Capture) -> tuple[list[str], int]:
    head, tail, dropped, redactions = _kept_lines(capture)
    rows = head + tail
    cut_at = len(head) if dropped else None
    if len(rows) > STREAM_MAX_LINES:
        tail_lines = STREAM_MAX_LINES - STREAM_HEAD_LINES
        cut_at = STREAM_HEAD_LINES
        rows = rows[:STREAM_HEAD_LINES] + rows[-tail_lines:]
    shown = len(rows)
    out: list[str] = []
    for position, row in enumerate(rows):
        if position == cut_at:
            out.append(_marker(capture, shown))
        line, count = shown_line(row, LINE_MAX_CHARS, " [line cut]")
        redactions += count
        out.append(prefixed(line))
    if cut_at is not None and cut_at >= len(rows):
        out.append(_marker(capture, shown))
    head_line = f"{name}: {capture.total} bytes, {capture.lines} lines"
    if not capture.total:
        head_line = f"{name}: empty"
    return [head_line, *out], redactions


def _marker(capture: Capture, shown: int) -> str:
    return (f"[... {capture.dropped} bytes and {max(capture.lines - shown, 0)} lines not shown; "
            f"the first and the last lines are kept ...]")


def render(result: RunResult) -> Shown:
    """The output as foreign text: every line of it after `| `, made visible, redacted and
    cut; the harness's own lines (the stream headers, the cut markers) never start so."""
    lines: list[str] = []
    redactions = 0
    for name, capture in (("stdout", result.stdout), ("stderr", result.stderr)):
        rows, count = _stream(name, capture)
        lines += rows
        redactions += count
    return Shown("\n".join(lines), redactions)


def status_line(command: Command, result: RunResult) -> str:
    """One line of the harness about a finished run: never output text."""
    took = f"{result.duration_ms / 1000:.1f} s"
    tree = ("its process group was ended; a program that left the group is not tracked"
            if result.tree_ended else "WARNING: something it started may still be running")
    if result.stop == "timeout":
        return (f"stopped at its timeout of {command.timeout_s} s after {took}; {tree}")
    if result.stop == "interrupted":
        return f"interrupted (Ctrl+C) after {took}; {tree}"
    return f"exit {result.exit_code} in {took}; {tree}"
