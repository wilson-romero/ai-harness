"""The pre-image `/undo` needs (workspace-write D9) and the change back to it (workspace-undo).

Before a change is published, `keep` writes `HARNESS_DATA_DIR/workspace-undo/<call_id>.json`:
the folder's keyed hash, the relative path, the kind, the old bytes in base64 (null for a new
file), the SHA-256 before and after, the mode and the time. The folder is owner-only (0700)
and the file is created owner-only (0600) with O_EXCL; on Windows both have the permissions
they inherit. Only the last `KEEP_LAST` are kept. Never in SQLite: it holds the person's text.

`/undo` (workspace-undo D2, D5, D6) reads one back with `load`, which refuses a copy that is
gone (`pre_image_missing`) or that is not its write's (`pre_image_invalid`: another format,
call or kind, old bytes that do not give their SHA-256, a path that does not give the keyed
hash of the write's row). `prepare_undo` then builds the `Change` from the file as it is now
to those bytes under the write rules and the read path again, and refuses a file that is not
the one the harness wrote (`changed_since_apply`). Nothing here asks or writes.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from harness.storage.private import FILE_MODE, private_dir
from harness.workspace.audit import path_hmac
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.paths import MAX_PATH_CHARS, Root, locate, read_located
from harness.workspace.rules import FILE_MAX_BYTES
from harness.workspace.write import (
    Change,
    _check_diff,
    _counts,
    _view,
    check_text,
    render_diff,
    writable_parts,
)

UNDO_DIR = "workspace-undo"
UNDO_FORMAT = "ai-harness/workspace-undo/1"
KEEP_LAST = 20
UNDO_DOMAIN = b"ai-harness/workspace-undo/v1\n"
# The largest pre-image `keep` can write (review of #56, finding 4): the base64 of a file at
# the cap, a path of MAX_PATH_CHARS characters each written as `\uXXXX\uXXXX` by
# `ensure_ascii` (12 bytes), and the other fields, whose own size is far under the margin.
PRE_IMAGE_MAX_BYTES = 4 * ((FILE_MAX_BYTES + 2) // 3) + 12 * MAX_PATH_CHARS + 4096
_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
_FLAGS = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
          | getattr(os, "O_BINARY", 0))


def undo_dir(data_dir: Path) -> Path:
    return data_dir / UNDO_DIR


def keep(data_dir: Path, call_id: str, change: Change, folder: str) -> Path:
    """Write the pre-image of `change`; `write_failed` (nothing published) if it cannot."""
    directory = undo_dir(data_dir)
    record = {
        "format": UNDO_FORMAT,
        "call_id": call_id,
        "folder": folder,
        "path": change.relative,
        "kind": change.kind,
        "before": (base64.b64encode(change.old_raw).decode("ascii")
                   if change.old_raw is not None else None),
        "before_sha256": change.old_sha256,
        "after_sha256": change.new_sha256,
        "mode": change.mode,
        "created_at": datetime.now(UTC).isoformat(),
    }
    data = json.dumps(record, sort_keys=True, ensure_ascii=True).encode("ascii")
    path = directory / f"{call_id}.json"
    try:
        private_dir(directory)
        fd = os.open(path, _FLAGS, FILE_MODE)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        raise WorkspaceRefused("write_failed", "the copy for undo cannot be saved; nothing "
                               "was written") from None
    prune(directory)
    return path


def prune(directory: Path) -> None:
    """Keep only the newest KEEP_LAST pre-images (by modification time, then name)."""
    try:
        entries = [entry for entry in os.scandir(directory)
                   if entry.name.endswith(".json") and entry.is_file(follow_symlinks=False)]
    except OSError:
        return
    entries.sort(key=lambda entry: (entry.stat(follow_symlinks=False).st_mtime_ns, entry.name))
    for entry in entries[:-KEEP_LAST]:
        try:
            os.unlink(entry.path)
        except OSError:
            pass


# -- /undo (workspace-undo) ----------------------------------------------------------------------


@dataclass(frozen=True)
class PreImage:
    call_id: str
    folder: str  # `server.folder_hmac` of the folder the write was in
    path: str
    kind: str
    before: bytes
    before_sha256: str
    after_sha256: str
    mode: int | None


def _invalid(detail: str) -> WorkspaceRefused:
    return WorkspaceRefused("pre_image_invalid", f"the copy for undo {detail}; nothing is "
                            "written")


def _read_record(path: Path) -> bytes:
    try:
        fd = os.open(path, _READ_FLAGS)
    except FileNotFoundError:
        raise WorkspaceRefused("pre_image_missing", "the copy for undo of this write is gone "
                               f"(only the last {KEEP_LAST} are kept); nothing is written") \
            from None
    except OSError:
        raise _invalid("cannot be opened") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _invalid("is not a regular file")
        chunks, size = [], 0
        while chunk := os.read(fd, 65536):
            chunks.append(chunk)
            size += len(chunk)
            if size > PRE_IMAGE_MAX_BYTES:
                raise _invalid("is larger than any copy the harness writes")
        return b"".join(chunks)
    except OSError:
        raise _invalid("cannot be read") from None
    finally:
        os.close(fd)


def created_path(data_dir: Path, call_id: str, *, key: bytes,
                 row_path_hmac: str | None) -> str | None:
    """The path a creation of this session wrote, from its own copy, only when the copy is the
    harness's, of a creation, and names the file its row's keyed hash names; else None. Used
    to say which created file `/undo` leaves in place (agent-by-default D6)."""
    try:
        record = json.loads(_read_record(undo_dir(data_dir) / f"{call_id}.json").decode("ascii"))
    except (WorkspaceRefused, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("format") != UNDO_FORMAT:
        return None
    relative = record.get("path")
    if record.get("call_id") != call_id or record.get("kind") != "create" or \
            not isinstance(relative, str) or row_path_hmac is None or \
            path_hmac(key, relative) != row_path_hmac:
        return None
    return relative


def _hex64(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        c in "0123456789abcdef" for c in value)


def load(data_dir: Path, call_id: str, *, key: bytes, row_path_hmac: str | None,
         row_old_bytes: int | None) -> PreImage:
    """The pre-image of the edit `call_id`, checked against its own fields and against its
    write's row: the path it names must give the row's keyed hash, and its old bytes the
    row's size (D5; review of #56, finding 7)."""
    raw = _read_record(undo_dir(data_dir) / f"{call_id}.json")
    try:
        record = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise _invalid("is not the JSON the harness writes") from None
    if not isinstance(record, dict) or record.get("format") != UNDO_FORMAT:
        raise _invalid("has another format")
    if record.get("call_id") != call_id:
        raise _invalid("belongs to another write")
    if record.get("kind") != "edit":
        raise _invalid("is not the copy of an edit")
    relative, folder = record.get("path"), record.get("folder")
    if not isinstance(relative, str) or not _hex64(folder):
        raise _invalid("has no path or folder")
    if row_path_hmac is None or path_hmac(key, relative) != row_path_hmac:
        raise _invalid("names another file than its write")
    encoded = record.get("before")
    if not isinstance(encoded, str):
        raise _invalid("has no old bytes")
    try:
        before = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise _invalid("has old bytes that do not decode") from None
    before_sha, after_sha = record.get("before_sha256"), record.get("after_sha256")
    if not _hex64(before_sha) or hashlib.sha256(before).hexdigest() != before_sha:
        raise _invalid("has old bytes that are not the ones it recorded")
    if not _hex64(after_sha):
        raise _invalid("has no SHA-256 of what was written")
    if row_old_bytes != len(before):
        raise _invalid("has old bytes of another size than its write recorded")
    mode = record.get("mode")
    if mode is not None and (not isinstance(mode, int) or isinstance(mode, bool)):
        raise _invalid("has a mode that is not a number")
    return PreImage(call_id, folder, relative, "edit", before, before_sha, after_sha, mode)


