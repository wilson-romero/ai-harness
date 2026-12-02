"""One pass of the curator without a model (memory-curator D2-D4, D11, D12; slice D2).

This is the harness's second write in the vault that no box precedes, named in SECURITY.md
(«La curación»): for each CLOSED session with captures not summarised yet, ONE NEW note, the
session digest, in that session's capture folder (`projects/<project>/sessions/harness/` or
`daily/harness/`), under a name of the harness (`…-harness-resumen-<id8>.md`), written by the
vault writer (`decisions.write_digest`: exclusive temporary file, hard link, never a
replacement, no link followed, no folder created). Slice D2 writes nothing else: no line of
recent context (D4 of the slices), no archive (D3), no lesson (D7).

What a digest is made of: only captures this data folder proves its own and intact (keyed
hashes of their path and bytes against an `applied` row, `curation_plan.own_captures`), of
sessions that are closed (not open in this process, last capture at least 60 min old, no row
pending). A digest is never a source: its name is never a capture's.

When: at the opening of the conversation, after a session switch, and with `/curate now`;
never inside a turn. Bounds of a pass: 20 sessions, 400 captures read, 2 s of clock with the
reading counted, and the first ready session always done (see `_curate`); 100 digests a local
day. A refused digest never stops the pass (NOT_RETRIED, RETRIES_A_DAY), and a capture not
found where it was written is looked for again at each pass (`_mark_place`). One curator per data folder: a `running` row of `memory_curations`
taken in a `BEGIN IMMEDIATE` transaction; another live one makes this pass `busy` (said to
no one); one older than 10 min is a dead process's, and is taken over.

Each digest leaves a row (`pending` before the write, its outcome after, with the keyed hashes
of its path and bytes from the start) and its sources; the next pass resolves a row a dead
process left (`_reconcile`): its file found with its bytes is `applied`, found with other bytes
is `changed_outside` (never taken, never overwritten, its captures never summarised again),
not found is `write_failed` and its captures are summarised again, under a new name.

`curate_pass` never raises: whatever happens, the conversation goes on and is told what
stopped, once per code. Outside `harness/memory/` because it opens the database and the key,
like `capture_flow`.
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import curation_plan
from harness.core.errors import DataDirInsideVault, MemoryNotConfigured
from harness.mcp.audit import args_key
from harness.memory import curator
from harness.memory.decisions import (
    DecisionRefused,
    DecisionUncertain,
    drop_digest_temp,
    temp_name_for,
    write_digest,
)
from harness.memory.paths import SkippedRead, look_up, read_vault_file
from harness.memory.remember import MACHINE_ENV, RememberRefused, check_machine
from harness.storage.database import transaction

CURATE_ENV = "HARNESS_MEMORY_CURATE"
PATH_DOMAIN = b"ai-harness/curation-path/v1\n"
CONTENT_DOMAIN = b"ai-harness/curation-content/v1\n"
# D3: the bounds of one pass, and of a local day.
PASS_SESSIONS_MAX = 20
PASS_CAPTURES_MAX = 400
PASS_SECONDS = 2.0
DAY_DIGESTS_MAX = 100
# D3: a `running` row older than this is a dead process's.
RUN_STALE_AFTER = timedelta(minutes=10)
# D3, review of #86 (item 8): a digest refused with one of these would be refused again for the
# same captures (its file found changed outside the harness; too large; captures that cannot
# be put into a digest): those captures are never summarised again, and the pass goes on with
# the next session. Any other refusal (`unsafe_target`, `write_failed`, `conflict`,
# `missing`) may pass: tried again by later passes, after the sessions not tried today, at
# most RETRIES_A_DAY times a local day.
NOT_RETRIED = ("changed_outside", "too_large", "format")
RETRIES_A_DAY = 3
# Review of #86, item 2: a session with a capture not found where it was written waits this
# long after its last capture before it is summarised without it.
MISSING_WAIT = timedelta(hours=24)
# Codes of `memory_curations` (migration 024's closed list) a digest may end with.
DIGEST_CODES = ("unsafe_target", "conflict", "write_failed", "missing", "too_large",
                "changed_outside", "format", "uncertain")
# Why a pass left ready sessions for the next one (`PassOutcome.stopped`).
STOPS = {"time": f"its {PASS_SECONDS:g} s", "sessions": f"its {PASS_SESSIONS_MAX} sessions",
         "captures": f"its {PASS_CAPTURES_MAX} captures read",
         "cap_day": f"the {DAY_DIGESTS_MAX} digests of a day", "interrupted": "Ctrl+C"}
# Codes of a pass that wrote nothing and left no row.
SKIPS = ("no_vault", "data_dir_in_vault", "curate_off_env", "machine_not_set",
         "machine_invalid")
TEMP_STEP = "digest"


@dataclass(frozen=True)
class Written:
    curation_id: str
    relative: str
    session_id: str
    captures: int


@dataclass(frozen=True)
class PassOutcome:
    state: str  # done, busy, skipped (no row), failed
    code: str
    detail: str
    written: tuple[Written, ...] = ()
    problems: tuple[tuple[str, str], ...] = ()  # (code, detail) of what stopped, in order
    waiting: int = 0  # closed or not, sessions whose captures still wait for a digest
    stopped: str = ""  # a key of STOPS: ready sessions were left for the next pass
    # Sessions passed over, by why: `open` (not closed), `missing` (a capture not found where
    # it was written, waited for), `unreadable` (a capture folder could not be listed safely),
    # `retries` (failed RETRIES_A_DAY times today).
    held_back: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Status:
    """What `/curate` says, from the database only (no file is read)."""

    last_run: datetime | None
    last_digests: int
    waiting: int  # sessions with a capture in place not summarised yet
    changed_outside: int
    not_closed: int = 0  # of `waiting`, not closed yet
    retried: int = 0  # of `waiting`, whose digest was refused today and is tried again
    missing: int = 0  # captures not found where they were written, looked for at each pass
    not_summarisable: int = 0  # sessions with captures refused for good (NOT_RETRIED)


def curate_setting(environ: Mapping[str, str]) -> tuple[bool, str | None]:
    """(on, why it is off). Unset or `on`: on. `off`, or any other value: off (fails closed:
    a wrong value never writes)."""
    value = environ.get(CURATE_ENV)
    if value is None or value == "on":
        return True, None
    if value == "off":
        return False, f"{CURATE_ENV}=off"
    return False, f"{CURATE_ENV} is not valid (neither on nor off)"


def curate_state(environ: Mapping[str, str]) -> tuple[bool, str | None]:
    """Whether a pass writes in the vault (when there is one), and why not: the environment
    first, then the machine."""
    on, why = curate_setting(environ)
    if not on:
        return False, why
    try:
        check_machine(environ.get(MACHINE_ENV))
    except RememberRefused as refused:
        return False, (f"{MACHINE_ENV} is "
                       f"{'not set' if refused.code == 'machine_not_set' else 'not valid'}")
    return True, None


def _hmac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def _stamp(moment: datetime) -> str:
    """What `utc_now()` writes, from the pass's clock."""
    return moment.astimezone(UTC).isoformat()


