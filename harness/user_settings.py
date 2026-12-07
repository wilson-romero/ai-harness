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

`HARNESS_COPILOT_URL` gets the same treatment: when it is not set, the public chat address of
Microsoft 365 Copilot (the one docs/runbook/copilot.md documents); the variable still wins.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from pathlib import Path

APP = "ai-harness"
DATA_VARIABLE = "HARNESS_DATA_DIR"
LEGACY_DATA_NAME = "ai-harness-data"
URL_VARIABLE = "HARNESS_COPILOT_URL"
# The chat path, not the host's root (the root shows the guest page). A test replaces it.
DEFAULT_COPILOT_URL = "https://copilot.cloud.microsoft/chat"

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
    """A copy of `environ` with `HARNESS_DATA_DIR` and `HARNESS_COPILOT_URL` filled in when
    they are not set."""
    merged = dict(environ)
    merged[DATA_VARIABLE] = str(data_dir(environ, home))
    if not (environ.get(URL_VARIABLE) or "").strip():
        merged[URL_VARIABLE] = DEFAULT_COPILOT_URL
    return merged


@contextlib.contextmanager
def applied(environ: MutableMapping[str, str], home: Path) -> Iterator[None]:
    """Set `HARNESS_DATA_DIR` and `HARNESS_COPILOT_URL` for the time of one command when they
    are not set, and put the environment back afterwards (an in-process caller keeps its own)."""
    names = (DATA_VARIABLE, URL_VARIABLE)
    missing = [name for name in names if not (environ.get(name) or "").strip()]
    filled = effective_environ(environ, home)
    previous = {name: environ.get(name) for name in missing}
    environ.update({name: filled[name] for name in missing})
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                environ.pop(name, None)
            else:
                environ[name] = value
