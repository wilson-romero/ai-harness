"""memory-curator D3, D4, D11, D12 (slice D2, task 2.3): one pass of the curator
(`harness/curation_flow.py`). Its switches, its bounds (20 sessions, 400 captures, 2 s, 100
digests a day), the single curator of a data folder (`running` row, `busy`), what a pass that
dies at each step leaves and how the next one resumes without a duplicate, and that it never
raises. A copy of the synthetic vault; no provider."""

from __future__ import annotations

import shutil
import sqlite3
import statistics
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from harness import curation_flow, curation_plan
from harness.core.errors import DataDirInsideVault, MemoryNotConfigured
from harness.memory import capture, curator, decisions
from harness.memory.notes import parse_frontmatter
from harness.storage.database import open_database, transaction
from tests.conftest import VAULT_FIXTURE, fingerprint
from tests.curation_support import (
    ENV,
    age,
    digests,
    make_capture,
    new_session,
    plant_session,
)

CANARY = "CANARIO-CURADOR-8841"


class Died(BaseException):
    """A process killed at an injected point: not an Exception, so nothing catches it."""


def run(conn, data_dir, vault, *, environ=ENV, open_session=None, now=None, clock=None):
    def root():
        if vault is None:
            raise MemoryNotConfigured("no vault")
        return vault.resolve()

    extra = {} if clock is None else {"clock": clock}
    moment = now or datetime.now(UTC)
    return curation_flow.curate_pass(conn, data_dir=data_dir, environ=environ, vault=root,
                                     open_session=open_session, now=lambda: moment, **extra)


def rows(conn, kind=None):
    sql = "SELECT * FROM memory_curations" + (" WHERE kind = ?" if kind else "") + \
        " ORDER BY created_at, curation_id"
    return conn.execute(sql, (kind,) if kind else ()).fetchall()


def closed(conn, data_dir, vault, *, project="demo-alpha", turns=3, message="pregunta {n}"):
    held = new_session(conn, project)
    for n in range(1, turns + 1):
        make_capture(conn, data_dir, vault, held, message=message.format(n=n),
                     answer=f"respuesta {n}")
    age(conn, held)
    return held


# -- what a pass writes ---------------------------------------------------------------------------


def test_a_closed_session_gets_one_digest_and_its_record_holds_no_text(conn, data_dir, vault):
    held = closed(conn, data_dir, vault, message=f"pregunta {{n}} {CANARY}")
    before = fingerprint(vault)
    outcome = run(conn, data_dir, vault)
    assert (outcome.state, outcome.code) == ("done", "ok")
    (written,) = outcome.written
    assert written.relative.startswith("projects/demo-alpha/sessions/harness/")
    assert "-harness-resumen-" in written.relative and written.captures == 3
    after = fingerprint(vault)
    assert set(after) - set(before) == {written.relative}
    assert {k: v for k, v in after.items() if k in before and k != "projects/demo-alpha/"
            "sessions/harness"} == {k: v for k, v in before.items()
                                    if k != "projects/demo-alpha/sessions/harness"}
    text = (vault / written.relative).read_text(encoding="utf-8")
    fields = parse_frontmatter(text)[0].fields
    assert (fields["origin"], fields["captures"], fields["session_id"]) == (
        "curated", "3", str(held.session_id))
    assert fields["curation_id"] == written.curation_id
    (row,) = rows(conn, "digest")
    assert (row["state"], row["code"], row["session_id"]) == ("applied", "ok",
                                                              str(held.session_id))
    assert len(row["path_hmac"]) == 64 and len(row["content_hmac"]) == 64
    assert row["note_bytes"] == len(text.encode())
    sources = conn.execute("SELECT capture_id FROM memory_curation_sources WHERE "
                           "curation_id = ?", (written.curation_id,)).fetchall()
    assert len(sources) == 3
    (run_row,) = rows(conn, "run")
    assert (run_row["state"], run_row["session_id"]) == ("applied", None)
    dump = "\n".join(conn.iterdump())
    assert CANARY not in dump and written.relative not in dump and "resumen" not in dump


