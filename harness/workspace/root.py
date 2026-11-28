"""Choosing the work folder (workspace-tools D1, B1-1, B1-2).

A folder is refused when it is a network or device path (it starts with two separators: a
UNC share, a device path, `//x`), is not absolute, is itself a link or a junction, is not a directory, or when its
resolved form is, is inside or contains the harness's repository, the data directory or the
vault; when it is or contains the home folder; when it is a file-system root; and when it is a
mount point (its st_dev differs from its parent's). Containment is decided three ways, and any
"yes" refuses the folder:

- by names (NFC and casefolded parts of the resolved paths);
- by identity (st_dev, st_ino) of every ancestor;
- by a second path (review of d0a65d8, finding 1): the same directories can be reachable under
  another name, which neither of the two above sees. On macOS `/System/Volumes/Data/Users` is
  `/Users` (an APFS firmlink: same st_dev and st_ino, and `/System/Volumes/Data` has the same
  st_dev as `/`, so it is no mount point by st_dev either); on Linux a bind mount does the
  same. So the candidate and its subfolders down to `MIRROR_SEARCH_DEPTH` levels are searched,
  without following links, for each tail of a protected folder's path (`Users/<name>/...`,
  `<name>/...`, ...) whose identity is the protected folder's, walking every name of the tail
  without following a link. The search is a protection, so it fails safe: past
  `MIRROR_SEARCH_ENTRIES` entries or `MIRROR_SEARCH_SECONDS` seconds it refuses the folder
  (`too_large_to_check`) instead of accepting what it did not see (design B1-7).

The home folder is read from the `environ` given, never from this process's variables: every
absolute folder that `HOME`, `USERPROFILE` or `HOMEDRIVE` + `HOMEPATH` names is protected. So
is the one the operating system reports for this user (`pwd`, where it exists; on Windows
there is no account database, and the variables are the only source), so that overriding
`HOME` does not unprotect the real one. When no source names one the rule cannot be checked,
so every folder is refused (`home_unknown`). The operating system's folders are refused when
the candidate is or contains one: the ones the environment names (`SystemRoot`, `windir`,
`ProgramFiles`, ...) and the fixed POSIX ones (`SYSTEM_PATHS`), each only when it exists. No
branch by platform: what exists decides.
"""

from __future__ import annotations

import os
import stat
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path

import harness
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.paths import Root, fold, is_link

HARNESS_REPO = Path(harness.__file__).resolve().parent.parent
_LABELS = {"harness_repo": "the harness's repository", "data_dir": "the data directory",
           "vault": "the vault", "home": "the home folder",
           "system_folder": "a folder of the operating system"}


def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError:
        return Path(os.path.abspath(path))


def _folded_parts(path: Path) -> tuple[str, ...]:
    return tuple(fold(part) for part in path.parts)


def _inside_by_name(inner: Path, outer: Path) -> bool:
    a, b = _folded_parts(inner), _folded_parts(outer)
    return len(a) >= len(b) and a[: len(b)] == b


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (info.st_dev, info.st_ino)


def _ancestor_identities(path: Path) -> set[tuple[int, int]]:
    found = set()
    for each in (path, *path.parents):
        identity = _identity(each)
        if identity is not None:
            found.add(identity)
    return found


def _overlaps(candidate: Path, protected: Path) -> bool:
    """`candidate` is, is inside or contains `protected`, by name or by identity."""
    if _inside_by_name(candidate, protected) or _inside_by_name(protected, candidate):
        return True
    mine, theirs = _identity(candidate), _identity(protected)
    if theirs is not None and theirs in _ancestor_identities(candidate):
        return True
    return mine is not None and mine in _ancestor_identities(protected)


# How far and how wide the search for a second path goes (B1-6, B1-7). `/System` reaches the
# repository through `Volumes/Data/Users/...`: the tail's first name is found two levels down.
# Three levels of folders are listed (the candidate, its subfolders and theirs), and every
# entry listed counts, files too; past either bound the folder is refused. 1 000 000 entries
# (owner decision after the review of windows-parity-5): a node_modules of 1 200 packages of
# 90 entries (about 109 000 listed) is accepted.
MIRROR_SEARCH_DEPTH = 2
MIRROR_SEARCH_ENTRIES = 1_000_000
MIRROR_SEARCH_SECONDS = 5.0
# The clock of that bound; a test replaces it.
clock: Callable[[], float] = time.monotonic
_SEPARATORS = "/\\"


class _Budget:
    """What the search may still list, in entries and in time. Spent past either, it refuses."""

    def __init__(self) -> None:
        self.left = MIRROR_SEARCH_ENTRIES
        self.deadline = clock() + MIRROR_SEARCH_SECONDS

    def spend(self) -> None:
        self.left -= 1
        if self.left < 0 or clock() > self.deadline:
            raise WorkspaceRefused(
                "too_large_to_check",
                "the work folder is too large to check for a second path to the protected "
                f"folders (more than {MIRROR_SEARCH_ENTRIES} entries listed in it, its "
                "subfolders and theirs: three levels of folders, or more than "
                f"{MIRROR_SEARCH_SECONDS:g} s); choose the project folder itself")


