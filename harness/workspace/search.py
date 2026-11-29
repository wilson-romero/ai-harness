"""`glob` and `grep` over the work folder (workspace-search D2-D8).

Nothing here prints, stores or sends. Both walk the folder (or the subfolder `path`) depth
first, names sorted by code point, and classify every entry as `list` does: a name `read` would
refuse in form, a link or a junction, a denied component or name, or what is not a folder or a
regular file is neither entered, listed nor opened; it is counted by its code. `grep` then reads
each candidate with `read_located` and `decode_checked`, the same code as `read`: a file `read`
would refuse is skipped and counted, never quoted. Every name and line shown goes through
`render.shown_line`, as in `read`.

The pattern of `grep` never runs in this process (`matcher`): `re` cannot be stopped here.
The pattern of `glob` is matched by `glob_match`, a dynamic programme without backtracking.
"""

from __future__ import annotations

import os
import re
import stat
import string
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from harness.text.redaction import secret_kinds
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.matcher import Matcher, OutOfTime
from harness.workspace.paths import (
    MAX_PATH_CHARS,
    Located,
    Root,
    check_relative,
    is_link,
    locate,
    read_located,
)
from harness.workspace.render import shown_line
from harness.workspace.rules import FILE_MAX_BYTES, check_names, decode_checked, name_refusal
from harness.workspace.tools import READ_MAX_OUTPUT_BYTES

SEARCH_MAX_ENTRIES = 5000
SEARCH_MAX_DEPTH = 32
GLOB_MAX_RESULTS = 200
GREP_MAX_FILES = 2000
GREP_MAX_BYTES = 8 * 1024 * 1024
GREP_MAX_MATCHES = 100
GREP_LINE_MAX_CHARS = 300
GREP_LINE_CUT = " … [line cut at 300 characters]"
NAME_CUT = " … [name cut]"
SEARCH_MAX_OUTPUT_BYTES = READ_MAX_OUTPUT_BYTES
SEARCH_SECONDS = 5.0
PATTERN_MAX_CHARS = 64
GLOB_CHARACTERS = frozenset(string.ascii_letters + string.digits + "_.-*?/")
# The clock of the call's time bound; a test replaces it.
clock: Callable[[], float] = time.monotonic


@dataclass(frozen=True)
class Found:
    relative: str  # the folder or file searched, as given ("." for the top)
    rows: tuple[str, ...]  # what is shown, made visible and redacted (without `| `)
    total: int  # results seen: files for glob, matching lines for grep (shown or not)
    skipped: dict[str, int] = field(default_factory=dict)  # entries left out, by code
    stopped: str | None = None  # the bound that ended the walk: entries, files, bytes, time
    redactions: int = 0
    files: int = 0  # grep: files with at least one match
    searched: int = 0  # grep: files read and searched


# -- the glob pattern (D3) ----------------------------------------------------------------------


def compile_glob(text: str) -> tuple[str, ...]:
    """The components of a glob pattern, or `pattern_invalid`."""
    def invalid(why: str) -> WorkspaceRefused:
        return WorkspaceRefused("pattern_invalid", why)

    if not text or len(text) > PATTERN_MAX_CHARS:
        raise invalid(f"a glob pattern has 1 to {PATTERN_MAX_CHARS} characters")
    if any(c not in GLOB_CHARACTERS for c in text):
        raise invalid("a glob pattern has only letters, digits, _ . - * ? and /")
    parts = tuple(text.split("/"))
    for part in parts:
        if part == "":
            raise invalid("a glob pattern is relative and has no empty component")
        if part in (".", ".."):
            raise invalid("'.' and '..' are refused")
        if "**" in part and part != "**":
            raise invalid("** stands alone between two /")
    return parts


def _name_match(pattern: str, name: str) -> bool:
    """`*` and `?` within one name, in O(len(pattern) * len(name)) with no recursion."""
    p = n = 0
    star, mark = -1, 0
    while n < len(name):
        if p < len(pattern) and pattern[p] == "*":
            star, mark, p = p, n, p + 1
        elif p < len(pattern) and pattern[p] in ("?", name[n]):
            p, n = p + 1, n + 1
        elif star >= 0:
            mark += 1
            p, n = star + 1, mark
        else:
            return False
    while p < len(pattern) and pattern[p] == "*":
        p += 1
    return p == len(pattern)


