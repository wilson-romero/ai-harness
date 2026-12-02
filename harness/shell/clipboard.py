"""Copying what the conversation shows out of it (shell-tui D7, revised 2026-11-30).

Only text the screen already shows is copied: rows the core cleaned and redacted before it
showed them, never the provider's raw text. It is an action of the person (`/copy`, or a
mouse selection released), so it asks no approval.

The conversation's one process outside `/run` is the system's clipboard tool, and only one
of `TOOLS`, each from where it belongs, with the search frozen when the screen starts
(`search_at_start`; independent review of #71, finding 1):

- `pbcopy` only as `/usr/bin/pbcopy` and `clip` only as `<SYSTEMROOT>\\System32\\clip.exe`
  (an absolute SYSTEMROOT of the start), so a tool foreign to the system never wins: on
  Windows `/usr/bin/pbcopy` is no absolute path, and macOS has no SYSTEMROOT.
- `wl-copy` and `xclip` by hand (`find_on_path`, never `shutil.which`, which on Windows tries
  the current directory first and reads the live PATHEXT) in the absolute entries of the PATH
  of the start, by their bare name only: no PATHEXT, so never a `.bat` or `.cmd`.
- Never a program inside the folder `chat` started in or the work folder, real path checked.

It runs without a shell (`_run`, private, which takes a table entry, never words or a
program, and finds the program itself with `locate`; review of #71 at 768af4e): the program
alone plus that tool's fixed arguments, the text on its standard input, standard output and
error to nowhere, a short timeout, and only the environment of `ENV_NAMES` taken at start
(finding 2). When no tool takes the text, it goes to an owner-only file under the data
directory and the line says where. Nothing here raises: a copy never stops the conversation.
"""

from __future__ import annotations

import os
import stat
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from harness.memory.paths import is_within
from harness.storage.private import FILE_MODE, private_dir
from harness.workspace.lookup import find_on_path  # no MCP SDK (test_mcp_structure.py)

TIMEOUT_S = 3.0
COPIES_DIR = "copies"
# The largest file a copy writes (finding LOW 3), in characters: well over a whole session of
# 1 MiB replies; what is over it is cut and the line says so.
FILE_MAX_CHARS = 8 * 1024 * 1024

USR_BIN = "usr-bin"  # /usr/bin/<name>
USR_BIN_DIR = "/usr/bin"
SYSTEM32 = "system32"  # <SYSTEMROOT>\System32\<name>.exe
# Where `clip` is looked for instead of the SYSTEMROOT of the start, when set: the test suite
# points it at an empty folder of its own, so no test reaches the real `clip.exe` while
# SYSTEMROOT stays in the environment, where Windows needs it to start any process (Windows
# run 15: without it every child died with WinError 10106). None: the SYSTEMROOT of the start.
SYSTEM_ROOT_DIR: str | None = None
ON_PATH = "path"  # the absolute entries of the PATH of the start, the bare name

# Taken from the environment of the start when present (a name a system does not use is
# absent): the locale, the home, and what each tool needs to reach its clipboard (the X or
# Wayland display; Windows' own folders for `clip`). No token, no HARNESS_*, no PYTHONPATH.
ENV_NAMES = ("HOME", "LANG", "LC_ALL", "LC_CTYPE", "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY",
             "XDG_RUNTIME_DIR", "SYSTEMROOT", "WINDIR")


@dataclass(frozen=True)
class Tool:
    name: str
    where: str = ON_PATH
    args: tuple[str, ...] = ()
    encoding: str = "utf-8"
    env: Mapping[str, str] = field(default_factory=dict)


# In this order. `pbcopy` reads its bytes by the locale, which a bare environment leaves as
# ASCII; `clip` takes UTF-16 with its byte order mark; `xclip` must be told the clipboard
# (its default is the primary selection).
TOOLS: tuple[Tool, ...] = (
    Tool("pbcopy", USR_BIN, env={"LC_CTYPE": "UTF-8"}),
    Tool("clip", SYSTEM32, encoding="utf-16"),
    Tool("wl-copy"),
    Tool("xclip", args=("-selection", "clipboard")),
)


@dataclass(frozen=True)
class Search:
    """What the lookup and the run may use, taken once when the screen starts."""

    entries: tuple[str, ...] = ()  # the absolute entries of PATH
    # where `pbcopy` may be: /usr/bin (the test suite points it at an empty folder of its own)
    usr_bin: str = field(default_factory=lambda: USR_BIN_DIR)
    system_root: str = ""  # SYSTEMROOT, when absolute
    refused: tuple[Path, ...] = ()  # the folder `chat` started in, resolved
    env: Mapping[str, str] = field(default_factory=dict)  # ENV_NAMES and the absolute PATH


def search_at_start(environ: Mapping[str, str] | None = None,
                    cwd: Path | None = None) -> Search:
    """The search of this run, from the environment and the current folder of now."""
    environ = os.environ if environ is None else environ
    entries = tuple(entry for entry in environ.get("PATH", "").split(os.pathsep)
                    if entry and Path(entry).is_absolute())
    root = SYSTEM_ROOT_DIR if SYSTEM_ROOT_DIR is not None else environ.get("SYSTEMROOT", "")
    if cwd is None:
        try:
            cwd = Path.cwd()
        except OSError:
            cwd = None
    env = {name: environ[name] for name in ENV_NAMES if name in environ
           and not environ[name].startswith("()")}  # never a shell function
    env["PATH"] = os.pathsep.join(entries)
    return Search(entries=entries, usr_bin=USR_BIN_DIR,
                  system_root=root if Path(root).is_absolute() else "",
                  refused=(_real(cwd),) if cwd is not None else (), env=env)


def _real(path: Path) -> Path:
    return Path(os.path.realpath(path))