def _scandir(folder: Path) -> Iterator[os.DirEntry]:
    with os.scandir(folder) as entries:
        yield from entries


# How the search lists a folder; a test replaces it (to count entries without building them).
list_folder: Callable[[Path], Iterable[os.DirEntry]] = _scandir


def _children(folder: Path, budget: _Budget) -> list[os.DirEntry]:
    found = []
    try:
        for entry in list_folder(folder):
            budget.spend()
            found.append(entry)
    except OSError:
        return []
    return sorted(found, key=lambda entry: entry.name)


def _reached(folder: Path, tail: tuple[str, ...]) -> tuple[int, int] | None:
    """The identity of `folder/<tail>`, walked name by name without following a link: a link
    or a junction anywhere in the tail reaches nothing (a link is not a second path, and the
    tools never follow one)."""
    path = folder
    for name in tail:
        path = path / name
        try:
            info = os.lstat(path)
        except OSError:
            return None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or is_link(path):
            return None
    return _identity(path)


def _real_folder(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir(follow_symlinks=False) and not is_link(Path(entry.path))
    except OSError:
        return False


def _second_path(candidate: Path, protected: list[tuple[str, Path]]) -> str | None:
    """The code of a protected folder that the candidate reaches under another name: a path
    `D/<tail>` where D is the candidate or one of its subfolders and <tail> is the end of the
    protected folder's own path, with the protected folder's identity."""
    tails: dict[str, list[tuple[tuple[str, ...], tuple[int, int], str]]] = {}
    for code, folder in protected:
        identity = _identity(folder)
        if identity is None:
            continue
        parts = folder.parts[1:]  # without the anchor
        for start in range(len(parts)):
            tail = parts[start:]
            tails.setdefault(fold(tail[0]), []).append((tail, identity, code))
    if not tails:
        return None
    budget = _Budget()
    pending = deque([(candidate, 0)])
    while pending:
        folder, level = pending.popleft()
        for entry in _children(folder, budget):
            if not _real_folder(entry):
                continue
            for tail, identity, code in tails.get(fold(entry.name), ()):
                if _reached(folder, tail) == identity:
                    return code
            if level < MIRROR_SEARCH_DEPTH:
                pending.append((Path(entry.path), level + 1))
    return None


def _network_or_device(text: str) -> bool:
    """A path that starts with two separators, `/` or `\\` in any mix: a UNC share
    (`\\\\server\\share`, `\\\\localhost\\C$`), a device path (`\\\\?\\GLOBALROOT\\...`,
    `\\\\.\\...`) or `//x`. Through them the same volume is reachable under another name, so
    none is a work folder. The long form of a local drive (`\\\\?\\C:\\...`, which `resolve`
    may give for a long path on Windows) is not one."""
    if len(text) < 2 or text[0] not in _SEPARATORS or text[1] not in _SEPARATORS:
        return False
    rest = text[2:]
    return not (len(rest) >= 4 and rest[0] == "?" and rest[1] in _SEPARATORS
                and rest[2].isascii() and rest[2].isalpha() and rest[3] == ":")


def _contains(candidate: Path, inner: Path) -> bool:
    """`candidate` contains `inner`, by name or by identity of `inner`'s ancestors."""
    if _inside_by_name(inner, candidate):
        return True
    mine = _identity(candidate)
    return mine is not None and mine in _ancestor_identities(inner)


def _same(candidate: Path, other: Path) -> bool:
    if _folded_parts(candidate) == _folded_parts(other):
        return True
    mine = _identity(candidate)
    return mine is not None and mine == _identity(other)


def protected_folders(data_dir: Path, environ: Mapping[str, str]) -> list[tuple[str, Path]]:
    folders = [("harness_repo", HARNESS_REPO), ("data_dir", _resolved(data_dir))]
    vault = (environ.get("HARNESS_VAULT_ROOT") or "").strip()
    if vault:
        folders.append(("vault", _resolved(Path(vault))))
    return folders


# The home folder, as the environment given names it (Python's own lookup reads HOME on POSIX
# and USERPROFILE, then HOMEDRIVE + HOMEPATH, on Windows): every absolute one is protected.
HOME_VARIABLES = ("HOME", "USERPROFILE")

# The account database of POSIX (`pwd`); Windows has none, and there the variables are the
# only source. Imported only where it exists: what exists decides, no branch by platform.
try:
    import pwd
except ImportError:
    pwd = None


def _account_home() -> str:
    """The home folder the operating system reports for this process's user, from the account
    database, or "" where it reports none: no `pwd` module, no `os.getuid`, or a uid without an
    entry. It never raises."""
    try:
        return pwd.getpwuid(os.getuid()).pw_dir  # type: ignore[union-attr]
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        return ""


# That lookup; a test replaces it.
account_home: Callable[[], object] = _account_home


def _reported_home() -> str:
    """What `account_home` gives, as text, or "" when it gives nothing usable or raises."""
    try:
        text = account_home()
    except Exception:  # a protection's extra source: a failing lookup only adds nothing
        return ""
    return text.strip() if isinstance(text, str) else ""


# The operating system's folders: the ones the environment names, then the fixed POSIX ones.
# A folder that is or contains one is refused; one inside them is not (`/usr/local/src`,
# `C:\\ProgramData\\x`, the temporary folders under `/var`).
SYSTEM_VARIABLES = ("SystemRoot", "windir", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")
SYSTEM_PATHS = ("/bin", "/sbin", "/usr", "/etc", "/var", "/lib", "/lib32", "/lib64", "/libx32",
                "/boot", "/dev", "/proc", "/sys", "/System", "/Library")


def _variable(environ: Mapping[str, str], name: str) -> str:
    """A variable by name, in any case (Windows keeps them upper-cased in `os.environ`)."""
    value = environ.get(name)
    if value is None:
        wanted = name.casefold()
        value = next((v for k, v in environ.items() if k.casefold() == wanted), None)
    return (value or "").strip()


def _named_folders(texts: list[str]) -> list[Path]:
    found: list[Path] = []
    for text in texts:
        if text and "\x00" not in text and Path(text).is_absolute():
            folder = _resolved(Path(text))
            if folder not in found:
                found.append(folder)
    return found


def home_folders(environ: Mapping[str, str]) -> list[Path]:
    """Every home folder the environment names, and the one the operating system reports for
    this user; `WorkspaceRefused` (`home_unknown`) if no source names one."""
    texts = [_variable(environ, name) for name in HOME_VARIABLES]
    drive, rest = _variable(environ, "HOMEDRIVE"), _variable(environ, "HOMEPATH")
    if drive and rest:
        texts.append(drive + rest)
    texts.append(_reported_home())
    found = _named_folders(texts)
    if not found:
        raise WorkspaceRefused("home_unknown", "the home folder cannot be determined (the "
                                               "environment names no HOME or USERPROFILE and "
                                               "the system reports none), so the rule that "
                                               "protects it cannot be checked")
    return found


def system_folders(environ: Mapping[str, str]) -> list[Path]:
    """The operating system's folders that exist here."""
    texts = [_variable(environ, name) for name in SYSTEM_VARIABLES] + list(SYSTEM_PATHS)
    return [folder for folder in _named_folders(texts) if _identity(folder) is not None]


def check_root(raw: str, *, data_dir: Path, environ: Mapping[str, str]) -> Root:
    """The accepted work folder, or `WorkspaceRefused` with the first rule it breaks."""
    if raw and _network_or_device(raw):
        raise WorkspaceRefused("device_path", "a network share or a device path is not a work "
                                              "folder; choose a folder of a local drive")
    if not raw or "\x00" in raw or not Path(raw).is_absolute():
        raise WorkspaceRefused("not_absolute", "the work folder must be an absolute path")
    given = Path(raw)
    try:
        info = os.lstat(given)
    except OSError:
        raise WorkspaceRefused("root_not_found", "the work folder does not exist") from None
    if stat.S_ISLNK(info.st_mode) or is_link(given):
        raise WorkspaceRefused("link", "the work folder must not be a link or a junction")
    if not stat.S_ISDIR(info.st_mode):
        raise WorkspaceRefused("not_a_directory", "the work folder must be a folder")
    try:
        resolved = given.resolve(strict=True)
    except OSError:
        raise WorkspaceRefused("root_not_found", "the work folder cannot be resolved") from None
    if _network_or_device(str(resolved)):
        raise WorkspaceRefused("device_path", "the work folder resolves to a network share or a "
                                              "device path; choose a folder of a local drive")
    protected = protected_folders(data_dir, environ)
    for code, folder in protected:
        if _overlaps(resolved, folder):
            raise WorkspaceRefused(code, "the work folder must not be, be inside or contain "
                                         f"{_LABELS[code]}")
    if resolved.parent == resolved:
        raise WorkspaceRefused("filesystem_root", "a file-system root is not a work folder")
    homes = home_folders(environ)
    for home in homes:
        if _same(resolved, home) or _contains(resolved, home):
            raise WorkspaceRefused("home", "choose a folder inside your home folder, not the "
                                           "home folder itself or one that contains it")
    systems = system_folders(environ)
    for folder in systems:
        if _same(resolved, folder) or _contains(resolved, folder):
            raise WorkspaceRefused("system_folder", "the work folder must not be or contain a "
                                                    "folder of the operating system")
    reached = _second_path(resolved, [*protected, *(("home", home) for home in homes),
                                      *(("system_folder", folder) for folder in systems)])
    if reached is not None:
        raise WorkspaceRefused(reached, f"the work folder reaches {_LABELS[reached]} under "
                                        "another path (a mirror of the same folders)")
    mine, parent = _identity(resolved), _identity(resolved.parent)
    if mine is not None and parent is not None and mine[0] != parent[0]:
        raise WorkspaceRefused("mount_point", "the work folder is a mount point (a volume of its "
                                              "own); choose a folder inside it")
    final = os.stat(resolved)
    return Root(resolved, final.st_dev, final.st_ino)
