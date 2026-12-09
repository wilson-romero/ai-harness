"""Creating and editing one file of the work folder (workspace-write D2-D5, D7).

Three steps, none of which asks anything (the box is `write_flow`'s):

1. `prepare_write` / `prepare_edit`: the same confinement as a read (`check_relative`,
   `check_names`, `locate`, `read_located`, `decode_checked`), plus what only a write needs
   (`hidden_target`, `exists`, `name_collision`, `parent_missing`, read before edit, the rule
   of the plan's strings on every new line, no credential, the caps). Nothing is written. The
   result is a `Change`: the whole new bytes and the exact diff the box will show.
2. `change_hash`: what an approval binds. It covers the new bytes, the SHA-256 of the old ones
   and the SHA-256 of the shown diff, so what is shown, hashed and written are one thing.
3. `apply_change`: confine and read again, recompute the diff from what is on disk and refuse
   unless it is the one shown (`changed_since_prepare`); write a temporary file in the same
   folder; check the folder's and the target's identity just before publishing; publish with
   `os.link` (a new file: never overwrites) or `os.replace` (an edit); read the result back.
   A result that cannot be confirmed is `WriteUncertain`, never retried.

The race left open is the read path's (no portable `openat`) plus the milliseconds between the
last check and the publication (design D7, `docs/security/known-debt.md`). No branch by
platform: every flag is looked up by capability.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import secrets
import stat
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from harness.core.errors import HarnessError
from harness.mcp.plan import string_refusal
from harness.skills.approvals import is_invisible
from harness.text.redaction import secret_kinds
from harness.text.safe_text import terminal_safe
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.paths import (
    Located,
    Root,
    check_relative,
    fold,
    is_link,
    locate,
    read_located,
)
from harness.workspace.render import visible
from harness.workspace.rules import FILE_MAX_BYTES, check_names, decode_checked
from harness.workspace.tools import newline_style

CHANGE_FORMAT = "ai-harness/workspace-change/1"
CHANGE_DOMAIN = b"ai-harness/workspace-change/v1\n"
DIFF_MAX_BYTES = 32 * 1024  # what one box shows, as `approvals.MAX_CONTENT_BYTES`
CONTEXT_LINES = 3
TEMP_INFIX = ".ai-harness-"
NEW_FILE_MODE = 0o666  # less the umask, as any program that creates a file
BOM = b"\xef\xbb\xbf"
WRITE_FLAGS = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
               | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
               | getattr(os, "O_CLOEXEC", 0))
# Names Python runs or imports by itself when it starts (review of `1adfc1f`, finding 7; owner
# decision 11): never written, wherever they are in the folder.
AUTO_RUN_NAMES = frozenset({"sitecustomize.py", "usercustomize.py"})
AUTO_RUN_SUFFIXES = (".pth",)
AUTO_RUN_FOLDERS = frozenset({"site-packages", "dist-packages"})
NO_NEWLINE = "\\ No newline at end of file"
STALE_TEMP_S = 60  # a temporary older than this is a dead write's (finding 5)
_LINE_CODES = {"invisible_character": "invisible_in_content",
               "not_nfc": "not_nfc_content",
               "credential_in_plan": "credential_in_content"}

# A test hook just before publishing (the race tests change the folder or the target here).
before_publish: Callable[[Path], None] | None = None


class WriteUncertain(HarnessError):
    """The change was published, or may have been, and its result cannot be confirmed. It is
    never applied again on its own (SEC-07)."""

    code = "uncertain"

    def __init__(self, detail: str) -> None:
        super().__init__(f"uncertain: {detail}")
        self.detail = detail


# -- read before edit (D4) -----------------------------------------------------------------------


@dataclass(frozen=True)
class ReadMark:
    sha256: str
    device: int
    inode: int


class Reads:
    """What this session read of its work folder: relative path -> SHA-256 and identity of the
    whole file, from every successful `read` (even of a range) and every applied write."""

    def __init__(self) -> None:
        self._marks: dict[str, ReadMark] = {}

    def record(self, relative: str, sha256: str, device: int, inode: int) -> None:
        self._marks[relative] = ReadMark(sha256, device, inode)

    def __contains__(self, relative: str) -> bool:
        return relative in self._marks

    def check(self, relative: str, sha256: str, info: os.stat_result) -> None:
        mark = self._marks.get(relative)
        if mark is None:
            raise WorkspaceRefused("not_read", "read the file in this session before editing it")
        if (mark.sha256, mark.device, mark.inode) != (sha256, info.st_dev, info.st_ino):
            raise WorkspaceRefused("changed_since_read",
                                   "the file changed since it was read; read it again")


class CitedRead(Reads):
    """The CLI's proof of a read (D4): the person cites at least 12 hexadecimal characters of
    the SHA-256 that `main.py workspace read` printed. The identity is not checked there."""

    def __init__(self, relative: str, prefix: str) -> None:
        super().__init__()
        self.relative, self.prefix = relative, prefix.lower()

    def __contains__(self, relative: str) -> bool:
        return relative == self.relative

    def check(self, relative: str, sha256: str, info: os.stat_result) -> None:
        if relative != self.relative:
            raise WorkspaceRefused("not_read", "read the file before editing it")
        if not sha256.startswith(self.prefix):
            raise WorkspaceRefused("changed_since_read",
                                   "the file's SHA-256 is not the one cited; read it again")


# -- the change --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    kind: str  # create or edit
    relative: str
    parts: tuple[str, ...]
    parent: tuple[int, int]  # identity of the folder that holds the file
    old_raw: bytes | None  # None: the file does not exist yet
    old_identity: tuple[int, int] | None
    new_raw: bytes
    mode: int | None  # the old permission bits; None: a new file
    newline: str  # lf, crlf or none
    bom: bool
    final_newline: bool
    diff: tuple[str, ...]  # what the box shows, line by line
    added: int
    removed: int

    @property
    def old_sha256(self) -> str | None:
        return hashlib.sha256(self.old_raw).hexdigest() if self.old_raw is not None else None

    @property
    def new_sha256(self) -> str:
        return hashlib.sha256(self.new_raw).hexdigest()

    @property
    def diff_text(self) -> str:
        return "\n".join(self.diff)

    @property
    def diff_sha256(self) -> str:
        return hashlib.sha256(self.diff_text.encode("utf-8")).hexdigest()

    @property
    def diff_bytes(self) -> int:
        return len(self.diff_text.encode("utf-8"))


@dataclass(frozen=True)
class Applied:
    sha256: str
    size: int
    device: int
    inode: int


def change_hash(change: Change, *, session: str, source: str, folder: str) -> str:
    """What one approval binds (D5): where (session, plan step or the CLI, the folder's keyed
    hash and identity, the path), what was there, what will be, how, and what was shown."""
    data = {
        "format": CHANGE_FORMAT,
        "session": session,
        "source": source,
        "folder": folder,
        "path": change.relative,
        "kind": change.kind,
        "old_sha256": change.old_sha256 or "absent",
        "new_sha256": change.new_sha256,
        "new_bytes": len(change.new_raw),
        "mode": change.mode,
        "newline": change.newline,
        "bom": change.bom,
        "final_newline": change.final_newline,
        "shown_sha256": change.diff_sha256,
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(CHANGE_DOMAIN + canonical.encode("utf-8")).hexdigest()


# -- the rules of what may be written -------------------------------------------------------------


def writable_parts(relative: str) -> tuple[str, ...]:
    """The read path's form and name rules, then no hidden component (D3)."""
    parts = check_relative(relative)
    check_names(parts)
    if any(part.startswith(".") for part in parts):
        raise WorkspaceRefused("hidden_target", "nothing is written in a hidden file or folder")
    name = parts[-1].casefold()
    if (name in AUTO_RUN_NAMES or name.endswith(AUTO_RUN_SUFFIXES)
            or any(part.casefold() in AUTO_RUN_FOLDERS for part in parts[:-1])):
        raise WorkspaceRefused("auto_run_target", "Python runs this file by itself when it "
                               "starts (.pth, sitecustomize, site-packages): not written")
    return parts


