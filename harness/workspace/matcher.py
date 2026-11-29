"""The process that runs a `grep` pattern, with a time limit per file (workspace-search D1).

Python's `re` has no timeout and keeps the GIL while it searches (measured: a 50 ms sleep of the
main thread took 2.54 s while `(a+)+$` ran in another thread), so a slow pattern can only be
stopped by ending the process that runs it. `Matcher` starts `sys.executable -I -S -c SOURCE`
(no shell, no site, no user path, the current folder not on `sys.path`) and talks to it in JSON
lines over its standard input and output, in ASCII:

1. the harness sends `{"pattern": ...}`; the process compiles it and answers `{"ready": true}`;
2. for each file, the harness sends `{"lines": [...]}`, lines it already read under `read`'s
   rules, and the process answers `{"hits": [...]}`: the positions of the lines that match.

The process opens no file and never sends text back. Each answer is awaited at most
`PATTERN_FILE_SECONDS` (or what is left of the call): past that the process is killed and the
call is refused with `pattern_too_slow`; when what ran out was the call's own time, `OutOfTime`
lets the search end with what it found. A process that does not start, does not say it is
ready, answers something else or dies gives `search_failed`. On every exit it is killed.

Same code on every platform: `subprocess`, a reader thread and a queue.
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from harness.workspace.codes import WorkspaceRefused

PATTERN_FILE_SECONDS = 1.0
READY_SECONDS = 3.0
# The process's own limits, for when nobody kills it: the harness left in the middle of a
# search, or was killed (review of #55, finding 1). Each search must end within
# CHILD_BUSY_SECONDS and each wait for the harness within CHILD_IDLE_SECONDS (more than a whole
# call), or the process leaves; where `resource` exists the system also ends it past
# CHILD_CPU_SECONDS of processor time. Far above what the harness allows, so a living harness
# always kills it first.
CHILD_BUSY_SECONDS = 3.0
CHILD_IDLE_SECONDS = 15.0
CHILD_CPU_SECONDS = 15
# The only variable the process keeps: Windows needs it to start; no token or path goes along.
KEPT_VARIABLES = ("SYSTEMROOT",)
# The interpreter and the program it runs; tests replace them (a matcher that cannot start,
# one that dies). `faulthandler`'s timer is a thread of C that needs no GIL, so it fires while
# `re` keeps the GIL; it writes to the standard error, which is discarded, and leaves with 1.
PYTHON = sys.executable
SOURCE = """\
import faulthandler, json, re, sys
read, out = sys.stdin.buffer.readline, sys.stdout.buffer
first = json.loads(read())
busy, idle = first["busy"], first["idle"]
faulthandler.dump_traceback_later(idle, exit=True)
try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (first["cpu"], first["cpu"] + 1))
except (ImportError, OSError, ValueError):
    pass
search = re.compile(first["pattern"]).search
out.write(b'{"ready": true}\\n')
out.flush()
for raw in iter(read, b""):
    lines = json.loads(raw)["lines"]
    faulthandler.dump_traceback_later(busy, exit=True)
    hits = [n for n, line in enumerate(lines) if search(line)]
    faulthandler.dump_traceback_later(idle, exit=True)
    out.write(json.dumps({"hits": hits}).encode("ascii") + b"\\n")
    out.flush()
"""
# Called with each process started (a test checks that it is gone afterwards).
on_start: Callable[[subprocess.Popen], None] | None = None
# The processes alive now, killed when the interpreter leaves (`atexit` runs before the daemon
# threads that may still be waiting on them are stopped).
_live: set[subprocess.Popen] = set()
_live_lock = threading.Lock()


def child_environment() -> dict[str, str]:
    return {name: os.environ[name] for name in KEPT_VARIABLES if name in os.environ}


def kill_live() -> None:
    with _live_lock:
        processes = list(_live)
    for process in processes:
        try:
            process.kill()
        except OSError:
            pass


atexit.register(kill_live)


class OutOfTime(Exception):
    """The call's own time ran out while the matcher worked: not the pattern's fault."""


class Matcher:
    """One matcher process for one `grep` call; a context manager that always kills it."""

    def __init__(self, pattern: str, *, deadline: float) -> None:
        self.pattern = pattern
        self.deadline = deadline  # on `time.monotonic`
        self.process: subprocess.Popen | None = None
        self.answers: queue.Queue[bytes | None] = queue.Queue()

    def __enter__(self) -> Matcher:
        try:
            self.process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                [PYTHON, "-I", "-S", "-c", SOURCE], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=child_environment())
        except (OSError, ValueError):
            raise WorkspaceRefused("search_failed", "the matcher did not start") from None
        with _live_lock:
            _live.add(self.process)
        if on_start is not None:
            on_start(self.process)
        threading.Thread(target=self._read, name="workspace-matcher", daemon=True).start()
        try:
            self._send({"pattern": self.pattern, "busy": CHILD_BUSY_SECONDS,
                        "idle": CHILD_IDLE_SECONDS, "cpu": CHILD_CPU_SECONDS})
            if self._receive(READY_SECONDS, "search_failed",
                             "the matcher did not start in time") != {"ready": True}:
                raise WorkspaceRefused("search_failed", "the matcher did not start")
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def match(self, lines: list[str]) -> list[int]:
        """The positions of the lines that match; `pattern_too_slow`, `search_failed` or
        `OutOfTime` otherwise (the process is then killed)."""
        self._send({"lines": lines})
        answer = self._receive(PATTERN_FILE_SECONDS, "pattern_too_slow",
                               f"the pattern took more than {PATTERN_FILE_SECONDS:g} s on one "
                               "file; simplify it")
        hits = answer.get("hits") if isinstance(answer, dict) else None
        if (not isinstance(hits, list) or not all(type(n) is int for n in hits)
                or hits != sorted(set(hits))
                or (hits and not 0 <= hits[0] <= hits[-1] < len(lines))):
            self.close()
            raise WorkspaceRefused("search_failed", "the matcher answered something else")
        return hits

    def close(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:  # never seen: kill cannot be ignored
            pass
        with _live_lock:
            _live.discard(process)
        # Only its input: its output belongs to the reader thread, which closes it at the end
        # of the stream (closing it here would wait for that thread's lock).
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass

    def _read(self) -> None:
        process = self.process
        try:
            assert process is not None and process.stdout is not None
            for line in process.stdout:
                self.answers.put(line)
        except (OSError, ValueError):
            pass
        finally:
            self.answers.put(None)
            try:
                if process is not None and process.stdout is not None:
                    process.stdout.close()
            except OSError:
                pass

    def _send(self, message: dict[str, Any]) -> None:
        process = self.process
        try:
            assert process is not None and process.stdin is not None
            process.stdin.write(json.dumps(message).encode("ascii") + b"\n")
            process.stdin.flush()
        except (OSError, ValueError, AssertionError):
            self.close()
            raise WorkspaceRefused("search_failed", "the matcher stopped answering") from None

    def _receive(self, seconds: float, slow: str, detail: str) -> Any:
        left = self.deadline - time.monotonic()
        wait = min(seconds, left)
        if wait <= 0:
            self.close()
            raise OutOfTime
        try:
            line = self.answers.get(timeout=wait)
        except queue.Empty:
            self.close()
            if wait < seconds:
                raise OutOfTime from None
            raise WorkspaceRefused(slow, detail) from None
        if line is None:
            self.close()
            raise WorkspaceRefused("search_failed", "the matcher stopped answering")
        try:
            return json.loads(line)
        except ValueError:
            self.close()
            raise WorkspaceRefused("search_failed", "the matcher answered something else") \
                from None
