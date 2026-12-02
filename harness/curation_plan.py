"""What a pass of the curator would do, read-only (memory-curator D2, D3; slice D1).

The curator reads a capture only when it can prove it is the harness's own and intact (D2):
the file sits directly in a capture folder whose every part is a real folder named exactly so
(no link, no junction, no other case), its name is a capture's, its path names nothing that is
never read, it is a regular file with one hard link under the capture's size bound, and the
keyed hashes of its relative path and of the bytes read now both match ONE row of
`memory_captures` of this data directory that is `applied` and says the same capture,
session and turn as the note. Whatever fails is not read further, not cited and never moved:
it is counted by its reason (`SKIPS`), so `memory curate --dry-run` and later `/curate` can
say how many captures changed outside the harness.

On top of that scan this module plans a pass: which closed sessions would get a digest, which
of them a line of recent context, and which captures would go to the archive (D3-D6). It
writes nothing anywhere: it only SELECTs from the database, lists folders and reads files
through the confined reader. `tests/security/test_memory_no_writes.py` holds it to the read
allowlist of `harness/memory/`, plus `hmac`, and to SELECT statements only.

Outside `harness/memory/` because it opens the database's rows and uses the key, like
`capture_flow`; it never imports the vault writer.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import harness.memory.capture as capture
import harness.memory.curator as curator
from harness.memory.curator import CapturedTurn, CaptureUnreadable, SessionGroup
from harness.memory.paths import (
    PROJECTS_DIR,
    SkippedRead,
    is_safe_name,
    is_within,
    look_up,
    read_vault_file,
)
from harness.memory.tools import denied_name
from harness.text.credential_lines import WITHHELD_LINE, credential_line
from harness.text.safe_text import safe_line

# The capture's own domains (`capture_flow.PATH_DOMAIN`, `CONTENT_DOMAIN`), copied so that this
# module never loads the writer; a test keeps them equal.
CAPTURE_PATH_DOMAIN = b"ai-harness/capture-path/v1\n"
CAPTURE_CONTENT_DOMAIN = b"ai-harness/capture-content/v1\n"
CONTEXT_FILE = ("Memoria", "contexto-reciente.md")
# Why a capture was not read; stable words, printed and tested.
# `bad_time`: its row's `created_at` is not an ISO time with its zone (review of #79, item 6).
# `two_rows`: more than one row has its path (review of #79, item 8); `unknown`: none has.
# `unsafe_folder` counts folders, not captures: it is never added to the captures found.
SKIPS = ("unsafe_folder", "denied_name", "skipped", "too_large", "unknown", "two_rows",
         "not_applied", "bad_time", "changed_outside", "not_utf8", "unparseable",
         "inconsistent")
UNREADABLE_TIME = "the time of one of its captures cannot be read"
# `memory_captures.archived` of a capture still to be summarised (slice D2, review of #86,
# item 2): `no`, or `missing` (not found at its path by the last pass that could look: looked
# for again at every pass, and summarised when it is back intact).
NOT_DONE = ("no", "missing")
# A stand-in identifier: a digest's size does not depend on its identifier's value.
_SIZING_ID = "cur-0000000000000000"
_CAPTURE_FOLDERS = ((capture.DAILY_DIR, capture.HARNESS_DIR),)
_CLOSED_MINUTES = int(curator.CLOSED_AFTER.total_seconds()) // 60


@dataclass(frozen=True)
class CaptureRow:
    capture_id: str
    session_id: str
    turn: int
    state: str
    path_hmac: str | None
    content_hmac: str | None
    created_at: datetime | None  # None: not an ISO time with its zone; never compared
    archived: str


@dataclass(frozen=True)
class Scan:
    captures: tuple[CapturedTurn, ...]
    counts: Mapping[str, int] = field(default_factory=dict)
    # Rows whose path some file of the scan has, read or not: a row outside it is `missing`.
    placed: frozenset[str] = frozenset()
    # slice D2: why the file of a row was not read, when exactly one row has its path.
    unread: Mapping[str, str] = field(default_factory=dict)
    unsafe_folders: int = 0
    stopped: bool = False  # slice D2: its `stop` said so before every file was read


def keyed(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


# -- the database, read only ---------------------------------------------------------------------


def _has_table(conn: Any, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (name,)).fetchone() is not None


def _has_column(conn: Any, table: str, column: str) -> bool:
    return any(row[1] == column for row in conn.execute(
        "SELECT * FROM pragma_table_info(?)", (table,)).fetchall())


def capture_rows(conn: Any) -> list[CaptureRow]:
    """The capture rows. The dry run opens the database read-only and never migrates it
    (review of #79, item 1): before migration 023 there are none, and before 024 no capture
    has been archived."""
    if not _has_table(conn, "memory_captures"):
        return []
    if _has_column(conn, "memory_captures", "archived"):
        rows = conn.execute(
            "SELECT capture_id, session_id, turn, state, path_hmac, content_hmac, created_at, "
            "archived FROM memory_captures ORDER BY created_at, capture_id").fetchall()
    else:
        rows = conn.execute(
            "SELECT capture_id, session_id, turn, state, path_hmac, content_hmac, created_at, "
            "'no' FROM memory_captures ORDER BY created_at, capture_id").fetchall()
    return [CaptureRow(row[0], row[1], int(row[2]), row[3], row[4], row[5],
                       _aware(row[6]), row[7]) for row in rows]


def _aware(raw: object) -> datetime | None:
    """A row's time, or None when it is not an ISO time with its zone: a row's content never
    makes the plan raise (review of #79, item 6)."""
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


def digested_captures(conn: Any) -> set[str]:
    """Captures that an applied digest already comes from (a second digest takes only the
    session's newer captures, D4). Before migration 024 there are none."""
    if not _has_table(conn, "memory_curation_sources"):
        return set()
    rows = conn.execute(
        "SELECT s.capture_id FROM memory_curation_sources AS s JOIN memory_curations AS c "
        "ON c.curation_id = s.curation_id WHERE c.kind = 'digest' AND c.state = 'applied'"
    ).fetchall()
    return {row[0] for row in rows}


# -- the vault, read only ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Listing:
    """The names in a folder, and how many of them fold to each case-folded name."""

    names: frozenset[str]
    folded: Counter[str]

    @classmethod
    def of(cls, folder: Path) -> _Listing | None:
        try:
            names = os.listdir(folder)
        except OSError:
            return None
        return cls(frozenset(names), Counter(name.casefold() for name in names))

    def exactly(self, part: str) -> bool:
        """`part` is there, and no other name is the same in another case."""
        return part in self.names and self.folded[part.casefold()] == 1

    def any_case(self, part: str) -> bool:
        return self.folded[part.casefold()] > 0


def _real_folder(root: Path, parts: tuple[str, ...], *, start: int = 0,
                 listing: _Listing | None = None) -> Path | None:
    """`root/<parts>` when every part is a real folder named exactly so (no other case, no
    link, no junction, inside the root), or None. Creates nothing. The parts before `start`
    are already checked, and `listing` is that folder's listing when the caller has it (one
    listing of `projects/` for every project: review of #79, item 5)."""
    current = root.joinpath(*parts[:start])
    for depth in range(start, len(parts)):
        part = parts[depth]
        names = listing if depth == start and listing is not None else _Listing.of(current)
        if names is None or not names.exactly(part):
            return None
        folder = current / part
        try:
            info = folder.lstat()
            if folder.is_symlink() or folder.is_junction() or not stat.S_ISDIR(info.st_mode):
                return None
            real = folder.resolve(strict=True)
        except OSError:
            return None
        if real != root.joinpath(*parts[:depth + 1]) or not is_within(real, root):
            return None
        current = folder
    return current


def _folder_exists(root: Path, parts: tuple[str, ...], *, start: int = 0,
                   listing: _Listing | None = None) -> bool:
    """Whether a name of `parts` is there at all, in any case: a capture folder that exists
    but is not a real one exactly so named is counted as `unsafe_folder`."""
    current = root.joinpath(*parts[:start])
    for depth in range(start, len(parts)):
        part = parts[depth]
        names = listing if depth == start and listing is not None else _Listing.of(current)
        if names is None or not names.any_case(part):
            return False
        found = part if part in names.names else next(
            name for name in sorted(names.names) if name.casefold() == part.casefold())
        current = current / found
    return True


def capture_folders(root: Path) -> tuple[list[tuple[str, ...]], int]:
    """The capture folders of the vault that are safe to read, and how many others are
    there but not safe (a link, a junction, another case). `projects/` is listed once, and
    each project's own folders are checked from there: linear in the number of projects."""
    safe: list[tuple[str, ...]] = []
    unsafe = 0

    def check(parts: tuple[str, ...], start: int = 0, listing: _Listing | None = None) -> None:
        nonlocal unsafe
        if _real_folder(root, parts, start=start, listing=listing) is not None:
            safe.append(parts)
        elif _folder_exists(root, parts, start=start, listing=listing):
            unsafe += 1

    for parts in _CAPTURE_FOLDERS:
        check(parts)
    projects = _real_folder(root, (PROJECTS_DIR,))
    listing = None if projects is None else _Listing.of(projects)
    if listing is not None:
        for name in sorted(listing.names):
            if is_safe_name(name):
                check((PROJECTS_DIR, name, capture.SESSIONS_DIR, capture.HARNESS_DIR), start=1,
                      listing=listing)
    return safe, unsafe


@dataclass(frozen=True)
class Listing:
    """The capture names of every capture folder that could be listed safely, and how many
    capture folders are there but could not be (a link, a junction, another case, or a
    listing that failed: review of #86, item 2). Names only: nothing is read."""

    folders: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]
    unsafe: int


def list_captures(root: Path) -> Listing:
    """One listing of the capture folders, shared by a whole pass (slice D2)."""
    folders, unsafe = capture_folders(root)
    listed = []
    for folder in folders:
        try:
            names = sorted(os.listdir(root.joinpath(*folder)))
        except OSError:
            unsafe += 1  # unreadable now: it says nothing of the files in it
            continue
        # A digest, the archive, a note of another program: not a capture.
        listed.append((folder, tuple(name for name in names if capture.is_capture_name(name))))
    return Listing(tuple(listed), unsafe)


def _by_path(rows: Iterable[CaptureRow]) -> dict[str, list[CaptureRow]]:
    by_path: dict[str, list[CaptureRow]] = {}
    for row in rows:
        if row.path_hmac:
            by_path.setdefault(row.path_hmac, []).append(row)
    return by_path


def _named(listing: Listing, key: bytes, by_path: Mapping[str, list[CaptureRow]],
           only: frozenset[str] | None) -> Iterable[tuple[tuple[str, ...], list[CaptureRow]]]:
    """Each listed capture name (of one of `only`, by the eight hex of its name, when given)
    with the rows whose keyed path hash is its path's."""
    wanted = None if only is None else {
        ident[len(capture.ID_PREFIX):][:curator.NAME_HEX_CHARS] for ident in only}
    for folder, names in listing.folders:
        for name in names:
            if wanted is not None and name[-11:-3] not in wanted:
                continue
            parts = (*folder, name)
            yield parts, by_path.get(keyed(key, CAPTURE_PATH_DOMAIN,
                                           "/".join(parts).encode("utf-8")), [])


def placed_captures(listing: Listing, key: bytes, rows: Iterable[CaptureRow],
                    only: frozenset[str]) -> frozenset[str]:
    """Which of `only` have a file at the path their row recorded, by name: nothing is read."""
    return frozenset(row.capture_id for _, matches in _named(listing, key, _by_path(rows), only)
                     for row in matches if row.capture_id in only)


def own_captures(root: Path, key: bytes, rows: Iterable[CaptureRow], *,
                 only: frozenset[str] | None = None, listing: Listing | None = None,
                 stop: Callable[[], bool] | None = None) -> Scan:
    """Every capture of the vault that is the harness's own and intact, read back; the others
    counted by reason (see the module docstring). `root` is the real vault root. `only`
    (a pass, slice D2): read only the files whose name carries the eight hex of one of these
    capture ids; no other file is read, hashed or counted, so a pass reads what its bounds
    chose and nothing more. `listing`: the pass's own, listed once. `stop` (review of #86,
    item 1): asked before each file is read; once it says so, nothing more is read and the
    scan says it `stopped`."""
    listing = list_captures(root) if listing is None else listing
    counts: Counter[str] = Counter()
    counts["unsafe_folder"] += listing.unsafe
    found: list[CapturedTurn] = []
    placed: set[str] = set()
    unread: dict[str, str] = {}
    stopped = False
    for parts, matches in _named(listing, key, _by_path(rows), only):
        if stop is not None and stop():
            stopped = True
            break
        placed.update(row.capture_id for row in matches)
        outcome = _read_capture(root, key, parts, matches)
        if isinstance(outcome, str):
            counts[outcome] += 1
            if len(matches) == 1:
                unread[matches[0].capture_id] = outcome
        else:
            found.append(outcome)
    return Scan(tuple(found), {code: counts[code] for code in SKIPS if counts[code]},
                frozenset(placed), unread, listing.unsafe, stopped)


def digest_files(root: Path) -> tuple[list[tuple[str, ...]], int]:
    """(The paths, as parts, of every name of a digest directly in a capture folder that is safe
    to read; how many capture folders are there but not safe). Names only: nothing is read.
    A pass uses it to find the digest of a row it left unfinished (slice D2)."""
    folders, unsafe = capture_folders(root)
    found: list[tuple[str, ...]] = []
    for folder in folders:
        try:
            names = sorted(os.listdir(root.joinpath(*folder)))
        except OSError:
            unsafe += 1
            continue
        found.extend((*folder, name) for name in names if capture.is_digest_name(name))
    return found, unsafe


def _read_capture(root: Path, key: bytes, parts: tuple[str, ...],
                  matches: list[CaptureRow]) -> CapturedTurn | str:
    relative = "/".join(parts)
    if denied_name(parts):
        return "denied_name"
    file = look_up(root, relative)
    if file is None:
        return "skipped"  # a link, a hard link, not a regular file, outside the root
    if file.size > capture.NOTE_MAX_BYTES:
        return "too_large"
    try:
        raw = read_vault_file(file)
    except SkippedRead as skipped:
        return "too_large" if skipped.reason == "too-large" else "skipped"
    if len(raw) > capture.NOTE_MAX_BYTES:
        return "too_large"
    if not matches:
        return "unknown"
    if len(matches) > 1:
        return "two_rows"
    (row,) = matches
    if row.state != "applied":
        return "not_applied"
    if row.created_at is None:
        return "bad_time"
    if not hmac.compare_digest(row.content_hmac or "",
                               keyed(key, CAPTURE_CONTENT_DOMAIN, raw)):
        return "changed_outside"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "not_utf8"
    try:
        turn = curator.parse_capture(relative, text)
    except CaptureUnreadable as unreadable:
        return unreadable.code
    if (turn.capture_id, turn.session_id, turn.turn) != (row.capture_id, row.session_id,
                                                         row.turn):
        return "inconsistent"
    return turn


# -- the plan of a pass (D3-D6) ------------------------------------------------------------------


@dataclass(frozen=True)
class PlannedSession:
    group: SessionGroup
    digest_folder: tuple[str, ...]
    digest_name_shape: str  # the name with `<id8>` in place of the identifier
    digest_bytes: int | None  # None when no machine is set: nothing would be written
    bullet_bytes: int | None  # None: no line of context for this session
    archive: tuple[tuple[str, ...], ...]  # the archive folders its captures would go to


@dataclass(frozen=True)
class Waiting:
    session_id: str
    captures: int
    why: str


@dataclass(frozen=True)
class Plan:
    sessions: tuple[PlannedSession, ...]
    waiting: tuple[Waiting, ...]
    scanned: int
    counts: Mapping[str, int]
    missing: int  # applied rows not yet digested whose file was not found where it was written
    context_folder: bool  # `Memoria/` is a real folder: a line of context could be added
    machine: str | None


def activities(rows: Iterable[CaptureRow]) -> tuple[dict[str, curator.SessionActivity],
                                                     set[str]]:
    """Each session's activity, and the sessions with a row whose time cannot be read: their
    last attempt is unknown, so they are never taken for closed."""
    last: dict[str, datetime] = {}
    pending: Counter[str] = Counter()
    unclear: set[str] = set()
    for row in rows:
        if row.created_at is None:
            unclear.add(row.session_id)
        elif row.session_id not in last or row.created_at > last[row.session_id]:
            last[row.session_id] = row.created_at
        if row.state == "pending":
            pending[row.session_id] += 1
    return ({sid: curator.SessionActivity(sid, moment, pending[sid])
             for sid, moment in last.items()}, unclear)


def plan_pass(conn: Any, root: Path, key: bytes, *, machine: str | None,
              open_session: str | None, now: datetime, today: date) -> Plan:
    """What a pass would do now; reads only. `machine` is the checked value of
    HARNESS_MEMORY_MACHINE, or None when it is missing or not valid."""
    rows = capture_rows(conn)
    found = own_captures(root, key, rows)
    done = digested_captures(conn)
    by_id = {row.capture_id: row for row in rows}
    todo = [turn for turn in found.captures
            if turn.capture_id not in done and by_id[turn.capture_id].archived in NOT_DONE]
    missing = sum(1 for row in rows if row.state == "applied" and row.archived in NOT_DONE
                  and row.capture_id not in done and row.capture_id not in found.placed)
    activity, unclear = activities(rows)
    planned: list[PlannedSession] = []
    waiting: list[Waiting] = []
    for group in curator.group_sessions(todo):
        held = activity[group.session_id]
        if group.session_id in unclear:
            waiting.append(Waiting(group.session_id, len(group.turns), UNREADABLE_TIME))
            continue
        if not curator.is_closed(held, open_session=open_session, now=now):
            why = ("open in this process" if group.session_id == open_session else
                   "a capture is still being written" if held.pending else
                   "its last capture is dated in the future" if held.last_attempt > now else
                   f"its last capture is less than {_CLOSED_MINUTES} min old")
            waiting.append(Waiting(group.session_id, len(group.turns), why))
            continue
        digest_bytes = bullet_bytes = None
        name = curator.digest_file_name(group.turns[0].moment, _SIZING_ID)
        if machine is not None:
            digest = curator.render_digest(group, machine=machine, curation_id=_SIZING_ID)
            digest_bytes = len(digest.data)
            if curator.wants_bullet(group):
                bullet = curator.render_bullet(group, digest_relative=digest.relative,
                                               curation_id=_SIZING_ID, today=today)
                bullet_bytes = len(bullet.encode("utf-8"))
        archive = tuple(sorted({curator.archive_folder(group.folder, t.moment)
                                for t in group.turns}))
        shape = name.removesuffix(f"{_SIZING_ID[4:12]}.md") + "<id8>.md"
        planned.append(PlannedSession(group, group.folder, shape, digest_bytes, bullet_bytes,
                                      archive))
    files = sum(count for code, count in found.counts.items() if code != "unsafe_folder")
    return Plan(tuple(planned), tuple(waiting), len(found.captures) + files,
                found.counts, missing, _real_folder(root, CONTEXT_FILE[:1]) is not None,
                machine)


def dry_run_lines(plan: Plan) -> list[str]:
    """What `memory curate --dry-run` prints: paths the harness chooses, counts and sizes;
    never a word of a note. Each line is cleaned for the terminal."""
    lines = ["curate: dry run; nothing in the vault is written"]
    if plan.machine is None:
        lines.append("curate: HARNESS_MEMORY_MACHINE is not set or not valid; a pass would "
                     "write nothing")
    digests = contexts = archived = 0
    for item in plan.sessions:
        group = item.group
        where = "/".join(item.digest_folder)
        turns = f"{group.turns[0].turn}-{group.turns[-1].turn}"
        lines.append(f"session {group.session_id}: {len(group.turns)} capture(s), turns "
                     f"{turns}, closed")
        size = "" if item.digest_bytes is None else f" ({item.digest_bytes} bytes)"
        lines.append(f"  digest: {where}/{item.digest_name_shape}{size}")
        if item.digest_bytes is not None:
            digests += 1
        if item.bullet_bytes is None:
            lines.append("  context: no line (one short turn that did nothing)"
                         if plan.machine is not None else "  context: no line")
        elif not plan.context_folder:
            lines.append("  context: no line (the vault has no Memoria/ folder)")
        else:
            contexts += 1
            lines.append(f"  context: {'/'.join(CONTEXT_FILE)} + 1 line "
                         f"({item.bullet_bytes} bytes)")
        for folder in item.archive:
            count = sum(1 for t in group.turns
                        if curator.archive_folder(group.folder, t.moment) == folder)
            archived += count
            lines.append(f"  archive: {count} capture(s) -> {'/'.join(folder)}/")
    for item in plan.waiting:
        lines.append(f"waiting: session {item.session_id}: {item.captures} capture(s), not "
                     f"closed ({item.why})")
    skipped = ", ".join(f"{code}: {count}" for code, count in plan.counts.items())
    read = sum(len(item.group.turns) for item in plan.sessions) + sum(
        item.captures for item in plan.waiting)
    lines.append(f"captures: {plan.scanned} found, {read} of the harness and intact to "
                 f"curate, {plan.counts.get('changed_outside', 0)} changed outside the harness"
                 + (f" (not read: {skipped})" if skipped else ""))
    lines.append(f"curate: would write {digests} digest(s) and {contexts} context line(s), "
                 f"and archive {archived if digests else 0} capture(s); "
                 f"{len(plan.waiting)} session(s) waiting")
    cleaned = [safe_line(line) for line in lines]
    return [WITHHELD_LINE if line.count or credential_line(line.text) else line.text
            for line in cleaned]