def glob_match(segments: tuple[str, ...], parts: tuple[str, ...]) -> bool:
    """Whether a relative path matches: one segment without `/` is the file's name at any
    depth; otherwise segment by segment, `**` standing for zero or more folders."""
    if not parts:
        return False
    if len(segments) == 1 and segments[0] != "**":
        return _name_match(segments[0], parts[-1])

    def closure(states: set[int]) -> set[int]:
        found, pending = set(states), list(states)
        while pending:
            s = pending.pop()
            if s < len(segments) and segments[s] == "**" and s + 1 not in found:
                found.add(s + 1)
                pending.append(s + 1)
        return found

    states = closure({0})
    for part in parts:
        following: set[int] = set()
        for s in states:
            if s >= len(segments):
                continue
            if segments[s] == "**":
                following.add(s)
            elif _name_match(segments[s], part):
                following.add(s + 1)
        if not following:
            return False
        states = closure(following)
    return len(segments) in states


# -- the walk (D4) ------------------------------------------------------------------------------


# A test hook between a folder's check and its listing (the race test swaps it for a link).
before_list: Callable[[Path], None] | None = None


# Where folders can be listed through a descriptor, the one opened is the one listed: a link put
# in its place is refused by O_NOFOLLOW, another folder by its identity.
BY_DESCRIPTOR = os.listdir in os.supports_fd and hasattr(os, "O_DIRECTORY")
LIST_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
              | getattr(os, "O_BINARY", 0))  # the portability rule; nothing is read as text


class _Changed(Exception):
    """The folder is no longer the one the walk checked (review of #55, finding 6)."""


def _same_folder(now: os.stat_result, checked: os.stat_result) -> None:
    if not stat.S_ISDIR(now.st_mode) or (now.st_dev, now.st_ino) != (checked.st_dev,
                                                                      checked.st_ino):
        raise _Changed


def _listed(folder: Path, checked: os.stat_result) -> list[str]:
    """The names of the folder the walk checked (`checked`, its lstat), sorted by code point;
    `_Changed` if a link or another folder took its place. A test replaces it."""
    if before_list is not None:
        before_list(folder)
    if not BY_DESCRIPTOR:
        # Its identity again after the listing (`os.lstat` does not follow): a link left in
        # its place is seen. One put there and taken away within the listing is not (debt 19).
        names = os.listdir(folder)
        if is_link(folder):
            raise _Changed
        _same_folder(os.lstat(folder), checked)
        return sorted(names)
    try:
        fd = os.open(folder, LIST_FLAGS)
    except OSError:
        if os.path.islink(folder):
            raise _Changed from None
        raise
    try:
        _same_folder(os.fstat(fd), checked)
        return sorted(os.listdir(fd))
    finally:
        os.close(fd)


class _Walk:
    def __init__(self, deadline: float) -> None:
        self.deadline = deadline
        self.entries = 0
        self.skipped: Counter[str] = Counter()
        self.stopped: str | None = None

    def files(self, folder: Path, prefix: tuple[str, ...], checked: os.stat_result,
              depth: int = 0) -> Iterator[tuple[tuple[str, ...], Path, os.stat_result]]:
        """Every regular file the rules allow, depth first, names sorted."""
        try:
            names = _listed(folder, checked)
        except _Changed:
            self.skipped["changed"] += 1
            return
        except OSError:
            self.skipped["unreadable"] += 1
            return
        for name in names:
            if self.stopped is not None:
                return
            self.entries += 1
            if self.entries > SEARCH_MAX_ENTRIES:
                self.stopped = "entries"
                return
            if clock() > self.deadline:
                self.stopped = "time"
                return
            parts = (*prefix, name)
            kind, code, info = _classify(folder / name, parts)
            if code is not None:
                self.skipped[code] += 1
            elif kind == "folder":
                if depth >= SEARCH_MAX_DEPTH:  # this would be folder number depth + 1
                    self.skipped["too_deep"] += 1
                else:
                    yield from self.files(folder / name, parts, info, depth + 1)
            else:
                yield parts, folder / name, info


