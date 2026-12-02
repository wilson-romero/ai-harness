"""Decision notes, and the one writer of the harness in the vault (decision-notes D4-D8,
memory-remember D2).

What is here: the identifier and file name of a decision (pure), the deterministic render of
the note (pure), the confined look at a note folder shared by `prepare`, `apply` and
`reconcile`, and the writer. The writer never replaces anything: it writes a hidden temporary
file with exclusive creation and publishes it with a hard link, which fails if the final name
exists, of whatever kind (D6). It writes only in the closed list of folders `NOTE_FOLDERS`:
`Decisiones/` (a decision) and `Memoria-CC/` (a note of `/remember`), both after a box; and,
with `write_capture`, the capture of a turn, with no box (memory-capture D6, owner decision),
only in `projects/<project>/sessions/` or `daily/` under a capture's own name; and, with
`write_digest`, the digest of a closed session, with no box either (memory-curator D8, slice
D2), only directly in that capture folder, already there, under a digest's own name. It is
the only module of
`harness/memory/` exempted from the no-writes allowlist, and only for the primitives listed in
that test (D9). Nothing used by the read-only `memory …` commands imports it. The slug and the
escaping live in `note_text.py`, re-exported here under their old names.
"""

from __future__ import annotations

import hashlib
import os
import stat
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from harness.memory.note_text import (  # noqa: F401 - re-exported: the names tests use
    INERT_REPLACEMENTS,
    SLUG_MAX_CHARS,
    block as _block,
    escape_line as _escape_line,
    inline as _inline,
    make_inert,
    slug_for,
)
from harness.memory.notes import decode, parse_frontmatter
from harness.memory.paths import (
    FILE_MAX_BYTES,
    WALK_MAX_FILES,
    SkippedRead,
    VaultFile,
    is_safe_file_name,
    is_within,
    read_vault_file,
    validate_project_slug,
)
from harness.memory.capture import (
    DIGEST_MAX_BYTES,
    capture_folder,
    is_capture_name,
    is_digest_name,
)
from harness.memory.remember import MEMORY_DIR, is_memory_id

DECISIONS_DIR = "Decisiones"
ID_DOMAIN = "ai-harness/decision/v1\n"
ID_PREFIX = "dec-"
ID_HEX_CHARS = 16
SLUG_FALLBACK = "decision"
NOTE_SUFFIX = ".md"
TEMP_PREFIX = ".harness-"
TEMP_SUFFIX = ".tmp"
_HEX = frozenset("0123456789abcdef")