def test_a_session_without_a_project_gets_its_digest_in_daily(conn, data_dir, vault):
    closed(conn, data_dir, vault, project=None)
    (written,) = run(conn, data_dir, vault).written
    assert written.relative.startswith("daily/harness/") and written.relative.count("/") == 2


def test_the_session_open_in_this_process_is_not_curated(conn, data_dir, vault):
    held = closed(conn, data_dir, vault)
    before = fingerprint(vault)
    outcome = run(conn, data_dir, vault, open_session=str(held.session_id))
    assert outcome.written == () and fingerprint(vault) == before
    assert rows(conn, "digest") == []


def test_a_session_younger_than_an_hour_waits(conn, data_dir, vault):
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held)
    age(conn, held, hours=0.5)
    outcome = run(conn, data_dir, vault)
    assert outcome.written == () and outcome.waiting == 1


def test_twice_is_one_digest_per_session_with_the_same_bytes(conn, data_dir, vault):
    closed(conn, data_dir, vault)
    closed(conn, data_dir, vault, project=None)
    first = run(conn, data_dir, vault)
    assert len(first.written) == 2
    made = {r: (vault / r).read_bytes() for r in digests(vault)}
    again = run(conn, data_dir, vault)
    assert again.written == () and again.state == "done"
    assert {r: (vault / r).read_bytes() for r in digests(vault)} == made
    assert len(rows(conn, "digest")) == 2


def test_a_resumed_session_gets_a_second_digest_and_the_first_never_changes(
        conn, data_dir, vault):
    """Una sesión retomada: two more turns, closed again, make a second digest."""
    held = closed(conn, data_dir, vault)
    (first,) = run(conn, data_dir, vault).written
    kept = (vault / first.relative).read_bytes()
    later = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    for n in (4, 5):
        make_capture(conn, data_dir, vault, held, message=f"pregunta {n}", now=later)
    age(conn, held)
    (second,) = run(conn, data_dir, vault).written
    assert second.relative != first.relative and second.captures == 2
    text = (vault / second.relative).read_text(encoding="utf-8")
    assert parse_frontmatter(text)[0].fields["captures"] == "2"
    assert (vault / first.relative).read_bytes() == kept


def test_a_digest_is_never_itself_a_source(conn, data_dir, vault):
    """A digest is in the capture folder, but it is never read as a capture: the next pass
    finds nothing to summarise, whatever it says."""
    closed(conn, data_dir, vault)
    run(conn, data_dir, vault)
    scan = curation_plan.own_captures(vault.resolve(), curation_plan_key(data_dir),
                                      curation_plan.capture_rows(conn))
    assert all(not capture.is_digest_name(t.name) for t in scan.captures)
    assert run(conn, data_dir, vault).written == ()


def curation_plan_key(data_dir):
    from harness.mcp.audit import args_key

    return args_key(data_dir)


# -- switches -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "on"), [(None, True), ("on", True), ("off", False),
                                           ("quizas", False), ("", False), ("ON", False),
                                           (" on", False)])
def test_the_switch_of_the_environment_fails_closed(value, on):
    environ = {} if value is None else {curation_flow.CURATE_ENV: value}
    assert curation_flow.curate_setting(environ)[0] is on
    if not on:
        why = curation_flow.curate_setting(environ)[1]
        assert ("=off" in why) if value == "off" else ("not valid" in why)


@pytest.mark.parametrize("value", ["off", "quizas"])
def test_off_or_not_valid_writes_nothing(conn, data_dir, vault, value):
    closed(conn, data_dir, vault)
    before = fingerprint(vault)
    outcome = run(conn, data_dir, vault, environ={**ENV, curation_flow.CURATE_ENV: value})
    assert (outcome.state, outcome.code) == ("skipped", "curate_off_env")
    assert fingerprint(vault) == before and rows(conn) == []


@pytest.mark.parametrize(("environ", "code"), [({}, "machine_not_set"),
                                               ({"HARNESS_MEMORY_MACHINE": "../x"},
                                                "machine_invalid")])
def test_without_a_valid_machine_nothing_is_written(conn, data_dir, vault, environ, code):
    closed(conn, data_dir, vault)
    before = fingerprint(vault)
    outcome = run(conn, data_dir, vault, environ=environ)
    assert (outcome.state, outcome.code) == ("skipped", code)
    assert fingerprint(vault) == before and rows(conn) == []