def _gone() -> WorkspaceRefused:
    return WorkspaceRefused("changed_since_apply", "the file is gone since the harness wrote "
                            "it; /undo does not create it again")


def prepare_undo(root: Root, pre: PreImage) -> Change:
    """The change from the file as it is now back to the pre-image (D5 steps 5-7): the write
    rules and the read path again, and the file must still be what the harness wrote. The
    lines that come back are the file's own earlier bytes: they are written back as they were,
    even with a tab, another Unicode form or a bidirectional character, and the box shows
    every such character as `<U+XXXX>` (D2, revised after the review of #56, finding 5).
    Nothing is written."""
    parts = writable_parts(pre.path)
    try:
        located = locate(root, parts)
    except WorkspaceRefused as refused:
        if refused.code == "not_found":
            raise _gone() from None
        raise
    raw = read_located(root, located)
    if hashlib.sha256(raw).hexdigest() != pre.after_sha256:
        raise WorkspaceRefused("changed_since_apply", "the file changed since the harness "
                               "wrote it; /undo never overwrites that change")
    info = located.info
    if not info.st_mode & stat.S_IWUSR:
        raise WorkspaceRefused("read_only", "the file is read-only; its mode is not changed")
    view = _view(raw)[0]
    new_view, style, bom = _view(pre.before)
    check_text(new_view)  # no credential comes back (the read rules refuse one already)
    diff = render_diff(located.relative, view, new_view)
    _check_diff(diff)
    plus, minus = _counts(diff)
    if not plus and not minus:
        raise WorkspaceRefused("no_change", "the file is already as it was before the write")
    folder = os.lstat(located.path.parent)
    return Change("edit", located.relative, parts, (folder.st_dev, folder.st_ino), raw,
                  (info.st_dev, info.st_ino), pre.before, stat.S_IMODE(info.st_mode) & 0o777,
                  style, bom, new_view.endswith("\n") or new_view == "", diff, plus, minus)


def undo_hash(change: Change, *, session: str, target: str, folder: str) -> str:
    """What the approval of one `/undo` binds (D2): its own domain, so that no write's
    approval is ever an undo's, and the write it undoes."""
    data = {
        "format": UNDO_FORMAT,
        "session": session,
        "undoes": target,
        "folder": folder,
        "path": change.relative,
        "old_sha256": change.old_sha256,
        "new_sha256": change.new_sha256,
        "new_bytes": len(change.new_raw),
        "mode": change.mode,
        "newline": change.newline,
        "bom": change.bom,
        "final_newline": change.final_newline,
        "shown_sha256": change.diff_sha256,
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(UNDO_DOMAIN + canonical.encode("utf-8")).hexdigest()