class DecisionRefused(Exception):
    """A controlled refusal: nothing was written. `code` is stable and stored."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class DecisionUncertain(Exception):
    """The note may be published: the link was created, or may have been, and something after
    it failed. Never a refusal: the engine leaves the step `uncertain` and `reconcile` decides."""


@dataclass(frozen=True)
class DecisionFields:
    """The validated decision, already cleaned and redacted by the caller."""

    title: str
    context: str
    decision: str
    alternatives: tuple[str, ...]
    consequences: tuple[str, ...]
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class Provenance:
    skill_name: str
    skill_version: str
    skill_sha256: str
    run_id: str
    memory_notes: tuple[tuple[str, str], ...]  # (relative path, sha256), as in request_context
    source_bytes: int
    source_sha256: str
    redactions: int


# -- identifier, slug and name (D4) -------------------------------------------------------------


def normalise_title(title: str) -> str:
    """NFKC, `casefold()`, whitespace collapsed and trimmed: what identifies a decision."""
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())


def decision_id(project_slug: str, title: str) -> str:
    validate_project_slug(project_slug)
    digest = hashlib.sha256(
        f"{ID_DOMAIN}{project_slug}\n{normalise_title(title)}".encode("utf-8")
    ).hexdigest()
    return ID_PREFIX + digest[:ID_HEX_CHARS]


def is_decision_id(raw: str) -> bool:
    body = raw[len(ID_PREFIX):]
    return raw.startswith(ID_PREFIX) and len(body) == ID_HEX_CHARS and set(body) <= _HEX


def decision_file_name(day: date, title: str, ident: str) -> str:
    if not is_decision_id(ident):
        raise ValueError(f"not a decision identifier: {ident!r}")
    name = f"{day.isoformat()}-{slug_for(title)}-{ident[len(ID_PREFIX):][:8]}{NOTE_SUFFIX}"
    if not is_safe_file_name(name):  # cannot happen with the slug rules; checked anyway
        raise ValueError(f"unsafe decision file name {name!r}")
    return name


def temp_name_for(run_id: str, step: str) -> str:
    name = f"{TEMP_PREFIX}{run_id}-{step}{TEMP_SUFFIX}"
    if not is_safe_file_name(name):
        raise ValueError(f"unsafe temporary file name {name!r}")
    return name


# -- render (D5) --------------------------------------------------------------------------------


def _items(items: tuple[str, ...]) -> str:
    return "\n".join(f"- {_inline(item)}" for item in items if item.strip())


def render_note(fields: DecisionFields, project_slug: str, day: date,
                provenance: Provenance) -> str:
    """The whole note, as text with `\\n` line ends. Same inputs, same bytes."""
    ident = decision_id(project_slug, fields.title)
    when = day.isoformat()
    notes = ", ".join(f"{_inline(path)} (sha256 {digest[:8]})"
                      for path, digest in provenance.memory_notes) or "ninguna"
    lines = [
        "---",
        "type: decision",
        f"decision_id: {ident}",
        f"project_slug: {project_slug}",
        "status: accepted",
        f"created: {when}",
        f"updated: {when}",
        f"tags: [decision, {project_slug}]",
        "source: ai-harness",
        f"skill: {provenance.skill_name}@{provenance.skill_version}",
        f"run_id: {provenance.run_id}",
        "---",
        f"# {_inline(fields.title)}",
        "",
        "## Contexto",
        "",
        _block(fields.context),
        "",
        "## Decisión",
        "",
        _block(fields.decision),
        "",
        "## Alternativas consideradas",
        "",
        _items(fields.alternatives) or "Ninguna declarada.",
        "",
        "## Consecuencias",
        "",
        _items(fields.consequences) or "Ninguna declarada.",
        "",
        "## Supuestos",
        "",
        _items(fields.assumptions) or "Ninguno declarado.",
        "",
        "## Procedencia",
        "",
        f"- Skill {provenance.skill_name} {provenance.skill_version} "
        f"(sha256 {provenance.skill_sha256[:8]}), ejecución {provenance.run_id}.",
        f"- Notas de memoria consultadas: {notes}.",
        f"- Fuente: {provenance.source_bytes} bytes (sha256 {provenance.source_sha256[:8]}).",
        f"- Credenciales enmascaradas: {provenance.redactions}.",
        "",
    ]
    return "\n".join(lines)


# -- the confined look at a note folder (D3, D8) ------------------------------------------------

# The closed list of folders the writer may create a note in, directly under the vault root:
# folder -> (the identifier field of its notes, how an identifier looks, the duplicate code).
NOTE_FOLDERS = {
    DECISIONS_DIR: ("decision_id", is_decision_id, "duplicate_decision"),
    MEMORY_DIR: ("memory_id", is_memory_id, "duplicate_memory"),
}


def inspect_decisions_dir(root: Path) -> Path | None:
    return inspect_note_dir(root, DECISIONS_DIR)


def inspect_note_dir(root: Path, folder_name: str) -> Path | None:
    """`root/<folder_name>` if it is a real directory inside the real root; None if missing.

    `root` is the resolved vault root and `folder_name` one of `NOTE_FOLDERS`. A link, a
    junction, anything that is not a directory, a folder whose resolved path is not exactly
    `root/<folder_name>`, or a folder whose name only differs in case, is refused. Nothing is
    created here.
    """
    if folder_name not in NOTE_FOLDERS:
        raise DecisionRefused("unsafe_target", "the harness writes no note in that folder")
    try:
        names = os.listdir(root)
    except OSError:
        raise DecisionRefused("unsafe_target", "the vault root cannot be listed") from None
    variants = [name for name in names if name.casefold() == folder_name.casefold()]
    if not variants:
        return None
    if variants != [folder_name]:
        raise DecisionRefused(
            "unsafe_target", f"the vault has a folder named like {folder_name}/ in other case")
    folder = root / folder_name
    _check_real_dir(root, folder)
    return folder


def _check_real_dir(root: Path, folder: Path) -> None:
    refused = DecisionRefused(
        "unsafe_target",
        f"{folder.name}/ is a link, a junction or not a real folder inside the vault",
    )
    try:
        info = folder.lstat()
        if folder.is_symlink() or folder.is_junction() or not stat.S_ISDIR(info.st_mode):
            raise refused
        real = folder.resolve(strict=True)
    except OSError:
        raise refused from None
    if real != root / folder.name or not is_within(real, root):
        raise refused


def find_decision_notes(folder: Path, ident: str) -> list[tuple[str, str]]:
    return find_notes(folder, ident, "decision_id")


def find_notes(folder: Path, ident: str, field: str) -> list[tuple[str, str]]:
    """(file name, sha256) of each Markdown note directly in `folder` whose `field` is `ident`.

    Same rules as the confined walk (no links, no hidden files, regular files of at most
    1 MiB, read through the identity-checked reader, at most WALK_MAX_FILES names), except that
    a file with more than one hard link is still looked at: missing a duplicate is worse here.
    """
    found: list[tuple[str, str]] = []
    try:
        names = sorted(os.listdir(folder))[:WALK_MAX_FILES]
    except OSError:
        raise DecisionRefused("unsafe_target", f"{folder.name}/ cannot be listed") from None
    for name in names:
        if name.startswith(".") or not name.endswith(NOTE_SUFFIX):
            continue
        entry = folder / name
        try:
            if entry.is_symlink() or entry.is_junction():
                continue
            info = entry.lstat()
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_size > FILE_MAX_BYTES:
            continue
        file = VaultFile(entry, f"{folder.name}/{name}", info.st_size, info.st_dev,
                         info.st_ino)
        try:
            raw = read_vault_file(file)
        except SkippedRead:
            continue
        frontmatter, _ = parse_frontmatter(decode(raw))
        if frontmatter.syntax_ok and frontmatter.fields.get(field) == ident:
            found.append((name, hashlib.sha256(raw).hexdigest()))
    return found


# -- the writer (D6) and the reconciliation (D7) ------------------------------------------------


def write_decision(root: Path, name: str, data: bytes, temp_name: str, ident: str) -> str:
    """Write a new note `Decisiones/<name>` with exactly `data`; return its relative path."""
    return write_note(root, DECISIONS_DIR, name, data, temp_name, ident)


def write_note(root: Path, folder_name: str, name: str, data: bytes, temp_name: str,
               ident: str) -> str:
    """Write a new note `<folder_name>/<name>` with exactly `data`; return its relative path.

    `folder_name` is one of `NOTE_FOLDERS` and `ident` the note's identifier of that folder's
    kind. The caller has consumed the approval (and, for a decision, holds the vault lock).
    Refuses (DecisionRefused) rather than replace, follow a link or leave its temporary file
    behind; a note with the same identifier already in the folder is that folder's duplicate.
    """
    if folder_name not in NOTE_FOLDERS:
        raise DecisionRefused("unsafe_target", "the harness writes no note in that folder")
    field, is_ident, duplicate = NOTE_FOLDERS[folder_name]
    if not (is_safe_file_name(name) and name.endswith(NOTE_SUFFIX) and not name.startswith(".")):
        raise DecisionRefused("unsafe_target", "the note name is not a safe file name")
    if not (is_safe_file_name(temp_name) and temp_name.startswith(TEMP_PREFIX)):
        raise DecisionRefused("unsafe_target", "the temporary name is not a safe hidden name")
    if not is_ident(ident):
        raise DecisionRefused("unsafe_target", f"not an identifier of {folder_name}/")
    folder = inspect_note_dir(root, folder_name)
    if folder is None:
        try:
            os.mkdir(root / folder_name)
        except FileExistsError:
            pass
        except OSError:
            raise DecisionRefused("write_failed", f"{folder_name}/ cannot be created") from None
        folder = inspect_note_dir(root, folder_name)
        if folder is None:
            raise DecisionRefused("write_failed", f"{folder_name}/ disappeared")
    target = folder / name
    if _exists(target):
        raise DecisionRefused("conflict", f"{folder_name}/{name} already exists")
    existing = find_notes(folder, ident, field)
    if existing:
        what = "decision" if folder_name == DECISIONS_DIR else "note"
        raise DecisionRefused(duplicate,
                              f"{what} already recorded in {folder_name}/{existing[0][0]}")
    temp = folder / temp_name
    identity = _write_temp(temp, data)
    try:
        _publish(folder, temp, target, identity)
    except (DecisionRefused, DecisionUncertain):
        _drop_temp(temp)  # never raises; a temporary file left behind is reconcile's
        raise
    if not _drop_temp(temp):
        # Published, but with two links the memory skips the note: `reconcile` retries.
        raise DecisionUncertain(
            f"the note is published but its temporary file {folder_name}/{temp_name} cannot be "
            "removed (another program may hold it open)")
    return f"{folder_name}/{name}"


# -- the capture of a turn (memory-capture D6) ----------------------------------------------------


def write_capture(root: Path, project: str | None, name: str, data: bytes,
                  temp_name: str) -> str:
    """Write a NEW capture note `<capture_folder(project)>/<name>` with exactly `data`; return
    its relative path. The one write of the harness in the vault that no box precedes
    (memory-capture D6, owner decision 1): only in `projects/<project>/sessions/harness/` or
    `daily/harness/` of the real root (review of #75, M2-M4), only under a capture's own name,
    never replacing anything.

    Every folder on the way must be exactly the name its parent lists (no other case), a real
    directory (no link, no junction) whose real path is exactly the expected one. `projects/`
    and the project's folder must exist; `sessions/`, `daily/` and their `harness/` are
    created when missing, one at a time, each checked again after its `mkdir`. The folder is
    checked once more after the temporary file is created and before any byte is written in
    it (review of #75, B5). Refuses (DecisionRefused) rather than replace, follow a link or
    leave its temporary file behind; DecisionUncertain once the name may be published.
    """
    try:
        parts = capture_folder(project)
    except ValueError:
        raise DecisionRefused("unsafe_target", "the capture's project is not a project slug"
                              ) from None
    if not is_capture_name(name):
        raise DecisionRefused("unsafe_target", "the name is not the name of a capture")
    if not (is_safe_file_name(temp_name) and temp_name.startswith(TEMP_PREFIX)
            and temp_name.endswith(TEMP_SUFFIX)):
        raise DecisionRefused("unsafe_target", "the temporary name is not a safe hidden name")
    folder = _capture_dir(root, parts)
    for _ in range(_CREATABLE):  # sessions/ or daily/, then harness/
        if isinstance(folder, Path):
            break
        missing = parts[:folder + 1]
        try:
            os.mkdir(root.joinpath(*missing))
        except FileExistsError:
            pass
        except OSError:
            raise DecisionRefused("write_failed", f"{'/'.join(missing)}/ cannot be created"
                                  ) from None
        again = _capture_dir(root, parts)
        if not isinstance(again, Path) and again <= folder:
            raise DecisionRefused("write_failed", f"{'/'.join(missing)}/ disappeared")
        folder = again
    if not isinstance(folder, Path):
        raise DecisionRefused("write_failed", f"{'/'.join(parts)}/ cannot be created")
    return _write_new(root, parts, folder, name, data, temp_name, what="note",
                      kind="capture")


# -- the session digest (memory-curator D4, D7) ---------------------------------------------------


def write_digest(root: Path, project: str | None, name: str, data: bytes,
                 temp_name: str) -> str:
    """Write a NEW session digest `<capture_folder(project)>/<name>` with exactly `data`;
    return its relative path. The curator's one write in slice D2 (memory-curator D4, D7,
    D8), with no box: only directly in the capture folder of the session's project (or
    `daily/harness/`), which must ALREADY exist (a digest follows captures; no folder is ever
    created here), only under a digest's own name (`is_digest_name`: never a capture's, never
    one of the owner's), at most `curator.DIGEST_MAX_BYTES`, never replacing anything.

    The same machinery as `write_capture`: every folder on the way exactly so named, real and
    inside the root (`_capture_dir`); an exclusive hidden temporary file, checked again
    (folder and opened file) before its first byte; a hard link that fails if the name
    exists; the published name checked to be the file written, taken back if the folder moved.
    Refuses (DecisionRefused) rather than replace, follow a link or leave its temporary file
    behind; DecisionUncertain once the name may be published.
    """
    try:
        parts = capture_folder(project)
    except ValueError:
        raise DecisionRefused("unsafe_target", "the digest's project is not a project slug"
                              ) from None
    if not is_digest_name(name):
        raise DecisionRefused("unsafe_target", "the name is not the name of a digest")
    if not (is_safe_file_name(temp_name) and temp_name.startswith(TEMP_PREFIX)
            and temp_name.endswith(TEMP_SUFFIX)):
        raise DecisionRefused("unsafe_target", "the temporary name is not a safe hidden name")
    if len(data) > DIGEST_MAX_BYTES:
        raise DecisionRefused("too_large", f"the digest has more than {DIGEST_MAX_BYTES} bytes")
    folder = _capture_dir(root, parts)  # DecisionRefused for a link, a case variant, a file
    if not isinstance(folder, Path):
        raise DecisionRefused("missing",
                              f"{'/'.join(parts)}/ does not exist: nothing to summarise there")
    return _write_new(root, parts, folder, name, data, temp_name, what="digest",
                      kind="digest")


def _write_new(root: Path, parts: tuple[str, ...], folder: Path, name: str, data: bytes,
               temp_name: str, *, what: str, kind: str) -> str:
    """The publication `write_capture` and `write_digest` share (review of #86, item 6: one
    place, so a fix reaches both): `folder` is `root/<parts>`, checked by the caller. An
    exclusive hidden temporary file; before its first byte, the folder checked again and the
    opened file proved to be the name inside it (reviews of #75, B5 and N2); a hard link that
    fails if the name exists; the published name checked to be the file written, taken back if
    the folder moved; the temporary name removed; and, last, the folder and the published name
    checked once more (review of #86, item 7), so that a folder swapped after the publication
    leaves the outcome undecided, never `applied` at a path where the file is not. Refuses
    (DecisionRefused) rather than replace, follow a link or leave its temporary file behind;
    DecisionUncertain once the name may be published. `what` and `kind` keep each writer's own
    words (a capture says "the note" and "the capture", as before #86)."""
    where = "/".join(parts)
    target = folder / name
    if _exists(target):
        raise DecisionRefused("conflict", f"{where}/{name} already exists")
    temp = folder / temp_name
    changed = DecisionRefused(
        "unsafe_target", f"{where}/ changed while the {what} was being written: nothing was "
        "written; an empty temporary file may remain where the folder pointed")

    def still_inside(fd: int) -> None:
        """Second review of #75, N2: the folder is again the checked one, and the file just
        opened is the name inside it (same device and file number), before any byte."""
        try:
            again = _capture_dir(root, parts)
        except DecisionRefused:
            again = None
        if again != folder:
            raise changed
        try:
            opened, named = os.fstat(fd), temp.lstat()
        except OSError:
            raise changed from None
        if not opened.st_ino or not stat.S_ISREG(named.st_mode) or (
                (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino)):
            raise changed  # a file system without file numbers cannot tell: refused too

    identity = _write_temp(temp, data, before_writing=still_inside)
    try:
        _publish(folder, temp, target, identity)
    except (DecisionRefused, DecisionUncertain):
        _drop_temp(temp)  # never raises; the note was not published
        raise
    if not _drop_temp(temp):
        raise DecisionUncertain(
            f"the {kind} is published but its temporary file {where}/{temp_name} cannot be "
            "removed (another program may hold it open)")
    try:
        again = _capture_dir(root, parts)
    except DecisionRefused:
        again = None
    try:
        info = target.lstat()
    except OSError:
        info = None
    if again != folder or info is None or (info.st_dev, info.st_ino) != identity:
        raise DecisionUncertain(f"{where}/ changed after the {kind} was published: it may not "
                                "be where it was recorded")
    return f"{where}/{name}"


def drop_digest_temp(root: Path, project: str | None, temp_name: str) -> bool:
    """memory-curator D3: after a pass that died, the digest's own temporary file in its
    capture folder is removed (until then a digest published by a hard link has two names and
    the memory skips it). True when none is left at that name. Never raises; removes only a
    regular file of the harness's temporary form (`_drop_temp` checks it), in a checked
    capture folder."""
    try:
        parts = capture_folder(project)
        folder = _capture_dir(root, parts)
    except (ValueError, DecisionRefused):
        return False
    if not isinstance(folder, Path):
        return True
    return _drop_temp(folder / temp_name)


# The last folders of a capture's place that the writer may create: `sessions/` and
# `harness/` of a project, `daily/` and `harness/`.
_CREATABLE = 2


def _capture_dir(root: Path, parts: tuple[str, ...]) -> Path | int:
    """`root/<parts>` when every folder of it is a real one exactly so named; the index of the
    first missing folder when it is one of the last _CREATABLE; DecisionRefused otherwise.
    Creates nothing."""
    current = root
    for depth, part in enumerate(parts):
        here = "/".join(parts[:depth]) or "the vault root"
        try:
            names = os.listdir(current)
        except OSError:
            raise DecisionRefused("unsafe_target", f"{here} cannot be listed") from None
        variants = [entry for entry in names if entry.casefold() == part.casefold()]
        if not variants:
            if depth >= len(parts) - _CREATABLE:
                return depth
            raise DecisionRefused("unsafe_target",
                                  f"{'/'.join(parts[:depth + 1])}/ does not exist")
        if variants != [part]:
            raise DecisionRefused("unsafe_target",
                                  f"{here} has a folder named like {part}/ in other case")
        folder = current / part
        refused = DecisionRefused(
            "unsafe_target", f"{'/'.join(parts[:depth + 1])}/ is a link, a junction or not a "
            "real folder inside the vault")
        try:
            info = folder.lstat()
            if folder.is_symlink() or folder.is_junction() or not stat.S_ISDIR(info.st_mode):
                raise refused
            real = folder.resolve(strict=True)
        except OSError:
            raise refused from None
        if real != root.joinpath(*parts[:depth + 1]) or not is_within(real, root):
            raise refused
        current = folder
    return current


def reconcile_decision(root: Path, ident: str, content_sha256: str, temp_name: str) -> str:
    """`applied`, `absent`, `conflict` or `blocked` for an interrupted write. Writes nothing.

    Removes this step's own temporary file first: after a death between the link and the
    removal, the note has two hard links and is invisible to the memory until then. If that
    file is still there and cannot be removed (another program holds it, or something that is
    not a regular file took its name), the answer is `blocked`: nothing can be said to be
    finished, and a later call tries again.
    """
    if not is_decision_id(ident):
        return "conflict"
    try:
        folder = inspect_decisions_dir(root)
    except DecisionRefused:
        return "conflict"
    if folder is None:
        return "absent"
    if not _drop_temp(folder / temp_name):
        return "blocked"
    found = find_decision_notes(folder, ident)
    if not found:
        return "absent"
    if len(found) == 1 and found[0][1] == content_sha256:
        return "applied"
    return "conflict"


def _exists(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _write_temp(temp: Path, data: bytes,
                before_writing: Callable[[int], None] | None = None) -> tuple[int, int]:
    """Exclusive creation (never opens an existing file or link), all bytes, fsync.
    `before_writing(fd)` runs once the file exists and before any byte is written: if it
    raises, nothing is written and the name in the folder is removed (memory-capture, reviews
    of #75, B5 and N2)."""
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOINHERIT", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        fd = os.open(temp, flags, 0o644)
    except OSError:
        raise DecisionRefused("write_failed", "the temporary file cannot be created") from None
    if before_writing is not None:
        try:
            before_writing(fd)
        except DecisionRefused:
            os.close(fd)
            _drop_temp(temp)
            raise
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        _drop_temp(temp)
        raise DecisionRefused("write_failed", "the temporary file cannot be written") from None
    os.close(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size != len(data):
        _drop_temp(temp)
        raise DecisionRefused("write_failed", "the temporary file is not what was written")
    return info.st_dev, info.st_ino


def _publish(folder: Path, temp: Path, target: Path, identity: tuple[int, int]) -> None:
    """Give the written file its final name; fails, never replaces, if the name exists.
    `folder` is the checked folder the name must really be in (memory-capture D6: it may be
    nested now, so it is given, no longer deduced from the root)."""
    try:
        os.link(temp, target)
    except FileExistsError:
        raise DecisionRefused("conflict",
                              f"{target.parent.name}/{target.name} already exists") from None
    except OSError:
        raise DecisionRefused(
            "write_failed", "the note cannot be published (the file system must allow hard links)"
        ) from None
    # The link exists from here on: the outcome is "published" or "cannot tell", never a
    # refusal, unless the note is taken back out (architecture-skills-llm, 7.1).
    try:
        info = target.lstat()
        real = target.resolve(strict=True)
    except OSError:
        raise DecisionUncertain("the published note cannot be checked") from None
    if (info.st_dev, info.st_ino) != identity:
        raise DecisionUncertain("the published name is not the file written")
    if real.parent != folder:
        # The folder was swapped for a link after it was checked: take our file back out.
        _take_back(target)


def _take_back(target: Path) -> None:
    """Remove the name just published (checked to be our file) and refuse the write."""
    try:
        os.unlink(target)
    except OSError:
        raise DecisionUncertain(f"{target.parent.name}/ changed during the write and the note "
                                "could not be taken back") from None
    raise DecisionRefused("unsafe_target", f"{target.parent.name}/ changed during the write")


def _drop_temp(temp: Path) -> bool:
    """Remove a temporary file of ours; True when none is left at that name. Never raises.

    Only a name of the harness's temporary form, only a regular file, never through a link.
    Something else at that name, or a file that cannot be removed now (held open by another
    program), gives False and stays.
    """
    name = temp.name
    if not (name.startswith(TEMP_PREFIX) and name.endswith(TEMP_SUFFIX)
            and is_safe_file_name(name)):
        return False
    try:
        info = temp.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if not stat.S_ISREG(info.st_mode) or temp.is_symlink():
        return False
    try:
        os.unlink(temp)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True