def _aware(raw: object) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


# -- the pass -------------------------------------------------------------------------------------


def curate_pass(conn: sqlite3.Connection, *, data_dir: Path, environ: Mapping[str, str],
                vault: Callable[[], Path], open_session: str | None,
                now: Callable[[], datetime] = lambda: datetime.now(UTC),
                clock: Callable[[], float] = time.monotonic,
                announce: Callable[[int], None] | None = None,
                interrupted: Callable[[], bool] = lambda: False) -> PassOutcome:
    """One pass (see the module docstring). `vault` gives the resolved root, or raises
    MemoryNotConfigured or DataDirInsideVault; `open_session` is the session open in this
    process; `clock` measures the pass's 2 s. Second review of #86, item 2: `announce(n)` is
    called once, before the first capture is read, when n >= 1 closed sessions are ready (the
    wait is never silent); `interrupted()` is asked before each session and each file read,
    and once it says so the pass stops there: the session being read is left whole, nothing
    of it written (`stopped` = `interrupted`). Never raises an Exception."""
    try:
        return _pass(conn, data_dir=data_dir, environ=environ, vault=vault,
                     open_session=open_session, now=now, clock=clock, announce=announce,
                     interrupted=interrupted)
    except Exception as exc:  # noqa: BLE001 - the conversation goes on, whatever happened
        return PassOutcome("failed", "uncertain",
                           f"an unexpected error ({type(exc).__name__}); a digest may or may "
                           "not be in the vault, and the next pass checks it")