def locate(tool: Tool, search: Search, refused: tuple[Path, ...] = ()) -> Path | None:
    """Where `tool` is, by the rules of the module docstring; None when it is not there."""
    if tool not in TOOLS:
        return None
    if tool.where == USR_BIN:
        candidate: Path | None = Path(search.usr_bin) / tool.name
    elif tool.where == SYSTEM32:
        candidate = (Path(search.system_root) / "System32" / f"{tool.name}.exe"
                     if search.system_root else None)
    else:
        candidate = find_on_path(tool.name, entries=search.entries, pathext="")
    if candidate is None or not candidate.is_absolute() or \
            candidate.suffix.casefold() in (".bat", ".cmd"):
        return None
    try:
        info = os.stat(candidate)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or not os.access(candidate, os.X_OK):
        return None
    real = _real(candidate)
    if any(is_within(path, folder) for path in (candidate, real)
           for folder in (*search.refused, *(_real(f) for f in refused))):
        return None
    return candidate


def tool_env(tool: Tool, search: Search) -> dict[str, str]:
    """The environment a tool runs with: the whitelist of the start and the tool's own."""
    return {**search.env, **tool.env}


def _run(tool: Tool, data: bytes, search: Search, refused: tuple[Path, ...]) -> int | None:
    """Run one clipboard tool, found here and only here (`locate`): it takes a table entry,
    never a program, so no caller can make it start anything but a tool of the table from
    its place (review of #71 at 768af4e, item 1). The program alone with the tool's fixed
    arguments, no shell, `data` on its standard input; its exit code, None when not found."""
    if tool not in TOOLS:
        raise ValueError("not a clipboard tool")
    if not isinstance(data, bytes) or not isinstance(search, Search):
        raise TypeError("the runner takes a tool, the text and the search; never a program")
    program = locate(tool, search, refused)
    if program is None:
        return None
    done = subprocess.run([str(program), *tool.args], input=data, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=TIMEOUT_S,
                          env=tool_env(tool, search), check=False)
    return done.returncode


# A stand-in for the whole runner (tests): it gets a table entry and the text, never a
# program, and can reach the real runner only with a table entry.
Run = Callable[[Tool, bytes, Search, tuple[Path, ...]], int | None]


@dataclass(frozen=True)
class Clipboard:
    """The search of the start; `run` None is the real runner."""

    search: Search = field(default_factory=search_at_start)
    run: Run | None = None


def to_clipboard(text: str, board: Clipboard, refused: tuple[Path, ...] = ()) -> str | None:
    """None when a tool took `text`; otherwise why none did, in a few words. `refused`: the
    work folder of now, where no tool may come from."""
    reasons: list[str] = []
    run = board.run if board.run is not None else _run
    for tool in TOOLS:
        try:
            code = run(tool, text.encode(tool.encoding), board.search, refused)
            if code is None:
                continue
        except subprocess.TimeoutExpired:
            reasons.append(f"{tool.name} took more than {TIMEOUT_S:g} s")
        except (OSError, ValueError) as error:
            reasons.append(f"{tool.name}: {getattr(error, 'strerror', None) or type(error).__name__}")
        else:
            if code == 0:
                return None
            reasons.append(f"{tool.name} ended with {code}")
    if not reasons:
        return "no clipboard tool found (" + ", ".join(t.name for t in TOOLS) + ")"
    return "; ".join(reasons)


def _not_a_link(path: Path) -> None:
    if os.path.islink(path):
        raise NotADirectoryError(20, "a link, not a folder", str(path))


def save_copy(text: str, folder: Path) -> tuple[Path, bool]:
    """Write `text` (UTF-8, at most FILE_MAX_CHARS) to a new owner-only file in `folder`;
    its path and whether it was cut. `folder` and its parent (`copies/`) are never links."""
    for path in (folder.parent, folder):
        _not_a_link(path)
    private_dir(folder)
    for path in (folder.parent, folder):
        _not_a_link(path)
    cut = len(text) > FILE_MAX_CHARS
    data = text[:FILE_MAX_CHARS].encode("utf-8")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_BINARY", 0))
    number = 0
    while True:
        path = folder / f"copy-{stamp}{f'-{number}' if number else ''}.txt"
        try:
            descriptor = os.open(path, flags, FILE_MODE)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        return path, cut


def deliver(text: str, board: Clipboard, folder: Callable[[], Path] | None, *,
            to_file: bool = False, refused: tuple[Path, ...] = ()) -> str:
    """Copy `text` to the clipboard, or to a file when asked or when no tool takes it; the
    one line that says what happened."""
    if not text:
        return "copy: nothing shown to copy yet"
    count = len(text)
    reason = None
    if not to_file:
        reason = to_clipboard(text, board, refused)
        if reason is None:
            return f"copy: copied {count} chars to the clipboard"
    try:
        if folder is None:
            raise FileNotFoundError("no data directory")
        path, cut = save_copy(text, folder())
    except (OSError, ValueError) as error:
        why = getattr(error, "strerror", None) or str(error) or type(error).__name__
        start = f"copy: could not reach the clipboard: {reason}" if reason else "copy: not saved"
        return f"{start}; could not save it either: {why}"
    saved = (f"the first {FILE_MAX_CHARS} of {count} chars to {path}" if cut
             else f"{count} chars to {path}")
    if reason is None:
        return f"copy: saved {saved}"
    return f"copy: could not reach the clipboard: {reason}; saved {saved}" if cut else \
        f"copy: could not reach the clipboard: {reason}; saved to {path}"


def copies_dir(data_dir: Path, session_id: object) -> Path:
    """Where the copies of a session are saved: under the data directory, never the work
    folder or the vault."""
    return data_dir / COPIES_DIR / str(session_id)