def test_without_a_vault_nothing_is_written(conn, data_dir, vault):
    closed(conn, data_dir, vault)
    before = fingerprint(vault)
    assert run(conn, data_dir, None).code == "no_vault"
    assert fingerprint(vault) == before and rows(conn) == []


def test_a_data_folder_inside_the_vault_writes_nothing(conn, data_dir, vault):
    def root():
        raise DataDirInsideVault("inside")

    outcome = curation_flow.curate_pass(conn, data_dir=data_dir, environ=ENV, vault=root,
                                        open_session=None)
    assert outcome.code == "data_dir_in_vault" and rows(conn) == []


def test_capture_off_does_not_stop_curating_what_was_captured(conn, data_dir, vault):
    """D12: `HARNESS_MEMORY_CAPTURE=off` writes no new capture; the ones written are still
    summarised."""
    closed(conn, data_dir, vault)
    outcome = run(conn, data_dir, vault, environ={**ENV, "HARNESS_MEMORY_CAPTURE": "off"})
    assert len(outcome.written) == 1


# -- bounds (D3) ---------------------------------------------------------------------------------


def test_at_most_twenty_sessions_a_pass_and_the_rest_in_the_next(conn, data_dir, vault):
    for _ in range(23):
        plant_session(conn, data_dir, vault, turns=1)
    first = run(conn, data_dir, vault)
    assert len(first.written) == curation_flow.PASS_SESSIONS_MAX == 20
    assert first.waiting == 3
    assert len(run(conn, data_dir, vault).written) == 3
    assert len(digests(vault)) == 23


def test_at_most_four_hundred_captures_are_read_a_pass(conn, data_dir, vault, monkeypatch):
    for _ in range(5):
        plant_session(conn, data_dir, vault, turns=100)
    read: list[str] = []
    real = curation_plan._read_capture

    def counting(root, key, parts, matches):
        read.append(parts[-1])
        return real(root, key, parts, matches)

    monkeypatch.setattr(curation_plan, "_read_capture", counting)
    first = run(conn, data_dir, vault)
    assert len(read) == curation_flow.PASS_CAPTURES_MAX == 400
    assert len(first.written) == 4 and first.waiting == 1
    read.clear()
    assert len(run(conn, data_dir, vault).written) == 1 and len(read) == 100


def test_the_pass_stops_at_two_seconds_and_the_rest_waits(conn, data_dir, vault):
    """M11: with a clock that moves 1.5 s at each look, the second session waits."""
    for _ in range(3):
        plant_session(conn, data_dir, vault, turns=1)
    ticks = iter(float(n) * 1.5 for n in range(1000))
    outcome = run(conn, data_dir, vault, clock=lambda: next(ticks))
    assert 1 <= len(outcome.written) < 3 and outcome.waiting >= 1


def test_at_most_one_hundred_digests_a_local_day(conn, data_dir, vault):
    now = datetime.now(UTC)
    day = now.astimezone().strftime("%Y-%m-%d")
    filler = new_session(conn)
    stamp = now.isoformat()
    with transaction(conn):
        conn.executemany(
            "INSERT INTO memory_curations (curation_id, kind, session_id, state, code, day, "
            "created_at, updated_at) VALUES (?, 'digest', ?, 'applied', 'ok', ?, ?, ?)",
            [(curator.new_curation_id(), str(filler.session_id), day, stamp, stamp)
             for _ in range(curation_flow.DAY_DIGESTS_MAX - 1)])
    for _ in range(3):
        plant_session(conn, data_dir, vault, turns=1)
    outcome = run(conn, data_dir, vault, now=now)
    assert len(outcome.written) == 1
    assert ("cap_day" in dict(outcome.problems)) and outcome.waiting == 2
    assert run(conn, data_dir, vault, now=now).written == ()


# -- a single curator (D3) -----------------------------------------------------------------------