def _pass(conn: sqlite3.Connection, *, data_dir: Path, environ: Mapping[str, str],
          vault: Callable[[], Path], open_session: str | None, now: Callable[[], datetime],
          clock: Callable[[], float], announce: Callable[[int], None] | None,
          interrupted: Callable[[], bool]) -> PassOutcome:
    try:
        root = vault()
    except MemoryNotConfigured:
        return PassOutcome("skipped", "no_vault", "no vault is configured")
    except DataDirInsideVault as exc:
        return PassOutcome("skipped", "data_dir_in_vault", str(exc))
    on, why = curate_setting(environ)
    if not on:
        return PassOutcome("skipped", "curate_off_env", why or "")
    try:
        machine = check_machine(environ.get(MACHINE_ENV))
    except RememberRefused as refused:
        return PassOutcome("skipped", refused.code, str(refused))
    started = clock()
    moment = now()
    run_id = _take_run(conn, moment)
    if run_id is None:
        return PassOutcome("busy", "busy", "another curator of this data folder is running")
    try:
        outcome = _curate(conn, root=root, data_dir=data_dir, machine=machine,
                          open_session=open_session, moment=moment, started=started,
                          clock=clock, announce=announce, interrupted=interrupted)
    except Exception:
        _finish(conn, run_id, "uncertain", "uncertain", moment)
        raise
    _finish(conn, run_id, "applied", "ok", moment)
    return outcome


def _take_run(conn: sqlite3.Connection, moment: datetime) -> str | None:
    """The `running` row of this pass, or None when another live curator holds one (D3).
    A locked database is another curator too."""
    ident = curator.new_curation_id()
    stamp = _stamp(moment)
    try:
        with transaction(conn):
            running = conn.execute(
                "SELECT curation_id, updated_at FROM memory_curations WHERE kind = 'run' AND "
                "state = 'running'").fetchall()
            for other, updated in running:
                seen = _aware(updated)
                if seen is not None and moment - seen < RUN_STALE_AFTER:
                    return None
            for other, _ in running:  # a dead process's: taken over
                conn.execute(
                    "UPDATE memory_curations SET state = 'uncertain', code = 'uncertain', "
                    "updated_at = ? WHERE curation_id = ? AND state = 'running'",
                    (stamp, other))
            conn.execute(
                "INSERT INTO memory_curations (curation_id, kind, session_id, state, code, "
                "day, created_at, updated_at) VALUES (?, 'run', NULL, 'running', 'running', "
                "?, ?, ?)", (ident, moment.astimezone().strftime("%Y-%m-%d"), stamp, stamp))
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc) or "busy" in str(exc):
            return None
        raise
    return ident


def _finish(conn: sqlite3.Connection, ident: str, state: str, code: str,
            moment: datetime) -> None:
    with transaction(conn):
        conn.execute(
            "UPDATE memory_curations SET state = ?, code = ?, updated_at = ? "
            "WHERE curation_id = ? AND state IN ('running', 'pending')",
            (state, code, _stamp(max(moment, datetime.now(UTC))), ident))


