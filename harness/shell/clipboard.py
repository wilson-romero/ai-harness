"""Copying what the conversation shows out of it (shell-tui D7, revised 2026-11-30).

Only text the screen already shows is copied: rows the core cleaned and redacted before it
showed them, never the provider's raw text. It is an action of the person (`/copy`, or a
mouse selection released), so it asks no approval.

The system's own clipboard tool is tried first, whichever exists: `pbcopy` (macOS), `clip`
(Windows), `wl-copy` or `xclip` (Linux). There is no branch by platform: each tool is looked
up with `shutil.which` and run without a shell, the text on its standard input, with a short
timeout. When none takes it, the text goes to an owner-only file under the data directory
and the line says where. Nothing here raises: a copy never stops the conversation.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from harness.storage.private import FILE_MODE, private_dir

TIMEOUT_S = 3.0
COPIES_DIR = "copies"


@dataclass(frozen=True)
class Tool:
    name: str
    args: tuple[str, ...] = ()
    encoding: str = "utf-8"
    env: Mapping[str, str] = field(default_factory=dict)


# In this order. `pbcopy` reads its bytes by the locale, which a bare environment leaves as
# ASCII; `clip` takes UTF-16 with its byte order mark; `xclip` must be told the clipboard
# (its default is the primary selection).
TOOLS: tuple[Tool, ...] = (
    Tool("pbcopy", env={"LC_CTYPE": "UTF-8"}),
    Tool("clip", encoding="utf-16"),
    Tool("wl-copy"),
    Tool("xclip", ("-selection", "clipboard")),
)

Which = Callable[[str], str | None]
Run = Callable[[list[str], bytes, float, dict[str, str]], int]


def run_tool(argv: list[str], data: bytes, timeout: float, env: dict[str, str]) -> int:
    """Run a clipboard tool, no shell, `data` on its standard input; its exit code."""
    done = subprocess.run(argv, input=data, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout, env=env, check=False)
    return done.returncode


@dataclass(frozen=True)
class Clipboard:
    """How the tools are found and run; tests give fakes."""

    which: Which = shutil.which
    run: Run = run_tool


def to_clipboard(text: str, board: Clipboard) -> str | None:
    """None when a tool took `text`; otherwise why none did, in a few words."""
    reasons: list[str] = []
    for tool in TOOLS:
        path = board.which(tool.name)
        if path is None:
            continue
        try:
            code = board.run([path, *tool.args], text.encode(tool.encoding), TIMEOUT_S,
                             {**os.environ, **tool.env})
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


def save_copy(text: str, folder: Path) -> Path:
    """Write `text` (UTF-8) to a new owner-only file in `folder`; its path."""
    private_dir(folder)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    number = 0
    while True:
        path = folder / f"copy-{stamp}{f'-{number}' if number else ''}.txt"
        try:
            descriptor = os.open(path, flags, FILE_MODE)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
        return path


def deliver(text: str, board: Clipboard, folder: Callable[[], Path] | None, *,
            to_file: bool = False) -> str:
    """Copy `text` to the clipboard, or to a file when asked or when no tool takes it; the
    one line that says what happened."""
    if not text:
        return "copy: nothing shown to copy yet"
    count = len(text)
    reason = None
    if not to_file:
        reason = to_clipboard(text, board)
        if reason is None:
            return f"copy: copied {count} chars to the clipboard"
    try:
        if folder is None:
            raise FileNotFoundError("no data directory")
        path = save_copy(text, folder())
    except (OSError, ValueError) as error:
        why = getattr(error, "strerror", None) or str(error) or type(error).__name__
        start = f"copy: could not reach the clipboard: {reason}" if reason else "copy: not saved"
        return f"{start}; could not save it either: {why}"
    if reason is None:
        return f"copy: saved {count} chars to {path}"
    return f"copy: could not reach the clipboard: {reason}; saved to {path}"


def copies_dir(data_dir: Path, session_id: object) -> Path:
    """Where the copies of a session are saved: under the data directory, never the work
    folder or the vault."""
    return data_dir / COPIES_DIR / str(session_id)