def check_lines(lines: Sequence[str]) -> None:
    """Every new line follows the rule of the plan's strings (D2): shown as it is written."""
    for number, line in enumerate(lines, start=1):
        reason = string_refusal(line) if isinstance(line, str) else "invisible_character"
        if reason is not None:
            ends = line_end_detail(lines) if reason == "invisible_character" else None
            if ends is not None:
                raise WorkspaceRefused(_LINE_CODES[reason], f"{LINE_ENDS_LEAD}{ends}")
            raise WorkspaceRefused(_LINE_CODES[reason], f"line {number} of the new content "
                                   "cannot be shown as it would be written")


# Windows run 14, C: a file saved with CRLF line ends (`Path.write_text` there, most editors;
# PowerShell 5.1 adds a byte order mark) reaches `--from` as lines that end in a carriage
# return, the first one starting with U+FEFF. Still refused, with the same code: the detail
# says what the text has and what to do. Converting is not done (owner decision, #80).
LINE_ENDS_LEAD = "the new content cannot be shown as it would be written: "
_LINE_ENDS_ADVICE = (" and LF line ends, and try again (a new file is written with LF, an edit "
                     "keeps the file's own line ends)")


def line_end_detail(lines: Sequence[str], raw: bytes | None = None) -> str | None:
    """When a byte order mark at the start and carriage returns at line ends are the only
    reasons `lines` are refused: what the text has and what to do; None otherwise (any other
    refused character keeps the plain message). `raw`, the file's own bytes where there is
    one, tells CRLF from a lone CR and counts mixed line ends; the lines alone cannot."""
    if not lines or not all(isinstance(line, str) for line in lines):
        return None
    bom = lines[0].startswith("\ufeff")
    cleaned = [line.removesuffix("\r") for line in lines]
    if bom:
        cleaned[0] = cleaned[0][1:]
    ended = sum(line.endswith("\r") for line in lines)
    if not (bom or ended) or any(string_refusal(line) is not None for line in cleaned):
        return None
    facts = ["it starts with a byte order mark (BOM)"] if bom else []
    if raw is not None:
        crlf = raw.count(b"\r\n")
        lone, lf = raw.count(b"\r") - crlf, raw.count(b"\n") - crlf
        if lone:
            facts.append(f"{lone} carriage return(s) with no line feed after (a lone CR)")
        if crlf and lf:
            facts.append(f"mixed line ends ({crlf} CRLF, {lf} LF)")
        elif crlf:
            facts.append("CRLF (Windows) line ends")
    elif ended == len(lines):
        facts.append("every line ends in a carriage return (CRLF line ends or a lone CR)")
    elif ended:
        facts.append(f"{ended} of {len(lines)} lines end in a carriage return (mixed line "
                     "ends)")
    encoding = "UTF-8 without a BOM" if bom else "UTF-8"
    return "; ".join(facts) + f"; save it as {encoding}{_LINE_ENDS_ADVICE}"