def _finish_digest(conn: sqlite3.Connection, ident: str, state: str, code: str,
                   moment: datetime) -> None:
    """A digest's row takes its outcome (D11). Apart, so that a test can kill a pass here."""
    _finish(conn, ident, state, code, moment)


def _held(conn: sqlite3.Connection) -> set[str]:
    """Captures a digest comes from, may come from (a row not resolved yet), or must never be
    summarised again (refused with a code of NOT_RETRIED)."""
    changed, large, unformed = NOT_RETRIED  # the statement stays literal (sqlmodel D9)
    found = conn.execute(
        "SELECT s.capture_id FROM memory_curation_sources AS s JOIN memory_curations AS c "
        "ON c.curation_id = s.curation_id WHERE c.kind = 'digest' AND (c.state IN "
        "('applied', 'pending', 'uncertain') OR (c.state = 'refused' AND c.code IN (?, ?, ?)))",
        (changed, large, unformed)).fetchall()
    return {row[0] for row in found}


def _waiting(rows: Iterable[curation_plan.CaptureRow], held: set[str]) -> dict[str, list]:
    """Each session's captures that no digest comes from yet, written, and in place or not
    found by the last look (`missing` is looked for again: review of #86, item 2)."""
    sessions: dict[str, list] = {}
    for row in rows:
        if (row.state == "applied" and row.archived in curation_plan.NOT_DONE
                and row.capture_id not in held):
            sessions.setdefault(row.session_id, []).append(row)
    return sessions


def _failed_today(conn: sqlite3.Connection, day: str) -> Counter[str]:
    """Review of #86, item 8: each session's digests refused today with a code that may pass
    (not one of NOT_RETRIED). Such a session goes after the others and is tried at most
    RETRIES_A_DAY times a local day."""
    changed, large, unformed = NOT_RETRIED
    found = conn.execute(
        "SELECT session_id, COUNT(*) FROM memory_curations WHERE kind = 'digest' AND day = ? "
        "AND state = 'refused' AND code NOT IN (?, ?, ?) GROUP BY session_id",
        (day, changed, large, unformed)).fetchall()
    return Counter({row[0]: int(row[1]) for row in found})