def _classify(path: Path, parts: tuple[str, ...]) -> tuple[str | None, str | None,
                                                          os.stat_result | None]:
    """(kind, code, lstat) of one entry: kind `folder` or `file`, or the code that leaves it
    out. Never opens it."""
    try:
        check_relative("/".join(parts))
    except WorkspaceRefused as refused:
        return None, refused.code, None
    if secret_kinds(parts[-1]):
        # Shown redacted, but a pattern matched against the clear name would tell it one
        # character at a time (review of #55, finding 2): left out before any matching. Its
        # own name is enough: no credential has a `/`, and every folder above was walked
        # through here, or is the start `path`, which the model wrote and is never matched.
        return None, "credential_in_name", None
    try:
        info = os.lstat(path)
    except OSError:
        return None, "unreadable", None
    if stat.S_ISLNK(info.st_mode) or is_link(path):
        return None, "link", None
    code = name_refusal(parts)
    if code is not None:
        return None, code, None
    if stat.S_ISDIR(info.st_mode):
        return "folder", None, info
    if not stat.S_ISREG(info.st_mode):
        return None, "not_regular", None
    return "file", None, info


def _start(root: Root, relative: str | None) -> tuple[Located, tuple[str, ...]]:
    """Where the search starts, confined as `read` confines a path."""
    parts: tuple[str, ...] = ()
    if relative not in (None, "", "."):
        parts = check_relative(relative)
        check_names(parts)
    return locate(root, parts), parts


def _shown_name(parts: tuple[str, ...]) -> tuple[str, int]:
    # Names come from the file system: foreign text, made visible and redacted.
    return shown_line("/".join(parts), MAX_PATH_CHARS, NAME_CUT)


# -- glob ---------------------------------------------------------------------------------------


def glob_files(root: Root, pattern: str, relative: str | None = None) -> Found:
    segments = compile_glob(pattern)
    located, parts = _start(root, relative)
    if not stat.S_ISDIR(located.info.st_mode):
        raise WorkspaceRefused("not_a_directory", "glob takes a folder")
    walk = _Walk(clock() + SEARCH_SECONDS)
    rows: list[str] = []
    total = redactions = 0
    for file_parts, _path, _info in walk.files(located.path, parts, located.info):
        if not glob_match(segments, file_parts[len(parts):]):
            continue
        total += 1
        if len(rows) < GLOB_MAX_RESULTS:
            shown, masked = _shown_name(file_parts)
            rows.append(shown)
            redactions += masked
    return Found("/".join(parts) or ".", tuple(rows), total, dict(walk.skipped), walk.stopped,
                 redactions)


# -- grep ---------------------------------------------------------------------------------------


def check_pattern(pattern: str) -> None:
    """`pattern_invalid` unless the pattern compiles; it is never searched with here."""
    if not pattern or len(pattern) > PATTERN_MAX_CHARS:
        raise WorkspaceRefused("pattern_invalid",
                               f"a pattern has 1 to {PATTERN_MAX_CHARS} characters")
    try:
        re.compile(pattern)
    except (re.error, OverflowError, RecursionError, ValueError) as error:
        detail = getattr(error, "msg", None) or "it does not compile"
        raise WorkspaceRefused("pattern_invalid",
                               f"not a Python regular expression: {str(detail)[:80]}") from None


def _lines(text: str) -> list[str]:
    """The lines of a file as `read` numbers them (its LF view)."""
    view = text.replace("\r\n", "\n")
    if view == "":
        return []
    lines = view.split("\n")
    if view.endswith("\n"):
        lines.pop()
    return lines