def check_text(text: str) -> None:
    """The whole new text: no credential of a known form, also across lines (never masked)."""
    if secret_kinds(text) or secret_kinds("".join(c for c in text if not is_invisible(c))):
        raise WorkspaceRefused("credential_in_content",
                               "the new content holds a credential of a known form")


def _check_size(raw: bytes) -> None:
    if len(raw) > FILE_MAX_BYTES:
        raise WorkspaceRefused("too_large", f"files over {FILE_MAX_BYTES} bytes are not written")


def view_lines(view: str) -> list[str]:
    """The lines of an LF text, without the final empty one (not `splitlines`, which also
    splits at U+2028, form feeds and others)."""
    if view == "":
        return []
    lines = view.split("\n")
    if view.endswith("\n"):
        lines.pop()
    return lines


def _lf_lines(view: str) -> list[str]:
    """`_ended_lines` split at LF only (never at U+2028, form feed or other line breaks)."""
    parts = view.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def render_diff(relative: str, old_view: str | None, new_view: str) -> tuple[str, ...]:
    """The unified diff the box shows, as git writes it: the two file lines, then hunks of
    `@@` lines and body lines; a body line without a final newline is followed by
    `\\ No newline at end of file`. Only the first two lines and difflib's own `@@` lines are
    headers: every body line is made visible (`<U+XXXX>`), whatever it starts with."""
    before = _lf_lines(old_view) if old_view is not None else []
    source = f"a/{relative}" if old_view is not None else "/dev/null"
    raw = list(difflib.unified_diff(before, _lf_lines(new_view), source, f"b/{relative}",
                                    n=CONTEXT_LINES, lineterm=""))
    shown: list[str] = []
    for index, line in enumerate(raw):
        if index < 2 or (line.startswith("@@ ") and line.endswith(" @@")):
            shown.append(line)
            continue
        text = line[1:]
        ended = text.endswith("\n")
        shown.append(line[:1] + visible(text[:-1] if ended else text))
        if not ended:
            shown.append(NO_NEWLINE)
    for line in shown:
        if terminal_safe(line) != line:  # never: `visible` leaves nothing a terminal acts on
            raise WorkspaceRefused("invisible_in_content",
                                   "a line of the diff cannot be shown as it is")
    return tuple(shown)