def _curate(conn: sqlite3.Connection, *, root: Path, data_dir: Path, machine: str,
            open_session: str | None, moment: datetime, started: float,
            clock: Callable[[], float], announce: Callable[[int], None] | None = None,
            interrupted: Callable[[], bool] = lambda: False) -> PassOutcome:
    """Review of #86, item 1: the sessions are read and written ONE AT A TIME, oldest first
    (those that failed today last), so the reading counts against the clock too. The first
    session ready is always read and written whole: every pass makes progress, whatever the
    clock says. Each later one starts only within PASS_SECONDS, and is left for the next pass,
    unwritten, if the clock runs out while its captures are read. So a pass takes at most
    PASS_SECONDS plus one file read and one digest written, or the time of its first session
    alone when that is longer: at most SESSION_MAX (100) captures read, 2 s at 20 ms a file.
    Ctrl+C (`interrupted`) stops it within one file read, the first session included."""
    rows = curation_plan.capture_rows(conn)
    if not rows:
        return PassOutcome("done", "ok", "nothing to summarise")
    key = args_key(data_dir)
    _reconcile(conn, root, key, moment)
    candidates = _waiting(rows, _held(conn))
    activity, unclear = curation_plan.activities(rows)
    day = moment.astimezone().strftime("%Y-%m-%d")
    failed = _failed_today(conn, day)
    listing = curation_plan.list_captures(root)
    placed = curation_plan.placed_captures(
        listing, key, rows, frozenset(r.capture_id for held in candidates.values() for r in held))

    def spent() -> bool:
        return clock() - started >= PASS_SECONDS

    order = sorted(candidates, key=lambda sid: (sid in failed, min(
        r.created_at or moment for r in candidates[sid]), sid))
    written: list[Written] = []
    problems: list[tuple[str, str]] = []
    held_back: Counter[str] = Counter()
    stopped = ""
    tried = reads = 0
    gone: list[str] = []  # not at the path their row recorded: `missing`, looked for again
    ready: list[tuple[str, list]] = []  # (session, its captures in place), in order
    for sid in order:
        session = candidates[sid]
        present = [r for r in session if r.capture_id in placed]
        absent = [r for r in session if r.capture_id not in placed]
        unseen = "unreadable" if listing.unsafe else "missing"
        if not listing.unsafe:  # a folder that could not be listed says nothing of its files
            gone += [r.capture_id for r in absent if r.archived == "no"]
        if not present:
            if any(r.archived == "no" for r in absent):
                held_back[unseen] += 1
            continue
        if sid in unclear or sid not in activity or not curator.is_closed(
                activity[sid], open_session=open_session, now=moment):
            held_back["open"] += 1
            continue
        if absent and moment - activity[sid].last_attempt < MISSING_WAIT:
            held_back[unseen] += 1  # it may come back (a syncer, a folder readable again)
            continue
        if failed[sid] >= RETRIES_A_DAY:
            held_back["retries"] += 1
            continue
        ready.append((sid, present))
    if ready and announce is not None:
        announce(len(ready))  # before the first read: the wait is never silent

    def stop() -> bool:
        return interrupted() or (tried > 0 and spent())

    for sid, present in ready:
        if interrupted():
            stopped = "interrupted"
            break
        if tried:  # the first session ready is always done: every pass makes progress
            if tried >= PASS_SESSIONS_MAX:
                stopped = "sessions"
                break
            if reads + len(present) > PASS_CAPTURES_MAX:
                stopped = "captures"
                break
            if spent():
                stopped = "time"
                break
        only = frozenset(r.capture_id for r in present)
        scan = curation_plan.own_captures(root, key, rows, only=only, listing=listing,
                                          stop=stop)
        if scan.stopped:  # nothing of this session is written: it waits, whole
            stopped = "interrupted" if interrupted() else "time"
            break
        tried += 1
        reads += len(present)
        _mark_changed(conn, scan, only)
        for group in sorted(curator.group_sessions(scan.captures), key=lambda g: g.folder):
            (today,) = conn.execute(
                "SELECT COUNT(*) FROM memory_curations WHERE kind = 'digest' AND day = ? AND "
                "state IN ('applied', 'pending', 'uncertain')", (day,)).fetchone()
            if today >= DAY_DIGESTS_MAX:
                stopped = "cap_day"
                problems.append(("cap_day", f"{DAY_DIGESTS_MAX} digests were already written "
                                 "today, the most one day writes; the rest waits for tomorrow"))
                break
            made = _digest(conn, root, key, group, machine=machine, moment=moment, day=day)
            if isinstance(made, Written):
                written.append(made)
            elif made is not None:
                # Review of #86, item 8: the session is skipped, its refusal recorded; the
                # pass goes on with the next one.
                problems.append(made)
        if stopped:
            break
    _mark_place(conn, gone, [r.capture_id for session in candidates.values() for r in session
                             if r.archived == "missing" and r.capture_id in placed])
    done = {w.session_id for w in written}
    left = sum(1 for sid, session in candidates.items() if sid not in done and any(
        r.capture_id in placed or (r.archived == "no" and r.capture_id not in gone)
        for r in session))
    return PassOutcome("done", "ok", f"{len(written)} digest(s) written", tuple(written),
                       tuple(problems), left, stopped, tuple(sorted(held_back.items())))


def _mark_changed(conn: sqlite3.Connection, scan: curation_plan.Scan,
                  only: frozenset[str]) -> None:
    """A capture read whose bytes no longer match its row is `changed_outside` (D6's state;
    D3: never tried again)."""
    changed = [ident for ident, why in scan.unread.items()
               if why == "changed_outside" and ident in only]
    if not changed:
        return
    with transaction(conn):
        for ident in changed:
            conn.execute("UPDATE memory_captures SET archived = 'changed_outside' "
                         "WHERE capture_id = ? AND archived IN ('no', 'missing')", (ident,))