def grep_files(root: Root, pattern: str, relative: str | None = None,
               glob: str | None = None) -> Found:
    check_pattern(pattern)
    segments = compile_glob(glob) if glob is not None else None
    located, parts = _start(root, relative)
    deadline = clock() + SEARCH_SECONDS
    walk = _Walk(deadline)
    if stat.S_ISDIR(located.info.st_mode):
        base = parts
        candidates: Iterator = walk.files(located.path, parts, located.info)
    elif stat.S_ISREG(located.info.st_mode):
        base = parts[:-1]
        candidates = iter([(parts, located.path, located.info)])
    else:
        raise WorkspaceRefused("not_regular", "grep takes a folder or a regular file")
    rows: list[str] = []
    total = redactions = files = searched = read_bytes = 0
    stopped: str | None = None
    with ExitStack() as stack:
        running: Matcher | None = None
        for file_parts, path, info in candidates:
            if segments is not None and not glob_match(segments, file_parts[len(base):]):
                continue
            if info.st_size > FILE_MAX_BYTES:  # as `read_located` would, without opening it
                walk.skipped["too_large"] += 1
                continue
            if clock() > deadline:
                stopped = "time"
                break
            if searched >= GREP_MAX_FILES:
                stopped = "files"
                break
            if read_bytes + info.st_size > GREP_MAX_BYTES:
                stopped = "bytes"
                break
            try:
                raw = read_located(root, Located(path, "/".join(file_parts), info))
                text = decode_checked(raw).text
            except WorkspaceRefused as refused:
                walk.skipped[refused.code] += 1
                continue
            read_bytes += len(raw)
            searched += 1
            lines = _lines(text)
            if running is None:
                left = deadline - clock()
                running = stack.enter_context(
                    Matcher(pattern, deadline=time.monotonic() + max(left, 0.0)))
            try:
                hits = running.match(lines)
            except OutOfTime:
                stopped = "time"
                break
            files += bool(hits)
            for number in hits:
                total += 1
                if len(rows) >= GREP_MAX_MATCHES:
                    continue
                name, masked_name = _shown_name(file_parts)
                line, masked_line = shown_line(lines[number], GREP_LINE_MAX_CHARS,
                                               GREP_LINE_CUT)
                rows.append(f"{name}:{number + 1}: {line}")
                redactions += masked_name + masked_line
    return Found("/".join(parts) or ".", tuple(rows), total, dict(walk.skipped),
                 stopped or walk.stopped, redactions, files, searched)


# -- the text of a result -----------------------------------------------------------------------


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def head(found: Found, tool: str) -> str:
    """The harness's own line: counts and codes, never file text."""
    if tool == "glob":
        line = f"glob: {_plural(found.total, 'file', 'files')} in {found.relative}"
    else:
        line = (f"grep: {_plural(found.total, 'match', 'matches')} in "
                f"{_plural(found.files, 'file', 'files')} of {found.searched} searched in "
                f"{found.relative}")
    if found.skipped:
        line += "; skipped: " + ", ".join(f"{count} {code}"
                                          for code, count in sorted(found.skipped.items()))
    return line


def notes(found: Found, tool: str, shown: int | None = None) -> list[str]:
    """The harness's notes after the rows: how much was not shown and which bound stopped."""
    shown = len(found.rows) if shown is None else shown
    lines = []
    more = found.total - shown
    if shown < len(found.rows):
        lines.append(f"[output cut at {SEARCH_MAX_OUTPUT_BYTES} bytes; {more} more not shown; "
                     "narrow the pattern or the path]")
    elif more > 0:
        lines.append(f"[truncated: {more} more not shown; narrow the pattern or the path]")
    if found.stopped == "entries":
        lines.append(f"[stopped: {SEARCH_MAX_ENTRIES} entries walked; there may be more; "
                     "search a subfolder with path]")
    elif found.stopped == "files":
        lines.append(f"[stopped: {GREP_MAX_FILES} files read; there may be more; narrow the "
                     "glob or the path]")
    elif found.stopped == "bytes":
        lines.append(f"[stopped: {GREP_MAX_BYTES // (1024 * 1024)} MiB read; there may be "
                     "more; narrow the glob or the path]")
    elif found.stopped == "time":
        lines.append(f"[stopped: {SEARCH_SECONDS:g} s; there may be more; narrow the pattern "
                     "or the path]")
    return lines