def _counts(diff: tuple[str, ...]) -> tuple[int, int]:
    body = [line for index, line in enumerate(diff)
            if index >= 2 and not (line.startswith("@@ ") and line.endswith(" @@"))]
    return sum(line.startswith("+") for line in body), sum(line.startswith("-") for line in body)


def _check_diff(diff: tuple[str, ...]) -> None:
    size = len("\n".join(diff).encode("utf-8"))
    if size > DIFF_MAX_BYTES:
        raise WorkspaceRefused("diff_too_large", f"the diff is {size} bytes; a box shows at most "
                               f"{DIFF_MAX_BYTES}: split the change")


def _parent(root: Root, parts: tuple[str, ...]) -> Located:
    try:
        located = locate(root, parts[:-1])
    except WorkspaceRefused as refused:
        if refused.code == "not_found":
            raise WorkspaceRefused("parent_missing",
                                   "the folder of the new file does not exist; folders are "
                                   "not created") from None
        raise
    if not stat.S_ISDIR(located.info.st_mode):
        raise WorkspaceRefused("not_a_directory", "a component on the path is not a folder")
    return located


def _new_name(folder: Path, name: str) -> None:
    try:
        names = os.listdir(folder)
    except OSError:
        raise WorkspaceRefused("unreadable", "the folder cannot be listed") from None
    if name in names:
        raise WorkspaceRefused("exists", "the file exists; write only creates a new file "
                               "(edit changes one)")
    if any(fold(entry) == fold(name) for entry in names):
        raise WorkspaceRefused("name_collision",
                               "a file with this name in another case or form exists")


# -- prepare -----------------------------------------------------------------------------------


def prepare_write(root: Root, relative: str, lines: Sequence[str]) -> Change:
    """A new file whose text is the lines joined by LF, with a final newline."""
    parts = writable_parts(relative)
    if not lines:
        raise WorkspaceRefused("no_change", "write needs at least one line")
    check_lines(lines)
    text = "\n".join(lines) + "\n"
    check_text(text)
    new_raw = text.encode("utf-8")
    _check_size(new_raw)
    parent = _parent(root, parts)
    _new_name(parent.path, parts[-1])
    diff = render_diff(relative, None, text)
    _check_diff(diff)
    added, removed = _counts(diff)
    if not added:
        raise WorkspaceRefused("no_change", "write needs at least one line")
    return Change("create", relative, parts, (parent.info.st_dev, parent.info.st_ino), None,
                  None, new_raw, None, "lf", False, True, diff, added, removed)


def _view(raw: bytes) -> tuple[str, str, bool]:
    """(LF view, newline style, BOM) of bytes the rules allow."""
    decoded = decode_checked(raw)
    style = newline_style(decoded.text)
    if style == "mixed":
        raise WorkspaceRefused("mixed_newlines",
                               "the file mixes line endings (or has a lone CR): not edited")
    view = decoded.text.replace("\r\n", "\n") if style == "crlf" else decoded.text
    return view, style, decoded.bom


def prepare_edit(root: Root, relative: str, old_lines: Sequence[str],
                 new_lines: Sequence[str], reads: Reads) -> Change:
    """The file with the one occurrence of `old_lines` replaced by `new_lines`."""
    parts = writable_parts(relative)
    check_lines(new_lines)
    located = locate(root, parts)
    raw = read_located(root, located)
    view, style, bom = _view(raw)
    info = located.info
    reads.check(located.relative, hashlib.sha256(raw).hexdigest(), info)
    if not info.st_mode & stat.S_IWUSR:
        raise WorkspaceRefused("read_only", "the file is read-only; its mode is not changed")
    if not old_lines or list(old_lines) == list(new_lines):
        raise WorkspaceRefused("no_change", "the old lines are empty or equal to the new ones")
    new_view = _replace_block(view, list(old_lines), list(new_lines))
    new_text = new_view.replace("\n", "\r\n") if style == "crlf" else new_view
    check_text(new_text)
    new_raw = (BOM if bom else b"") + new_text.encode("utf-8")
    _check_size(new_raw)
    diff = render_diff(relative, view, new_view)
    _check_diff(diff)
    added, removed = _counts(diff)
    if not added and not removed:
        raise WorkspaceRefused("no_change", "the edit changes nothing")
    folder = os.lstat(located.path.parent)
    # Finding 6: the permission bits only; setuid, setgid and sticky are not carried over.
    return Change("edit", located.relative, parts, (folder.st_dev, folder.st_ino), raw,
                  (info.st_dev, info.st_ino), new_raw, stat.S_IMODE(info.st_mode) & 0o777,
                  style, bom, new_view.endswith("\n") or new_view == "", diff, added, removed)