def _mark_place(conn: sqlite3.Connection, gone: list[str], back: list[str]) -> None:
    """Review of #86, item 2: `missing` is what the last complete listing saw, never a verdict.
    A capture not at its path (every capture folder listed safely) becomes `missing`; one
    `missing` whose name is back becomes `no` again (its bytes are checked when it is read)."""
    if not gone and not back:
        return
    with transaction(conn):
        for ident in gone:
            conn.execute("UPDATE memory_captures SET archived = 'missing' "
                         "WHERE capture_id = ? AND archived = 'no'", (ident,))
        for ident in back:
            conn.execute("UPDATE memory_captures SET archived = 'no' "
                         "WHERE capture_id = ? AND archived = 'missing'", (ident,))


def _digest(conn: sqlite3.Connection, root: Path, key: bytes, group: curator.SessionGroup, *,
            machine: str, moment: datetime, day: str) -> Written | tuple[str, str] | None:
    """One session's digest: its row and sources first (`pending`, with the keyed hashes of
    the path and the bytes it will have), then the write, then the outcome. None: skipped
    (its captures are already in another digest). Captures that cannot be put into a digest
    (`render_digest` refuses them) leave a `format` row and are never tried again (review of
    #86, item 8)."""
    ident = curator.new_curation_id()
    try:
        digest = curator.render_digest(group, machine=machine, curation_id=ident)
    except ValueError:
        digest = None
    sources = digest.captures if digest is not None else tuple(
        turn.capture_id for turn in group.turns)
    stamp = _stamp(moment)
    with transaction(conn):
        for source in sources:  # one literal statement per source (sqlmodel D9)
            (taken,) = conn.execute(
                "SELECT COUNT(*) FROM memory_curation_sources AS s JOIN memory_curations AS c "
                "ON c.curation_id = s.curation_id WHERE c.kind = 'digest' AND c.state IN "
                "('applied', 'pending', 'uncertain') AND s.capture_id = ?",
                (source,)).fetchone()
            if taken:
                return None
        if digest is None:
            conn.execute(
                "INSERT INTO memory_curations (curation_id, kind, session_id, state, code, day, "
                "created_at, updated_at) VALUES (?, 'digest', ?, 'refused', 'format', ?, ?, ?)",
                (ident, group.session_id, day, stamp, stamp))
        else:
            conn.execute(
                "INSERT INTO memory_curations (curation_id, kind, session_id, state, code, "
                "path_hmac, content_hmac, note_bytes, day, created_at, updated_at) VALUES (?, "
                "'digest', ?, 'pending', 'pending', ?, ?, ?, ?, ?, ?)",
                (ident, group.session_id,
                 _hmac(key, PATH_DOMAIN, digest.relative.encode("utf-8")),
                 _hmac(key, CONTENT_DOMAIN, digest.data), len(digest.data), day, stamp, stamp))
        conn.executemany("INSERT INTO memory_curation_sources (curation_id, capture_id) "
                         "VALUES (?, ?)", [(ident, source) for source in sources])
    if digest is None:
        return "format", ("the captures of a session cannot be put into a digest; they are "
                          "not tried again")
    try:
        relative = write_digest(root, group.project, digest.name, digest.data,
                                temp_name_for(ident, TEMP_STEP))
    except DecisionRefused as refused:
        code = refused.code if refused.code in DIGEST_CODES else "write_failed"
        _finish_digest(conn, ident, "refused", code, moment)
        return code, str(refused)
    except DecisionUncertain as exc:
        _finish_digest(conn, ident, "uncertain", "uncertain", moment)
        return "uncertain", str(exc)
    _finish_digest(conn, ident, "applied", "ok", moment)
    return Written(ident, relative, group.session_id, len(sources))


# -- after a pass that died (D3) ----------------------------------------------------------------


