"""A bare program name looked up by hand (code-run D2), shared by `/run` (`run.py`) and the
conversation's clipboard tool (`harness/shell/clipboard.py`, shell-tui D7).

Kept apart from `run.py` so that the clipboard does not import the MCP SDK `run.py` starts
its processes with: the command line imports the SDK only for its MCP commands
(`tests/security/test_mcp_structure.py`).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path


def find_on_path(word: str, *, entries: tuple[str, ...], pathext: str) -> Path | None:
    """A bare program name looked up by hand in `entries` (absolute folders, in order), with
    the extensions of `pathext` (the PATHEXT frozen at start; empty where there is none). Never
    the current directory and never the live environment. A hit is a regular file with the
    execute permission whose folder is one of `entries`."""
    if not word or "/" in word or "\\" in word or word in (".", ".."):
        return None
    extensions = [ext for ext in pathext.split(";") if ext] if pathext else []  # always ";"
    if extensions and not any(word.casefold().endswith(ext.casefold()) for ext in extensions):
        names = [word + ext for ext in extensions]
    else:
        names = [word]
    for entry in entries:
        folder = Path(entry)
        if not folder.is_absolute():
            continue
        for name in names:
            candidate = folder / name
            try:
                info = os.stat(candidate)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and os.access(candidate, os.X_OK) and \
                    candidate.parent == folder:
                return candidate
    return None