def _replace_block(view: str, old: list[str], new: list[str]) -> str:
    """`view` with the one block of whole lines equal to `old` replaced by `new` (finding 4:
    never a part of a line). The final newline of the file is kept as it is."""
    lines = view.split("\n")
    final = view.endswith("\n")
    if final:
        lines.pop()
    size = len(old)
    starts = [i for i in range(len(lines) - size + 1) if lines[i:i + size] == old]
    if not starts:
        raise WorkspaceRefused("no_match", _no_match_detail(lines, old))
    if len(starts) > 1:
        raise WorkspaceRefused("ambiguous_match", f"the old lines appear {len(starts)} times; "
                               "give more lines so that they appear once")
    start = starts[0]
    result = lines[:start] + new + lines[start + size:]
    if not result:
        return ""
    return "\n".join(result) + ("\n" if final else "")


def _no_match_detail(lines: list[str], old: list[str]) -> str:
    """Why `old` is not in the file; when it is there once but for the whitespace at the ends
    of its lines (the indentation lost on the way), where, so that one correction fixes it.
    The edit itself stays exact: nothing is applied on such a match."""
    size = len(old)
    bare = [line.strip() for line in old]
    near = [i for i in range(len(lines) - size + 1)
            if [line.strip() for line in lines[i:i + size]] == bare]
    if len(near) == 1:
        first = near[0] + 1
        # The exact lines as a JSON array, so the model can copy them without reading again.
        expected = json.dumps(lines[near[0]:near[0] + size], ensure_ascii=False)
        return (f"the old lines match lines {first}-{first + size - 1} except for indentation; "
                "copy the lines exactly as given, including leading spaces; "
                f"expected old_lines: {expected}")
    return "the old lines are not in the file as whole lines; read it again"


# -- apply -------------------------------------------------------------------------------------


def _changed(detail: str) -> WorkspaceRefused:
    return WorkspaceRefused("changed_since_prepare", detail)


def _recheck(root: Root, change: Change) -> str | None:
    """Confine and read again; the LF view of what is there now (None for a new file)."""
    if change.kind == "create":
        parent = _parent(root, change.parts)
        if (parent.info.st_dev, parent.info.st_ino) != change.parent:
            raise _changed("the folder was replaced since the box was opened")
        try:
            _new_name(parent.path, change.parts[-1])
        except WorkspaceRefused:
            raise _changed("the name appeared since the box was opened; nothing is "
                           "overwritten") from None
        return None
    try:
        located = locate(root, change.parts)
    except WorkspaceRefused as refused:
        if refused.code == "not_found":
            raise _changed("the file is gone since the box was opened") from None
        raise
    raw = read_located(root, located)
    if (hashlib.sha256(raw).hexdigest() != change.old_sha256
            or (located.info.st_dev, located.info.st_ino) != change.old_identity):
        raise _changed("the file changed since the box was opened")
    folder = os.lstat(located.path.parent)
    if (folder.st_dev, folder.st_ino) != change.parent:
        raise _changed("the folder was replaced since the box was opened")
    return _view(raw)[0]


def _new_view(change: Change) -> str:
    raw = change.new_raw[len(BOM):] if change.bom else change.new_raw
    text = raw.decode("utf-8")
    return text.replace("\r\n", "\n") if change.newline == "crlf" else text


def _error_kind(exc: BaseException) -> str:
    """An error as the harness may say it to the model: its type and errno, never its text."""
    if isinstance(exc, WorkspaceRefused):
        return exc.code
    errno = getattr(exc, "errno", None)
    return f"{type(exc).__name__}, errno {errno}" if errno is not None else type(exc).__name__


def _drop(temp: Path) -> None:
    try:
        os.unlink(temp)
    except OSError:
        pass


