"""The default data folder, so that `HARNESS_DATA_DIR` is no longer required.

Order: `HARNESS_DATA_DIR` when set and not blank; else `~/ai-harness-data` when it is a folder
(the one 0.3.x documented: it holds the signed-in Edge profile and the HMAC key, so it is never
replaced by an empty one); else the per-user local folder:

- `$XDG_DATA_HOME/ai-harness`, when that variable holds an absolute path;
- else `%LOCALAPPDATA%\\ai-harness` (Windows; `Local` never roams);
- else `~/Library/Application Support/ai-harness` where that folder exists (macOS);
- else `~/.local/share/ai-harness` (Linux).

What decides is the environment and what exists, never the platform's name
(`tests/unit/test_portability.py`). Nothing is moved, copied or deleted. The value reaches the
rest of the harness as `HARNESS_DATA_DIR`, so every check on the data folder is the same.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from pathlib import Path

APP = "ai-harness"
DATA_VARIABLE = "HARNESS_DATA_DIR"
LEGACY_DATA_NAME = "ai-harness-data"

# The home folder of this process; a test replaces it (it never looks at a real one there).
home_folder: Callable[[], Path] = Path.home


def _absolute(environ: Mapping[str, str], name: str) -> Path | None:
    raw = (environ.get(name) or "").strip()
    if not raw or "\x00" in raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else None


def default_data_dir(environ: Mapping[str, str], home: Path) -> Path:
    """The per-user, local data folder: never a roaming or synced one by default."""
    base = _absolute(environ, "XDG_DATA_HOME") or _absolute(environ, "LOCALAPPDATA")
    if base is None:
        library = home / "Library" / "Application Support"
        base = library if library.is_dir() else home / ".local" / "share"
    return base / APP


def data_dir(environ: Mapping[str, str], home: Path) -> Path:
    """The data folder this command uses."""
    explicit = (environ.get(DATA_VARIABLE) or "").strip()
    if explicit:
        return Path(explicit)
    legacy = home / LEGACY_DATA_NAME
    if legacy.is_dir():
        return legacy
    return default_data_dir(environ, home)


def effective_environ(environ: Mapping[str, str], home: Path) -> dict[str, str]:
    """A copy of `environ` with `HARNESS_DATA_DIR` filled in when it is not set."""
    merged = dict(environ)
    merged[DATA_VARIABLE] = str(data_dir(environ, home))
    return merged


@contextlib.contextmanager
def applied(environ: MutableMapping[str, str], home: Path) -> Iterator[None]:
    """Set `HARNESS_DATA_DIR` for the time of one command when it is not set, and put the
    environment back afterwards (an in-process caller keeps its own)."""
    if (environ.get(DATA_VARIABLE) or "").strip():
        yield
        return
    previous = environ.get(DATA_VARIABLE)
    environ[DATA_VARIABLE] = str(data_dir(environ, home))
    try:
        yield
    finally:
        if previous is None:
            environ.pop(DATA_VARIABLE, None)
        else:
            environ[DATA_VARIABLE] = previous