def _running(conn, minutes_ago: float) -> str:
    ident = curator.new_curation_id()
    stamp = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()
    with transaction(conn):
        conn.execute("INSERT INTO memory_curations (curation_id, kind, state, code, day, "
                     "created_at, updated_at) VALUES (?, 'run', 'running', 'running', "
                     "'2026-12-01', ?, ?)", (ident, stamp, stamp))
    return ident


def test_another_live_curator_makes_this_pass_busy_and_silent(conn, data_dir, vault):
    """M12."""
    closed(conn, data_dir, vault)
    _running(conn, minutes_ago=1)
    before = fingerprint(vault)
    outcome = run(conn, data_dir, vault)
    assert (outcome.state, outcome.code) == ("busy", "busy") and outcome.problems == ()
    assert fingerprint(vault) == before and rows(conn, "digest") == []


def test_the_running_row_of_a_dead_process_is_taken(conn, data_dir, vault):
    closed(conn, data_dir, vault)
    stale = _running(conn, minutes_ago=11)
    outcome = run(conn, data_dir, vault)
    assert len(outcome.written) == 1
    (old,) = conn.execute("SELECT state FROM memory_curations WHERE curation_id = ?",
                          (stale,)).fetchall()
    assert old[0] == "uncertain"
    assert conn.execute("SELECT COUNT(*) FROM memory_curations WHERE state = 'running'"
                        ).fetchone()[0] == 0


def test_two_curators_at_once_write_one_digest_per_session(conn, data_dir, vault, monkeypatch):
    """Two connections, two threads: one writes, the other is `busy`; nothing breaks."""
    for _ in range(3):
        plant_session(conn, data_dir, vault, turns=2)
    inside = threading.Event()
    go_on = threading.Event()
    real = curation_flow.write_digest

    def slow(*args, **kwargs):
        inside.set()
        go_on.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(curation_flow, "write_digest", slow)
    results: dict[str, object] = {}

    def first():
        own = open_database(data_dir)
        try:
            results["first"] = run(own, data_dir, vault)
        finally:
            own.close()

    thread = threading.Thread(target=first)
    thread.start()
    assert inside.wait(10)
    other = open_database(data_dir)
    try:
        results["second"] = run(other, data_dir, vault)
    finally:
        other.close()
    go_on.set()
    thread.join(20)
    assert results["second"].code == "busy" and results["second"].written == ()
    assert len(results["first"].written) == 3
    assert len(digests(vault)) == 3 and len(rows(conn, "digest")) == 3


# -- it never raises (D3) ------------------------------------------------------------------------


@pytest.mark.parametrize("where", [
    (curation_plan, "capture_rows"), (curation_plan, "own_captures"),
    (curator, "render_digest"), (curation_flow, "write_digest"), (curation_flow, "args_key"),
    (curator, "group_sessions"), (curation_plan, "digest_files"),
])
def test_an_error_at_any_step_never_reaches_the_conversation(conn, data_dir, vault,
                                                            monkeypatch, where):
    """M13: the error is an outcome; no `running` row is left behind."""
    closed(conn, data_dir, vault)
    module, name = where

    def boom(*args, **kwargs):
        raise RuntimeError("inyectado")

    monkeypatch.setattr(module, name, boom)
    outcome = run(conn, data_dir, vault)
    assert outcome.state in ("failed", "done")
    if outcome.state == "failed":
        assert outcome.code == "uncertain" and "RuntimeError" in outcome.detail
    assert conn.execute("SELECT COUNT(*) FROM memory_curations WHERE state = 'running'"
                        ).fetchone()[0] == 0


def test_a_database_that_is_locked_is_busy_not_an_error(conn, data_dir, vault):
    closed(conn, data_dir, vault)
    other = sqlite3.connect(data_dir / "harness.sqlite3", timeout=0.1, isolation_level=None)
    try:
        other.execute("BEGIN IMMEDIATE")
        conn.execute("PRAGMA busy_timeout = 100")
        outcome = run(conn, data_dir, vault)
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert outcome.code == "busy" and outcome.written == ()


# -- a pass that dies, and the next one (D3: idempotent) -----------------------------------------


@pytest.mark.parametrize("point", ["before_write", "after_temp", "after_link",
                                   "after_publish"])