def _write_temp(temp: Path, change: Change) -> None:
    try:
        fd = os.open(temp, WRITE_FLAGS, NEW_FILE_MODE)
    except OSError:
        raise WorkspaceRefused("write_failed", "the temporary file cannot be created") from None
    try:
        view = memoryview(change.new_raw)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        _drop(temp)
        raise WorkspaceRefused("write_failed", "the temporary file cannot be written") from None
    os.close(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size != len(change.new_raw):
        _drop(temp)
        raise WorkspaceRefused("write_failed", "the temporary file is not what was written")
    if change.mode is not None:
        try:
            os.chmod(temp, change.mode)
        except OSError:
            _drop(temp)
            raise WorkspaceRefused("write_failed", "the file's mode cannot be kept") from None


def _check_before_publish(root: Root, change: Change, folder: Path, target: Path) -> None:
    """The last look before the name changes (D7, step 4): the folder is still the one
    located, and the target still the one read (edit) or still absent (write)."""
    try:
        info = os.lstat(folder)
    except OSError:
        raise _changed("the folder is gone") from None
    if is_link(folder) or (info.st_dev, info.st_ino) != change.parent:
        raise _changed("the folder was replaced just before writing")
    if change.kind == "create":
        if os.path.lexists(target):
            raise _changed("the name appeared just before writing; nothing is overwritten")
        return
    try:
        now = os.lstat(target)
    except OSError:
        raise _changed("the file is gone just before writing") from None
    if stat.S_ISLNK(now.st_mode) or (now.st_dev, now.st_ino) != change.old_identity:
        raise _changed("the file was replaced just before writing")
    if read_back(root, change.relative) != change.old_sha256:
        raise _changed("the file changed just before writing")


def sweep_temps(folder: Path, name: str, now: float | None = None) -> int:
    """Remove the temporaries a killed write of `name` left in `folder` (finding 5): only
    regular files with one link, named exactly as this module names them, older than
    STALE_TEMP_S (a younger one may be another harness's write in course)."""
    prefix = f".{name}{TEMP_INFIX}"
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = os.listdir(folder)
    except OSError:
        return 0
    for entry in entries:
        middle = entry[len(prefix):-len(".tmp")] if entry.startswith(prefix) \
            and entry.endswith(".tmp") else ""
        if len(middle) != 16 or any(c not in "0123456789abcdef" for c in middle):
            continue
        path = folder / entry
        try:
            info = os.lstat(path)
            if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and now - info.st_mtime > STALE_TEMP_S):
                os.unlink(path)
                removed += 1
        except OSError:
            continue
    return removed


def read_back(root: Root, relative: str) -> str:
    """The SHA-256 of a file of the folder, read by the confined read path."""
    located = locate(root, check_relative(relative))
    return hashlib.sha256(read_located(root, located)).hexdigest()


def apply_change(root: Root, change: Change,
                 keep: Callable[[Change], None] | None = None) -> Applied:
    """Write an approved change (D7). `keep` saves the pre-image before anything is published
    (D9); if it fails, nothing is written. Raises `WorkspaceRefused` when nothing was written
    and `WriteUncertain` when the result cannot be confirmed."""
    old_view = _recheck(root, change)
    if render_diff(change.relative, old_view, _new_view(change)) != change.diff:
        raise _changed("what would be written is not what the box showed")
    if keep is not None:
        keep(change)
    folder = root.path.joinpath(*change.parts[:-1])
    target = folder / change.parts[-1]
    temp = folder / f".{change.parts[-1]}{TEMP_INFIX}{secrets.token_hex(8)}.tmp"
    sweep_temps(folder, change.parts[-1])
    _write_temp(temp, change)
    try:
        if before_publish is not None:
            before_publish(target)
        _check_before_publish(root, change, folder, target)
    except BaseException:
        _drop(temp)
        raise
    if change.kind == "create":
        try:
            os.link(temp, target)  # fails, never replaces, if the name exists
        except FileExistsError:
            _drop(temp)
            raise _changed("the name appeared just before writing; nothing is "
                           "overwritten") from None
        except OSError:
            _drop(temp)
            raise WorkspaceRefused("write_failed", "the file cannot be published (the file "
                                   "system must allow hard links)") from None
        _drop(temp)
    else:
        try:
            os.replace(temp, target)
        except OSError:
            _drop(temp)
            raise WorkspaceRefused("target_busy", "the system did not let the file be "
                                   "replaced (open in another program?); nothing changed") \
                from None
    try:
        written = read_back(root, change.relative)
        info = os.lstat(target)
    except (WorkspaceRefused, OSError) as exc:
        # Independent review of #60, BAJA-1: the exception's text names the absolute path
        # (and so the account's name) and this detail goes back to the model: its kind only.
        raise WriteUncertain(f"the written file cannot be read back ({_error_kind(exc)})") \
            from None
    if written != change.new_sha256:
        raise WriteUncertain("the file read back is not the one approved")
    return Applied(written, info.st_size, info.st_dev, info.st_ino)
