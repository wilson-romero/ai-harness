"""The pre-image a later `/undo` needs (workspace-write D9; the command itself is slice B4).

Before a change is published, `keep` writes `HARNESS_DATA_DIR/workspace-undo/<call_id>.json`:
the folder's keyed hash, the relative path, the kind, the old bytes in base64 (null for a new
file), the SHA-256 before and after, the mode and the time. The folder is owner-only (0700)
and the file is created owner-only (0600) with O_EXCL; on Windows both have the permissions
they inherit. Only the last `KEEP_LAST` are kept. Never in SQLite: it holds the person's text.
"""

from __future__ import annotations

import base64
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from harness.storage.private import FILE_MODE, private_dir
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.write import Change

UNDO_DIR = "workspace-undo"
UNDO_FORMAT = "ai-harness/workspace-undo/1"
KEEP_LAST = 20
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