def test_a_pass_that_dies_is_resumed_without_a_duplicate(conn, data_dir, vault, monkeypatch,
                                                         point):
    held = closed(conn, data_dir, vault)
    real_write = decisions._write_temp
    real_publish = decisions._publish

    if point == "before_write":
        def die(*args, **kwargs):
            raise Died()
        monkeypatch.setattr(curation_flow, "write_digest", die)
    elif point == "after_temp":
        def die(*args, **kwargs):
            real_write(*args, **kwargs)
            raise Died()
        monkeypatch.setattr(decisions, "_write_temp", die)
    elif point == "after_link":
        def die(*args, **kwargs):
            real_publish(*args, **kwargs)
            raise Died()
        monkeypatch.setattr(decisions, "_publish", die)
    else:
        def die(*args, **kwargs):
            raise Died()
        monkeypatch.setattr(curation_flow, "_finish_digest", die)

    with pytest.raises(Died):
        run(conn, data_dir, vault)
    monkeypatch.undo()
    later = datetime.now(UTC) + timedelta(minutes=11)  # the dead pass's `running` row is stale
    outcome = run(conn, data_dir, vault, now=later)
    assert outcome.state == "done"
    made = digests(vault)
    assert len(made) == 1, made
    applied = conn.execute("SELECT COUNT(*) FROM memory_curations WHERE kind = 'digest' AND "
                           "state = 'applied'").fetchone()[0]
    assert applied == 1
    text = (vault / made[0]).read_text(encoding="utf-8")
    assert parse_frontmatter(text)[0].fields["session_id"] == str(held.session_id)
    folder = vault / made[0].rpartition("/")[0]
    assert not [p.name for p in folder.iterdir() if p.name.startswith(".")]
    assert (vault / made[0]).stat().st_nlink == 1
    assert run(conn, data_dir, vault, now=later).written == ()
    assert digests(vault) == made


def test_a_digest_of_an_unfinished_row_changed_outside_is_never_taken_nor_redone(
        conn, data_dir, vault, monkeypatch):
    """The file of a row left `pending` was edited by someone else before the next pass: it
    is not the harness's, it is not overwritten, and its captures are not summarised again."""
    closed(conn, data_dir, vault)
    real = decisions._publish

    def die(*args, **kwargs):
        real(*args, **kwargs)
        raise Died()

    monkeypatch.setattr(decisions, "_publish", die)
    with pytest.raises(Died):
        run(conn, data_dir, vault)
    monkeypatch.undo()
    (made,) = digests(vault)
    path = vault / made
    for leftover in path.parent.iterdir():
        if leftover.name.startswith("."):
            leftover.unlink()
    path.write_bytes(path.read_bytes() + "\nedición ajena\n".encode())
    edited = path.read_bytes()
    later = datetime.now(UTC) + timedelta(minutes=11)
    outcome = run(conn, data_dir, vault, now=later)
    assert outcome.written == () and digests(vault) == [made]
    assert path.read_bytes() == edited
    (row,) = rows(conn, "digest")
    assert (row["state"], row["code"]) == ("refused", "changed_outside")
    assert run(conn, data_dir, vault, now=later).written == ()


# -- what is read (D2) --------------------------------------------------------------------------


def test_a_capture_changed_outside_is_left_out_and_counted(conn, data_dir, vault):
    held = new_session(conn)
    paths = [make_capture(conn, data_dir, vault, held, message=f"pregunta {n}")
             for n in range(3)]
    age(conn, held)
    changed = vault / paths[1]
    changed.write_bytes(changed.read_bytes().replace(b"pregunta 1", b"pregunta X"))
    kept = changed.read_bytes()
    (written,) = run(conn, data_dir, vault).written
    text = (vault / written.relative).read_text(encoding="utf-8")
    assert "pregunta X" not in text and "pregunta 1" not in text and written.captures == 2
    assert changed.read_bytes() == kept
    assert curation_flow.status(conn).changed_outside == 1