def _reconcile(conn: sqlite3.Connection, root: Path, key: bytes, moment: datetime) -> None:
    """Every digest row left `pending` or `uncertain` (by a process that died, or a temporary
    file that could not be removed) is resolved from the vault, or left as it is when the
    vault cannot say."""
    unresolved = conn.execute(
        "SELECT curation_id, session_id, path_hmac, content_hmac FROM memory_curations "
        "WHERE kind = 'digest' AND state IN ('pending', 'uncertain') ORDER BY created_at"
    ).fetchall()
    if not unresolved:
        return
    paths, unsafe = curation_plan.digest_files(root)
    by_hmac = {_hmac(key, PATH_DOMAIN, "/".join(parts).encode("utf-8")): parts
               for parts in paths}
    folders, _ = curation_plan.capture_folders(root)
    for ident, _sid, path_hmac, content_hmac in unresolved:
        temp = temp_name_for(ident, TEMP_STEP)
        parts = by_hmac.get(path_hmac or "")
        if parts is None:
            if unsafe:
                continue  # a folder that cannot be read safely may hold it: undecided
            if not all(drop_digest_temp(root, _project(folder), temp) for folder in folders):
                continue
            _finish_digest(conn, ident, "refused", "write_failed", moment)
            continue
        if not drop_digest_temp(root, _project(parts[:-1]), temp):
            continue  # its temporary file is held open: the next pass tries again
        file = look_up(root, "/".join(parts))
        try:
            raw = read_vault_file(file) if file is not None else None
        except SkippedRead:
            raw = None
        if raw is None:
            continue
        if hmac.compare_digest(content_hmac or "", _hmac(key, CONTENT_DOMAIN, raw)):
            _finish_digest(conn, ident, "applied", "ok", moment)
        else:
            _finish_digest(conn, ident, "refused", "changed_outside", moment)


def _project(folder: tuple[str, ...]) -> str | None:
    return folder[1] if folder[0] == "projects" else None


# -- what `/curate` says -----------------------------------------------------------------------


def status(conn: sqlite3.Connection, *, open_session: str | None = None,
           now: datetime | None = None) -> Status:
    """The last pass (when, and how many digests it wrote), the sessions whose captures wait
    for a digest and why (not closed yet; refused today and tried again), the captures not
    found where they were written, those found changed outside the harness, and the sessions
    that cannot be summarised. Database only."""
    moment = now or datetime.now(UTC)
    last = conn.execute(
        "SELECT created_at, updated_at FROM memory_curations WHERE kind = 'run' AND state = "
        "'applied' ORDER BY updated_at DESC, curation_id DESC LIMIT 1").fetchone()
    last_run = digests = None
    if last is not None:
        last_run = _aware(last[1])
        (digests,) = conn.execute(
            "SELECT COUNT(*) FROM memory_curations WHERE kind = 'digest' AND state = 'applied' "
            "AND created_at >= ? AND created_at <= ?", (last[0], last[1])).fetchone()
    rows = curation_plan.capture_rows(conn)
    waiting = {sid for sid, held in _waiting(rows, _held(conn)).items()
               if any(row.archived == "no" for row in held)}
    activity, unclear = curation_plan.activities(rows)
    not_closed = sum(1 for sid in waiting if sid in unclear or sid not in activity
                     or not curator.is_closed(activity[sid], open_session=open_session,
                                              now=moment))
    failed = _failed_today(conn, moment.astimezone().strftime("%Y-%m-%d"))
    states = Counter(row.archived for row in rows if row.state == "applied")
    (_, large, unformed) = NOT_RETRIED
    (refused,) = conn.execute(
        "SELECT COUNT(DISTINCT session_id) FROM memory_curations WHERE kind = 'digest' AND "
        "state = 'refused' AND code IN (?, ?)", (large, unformed)).fetchone()
    return Status(last_run, int(digests or 0), len(waiting), states["changed_outside"],
                  not_closed, sum(1 for sid in waiting if failed[sid]), states["missing"],
                  int(refused))