def test_a_planted_capture_is_never_read_cited_or_moved(conn, data_dir, vault):
    held = closed(conn, data_dir, vault, turns=1)
    note = capture.render_capture(
        capture.Turn(f"plantada {CANARY}", "ok"), session_id=str(held.session_id),
        project="demo-alpha", machine="equipo-demo", ident=capture.new_capture_id(), number=2,
        moment=datetime(2026, 12, 1, 9, 0, 0))
    planted = vault / note.relative
    planted.write_bytes(note.data)
    (written,) = run(conn, data_dir, vault).written
    assert CANARY not in (vault / written.relative).read_text(encoding="utf-8")
    assert planted.read_bytes() == note.data and written.captures == 1


def test_a_capture_whose_file_is_gone_is_counted_and_its_session_summarised_after_a_day(
        conn, data_dir, vault):
    """Review of #86, item 2: `missing` is not a verdict from one look. The session waits
    while the file may come back (MISSING_WAIT after its last capture), then is summarised
    without it; the capture stays `missing`, counted, and looked for again at each pass."""
    held = new_session(conn)
    paths = [make_capture(conn, data_dir, vault, held) for _ in range(2)]
    age(conn, held)
    (vault / paths[0]).unlink()
    first = run(conn, data_dir, vault)
    assert first.written == () and dict(first.held_back) == {"missing": 1}
    assert conn.execute("SELECT archived FROM memory_captures ORDER BY turn").fetchall()[0][0] \
        == "missing"
    assert curation_flow.status(conn).missing == 1
    later = datetime.now(UTC) + curation_flow.MISSING_WAIT
    (written,) = run(conn, data_dir, vault, now=later).written
    assert written.captures == 1
    assert curation_flow.status(conn, now=later).missing == 1


# -- what /curate says ---------------------------------------------------------------------------


def test_the_status_counts_the_last_run_and_what_waits(conn, data_dir, vault):
    closed(conn, data_dir, vault)
    young = new_session(conn)
    make_capture(conn, data_dir, vault, young)
    before = curation_flow.status(conn)
    assert before.last_run is None and before.waiting == 2
    run(conn, data_dir, vault)
    after = curation_flow.status(conn)
    assert after.last_run is not None and after.last_digests == 1 and after.waiting == 1


# -- time (D3): a pass of the largest size, and how it grows -------------------------------------


def _timed_pass(tmp_path, sessions: int, per: int = 20) -> float:
    """One pass over `sessions` closed sessions of `per` planted captures, in a fresh vault
    and data folder; the pass's own 2 s bound is lifted (clock frozen) so the whole work is
    timed. Every session gets its digest."""
    base = tmp_path / f"t{sessions}-{time.perf_counter_ns()}"
    vault = base / "vault"
    shutil.copytree(VAULT_FIXTURE, vault)
    data_dir = base / "data"
    data_dir.mkdir(parents=True)
    own = open_database(data_dir)
    try:
        for n in range(sessions):
            plant_session(own, data_dir, vault, turns=per,
                          project="demo-alpha" if n % 2 else None)
        start = time.perf_counter()
        outcome = run(own, data_dir, vault, clock=lambda: 0.0)
        took = time.perf_counter() - start
    finally:
        own.close()
    assert len(outcome.written) == sessions == len(digests(vault))
    return took


@pytest.mark.serial
def test_a_pass_of_twenty_sessions_and_four_hundred_captures_fits_its_two_seconds(tmp_path):
    """D3: the largest pass (20 sessions, 400 captures) does its whole work within the pass's
    own bound, so that a pass at the opening is never the reason a session waits. Measured on
    the Mac: median 0.17 s. Serial: a wall-clock bound on work the test itself does."""
    took = statistics.median(_timed_pass(tmp_path, 20) for _ in range(3))
    print(f"20 sessions / 400 captures: {took:.3f} s")
    assert took < curation_flow.PASS_SECONDS


@pytest.mark.serial
def test_a_pass_grows_linearly_with_the_captures(tmp_path):
    """Four times the captures (80 -> 320) take less than eight times as long: no quadratic
    step. Measured on the Mac: x1.83, x1.97, x2.25 at each doubling."""
    small = statistics.median(_timed_pass(tmp_path, 4) for _ in range(3))
    large = statistics.median(_timed_pass(tmp_path, 16) for _ in range(3))
    print(f"80 captures {small:.3f} s, 320 captures {large:.3f} s, x{large / small:.2f}")
    assert large < 8 * small
