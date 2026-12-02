"""memory-curator D3 (slice D2), independent review of #86: a pass always makes progress and its
clock is a real bound (item 1); a capture not found is never a verdict from one look (item 2);
a refusal that would repeat never blocks the other sessions, and one that may pass is tried
again, a bounded number of times (item 8). A copy of the synthetic vault; no provider. The slow
vault is simulated by a clock that moves with each file read, so these run fast and the same
everywhere; `test_a_slow_vault_in_real_time` measures it with real delays (serial)."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime, timedelta

import pytest

from harness import curation_flow, curation_plan
from harness.memory import curator
from harness.memory.decisions import DecisionRefused
from tests.curation_support import ENV, age, digests, make_capture, new_session, plant_session


def run(conn, data_dir, vault, *, now=None, clock=None, open_session=None):
    extra = {} if clock is None else {"clock": clock}
    moment = now or datetime.now(UTC)
    return curation_flow.curate_pass(conn, data_dir=data_dir, environ=ENV,
                                     vault=lambda: vault.resolve(), open_session=open_session,
                                     now=lambda: moment, **extra)


class SlowVault:
    """Each file read costs `delay` seconds of the pass's clock (and no real time)."""

    def __init__(self, monkeypatch, delay: float):
        self.now = 0.0
        self.delay = delay
        self.reads = 0
        real = curation_plan.read_vault_file

        def read(*args, **kwargs):
            self.now += delay
            self.reads += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(curation_plan, "read_vault_file", read)

    def clock(self) -> float:
        return self.now


def archived(conn) -> dict[str, int]:
    return dict(conn.execute("SELECT archived, COUNT(*) FROM memory_captures GROUP BY archived")
                .fetchall())


# -- item 1: the clock counts the reading, and every pass makes progress -------------------------


@pytest.mark.parametrize(("delay", "sessions", "turns"), [
    (0.005, 20, 20),  # the review's first repro: 3.0-3.2 s a pass, 0 written, for ever
    (0.005, 4, 100),
    (0.02, 1, 100),  # the review's second: 2.8 s, 0 written
    (0.02, 5, 100),  # the worst case designed for: 100 captures of one session at 20 ms
])
def test_a_slow_vault_writes_a_digest_at_every_pass_within_the_bound(
        conn, data_dir, vault, monkeypatch, delay, sessions, turns):
    for _ in range(sessions):
        plant_session(conn, data_dir, vault, turns=turns)
    slow = SlowVault(monkeypatch, delay)
    # A later session starts only within the 2 s and is left at the first read past them; the
    # first is always done whole: at most 2 s and one read, or one session's reads.
    bound = max(curation_flow.PASS_SECONDS + delay, turns * delay) + 1e-9
    passes = 0
    while True:
        start = slow.clock()
        outcome = run(conn, data_dir, vault, clock=slow.clock)
        took = slow.clock() - start
        passes += 1
        assert took <= bound, (passes, took)
        assert len(outcome.written) >= 1, (passes, outcome)
        if outcome.waiting == 0:
            break
        assert outcome.stopped == "time" and passes < 60
    assert len(digests(vault)) == sessions
    # A pass may read part of one session it then leaves (read again by the next): no more.
    assert sessions * turns <= slow.reads <= sessions * turns + (passes - 1) * turns
    print(f"{delay * 1000:g} ms x {sessions}x{turns}: {passes} pass(es)")


def test_the_first_ready_session_is_done_even_when_the_clock_is_already_spent(
        conn, data_dir, vault):
    """Whatever the clock says, a pass writes the oldest ready session and says it stopped."""
    for _ in range(3):
        plant_session(conn, data_dir, vault, turns=2)
    looks = iter([0.0, *[60.0] * 1000])
    outcome = run(conn, data_dir, vault, clock=lambda: next(looks))
    assert len(outcome.written) == 1 and outcome.stopped == "time" and outcome.waiting == 2


def test_a_session_left_while_it_was_read_is_not_written_nor_marked(
        conn, data_dir, vault, monkeypatch):
    first = plant_session(conn, data_dir, vault, turns=2)
    second = plant_session(conn, data_dir, vault, turns=5)
    slow = SlowVault(monkeypatch, 0.6)  # 2 reads of the first: 1.2 s; the second stops at 2 s
    outcome = run(conn, data_dir, vault, clock=slow.clock)
    assert [w.session_id for w in outcome.written] == [str(first.session_id)]
    assert outcome.stopped == "time" and slow.reads == 2 + 2
    assert archived(conn) == {"no": 7}
    (later,) = run(conn, data_dir, vault, clock=lambda: 0.0).written
    assert later.session_id == str(second.session_id) and later.captures == 5


def test_the_person_is_told_when_a_pass_stopped_for_time(conn, data_dir, vault, monkeypatch):
    from tests.unit.test_memory_curation_shell import converse

    for _ in range(2):
        plant_session(conn, data_dir, vault, turns=2)
    looks = iter([0.0, *[60.0] * 1000])
    real = curation_flow.curate_pass

    def spent_clock(*args, **kwargs):
        return real(*args, **{**kwargs, "clock": lambda: next(looks)})

    monkeypatch.setattr(curation_flow, "curate_pass", spent_clock)
    text, _ = converse(conn, data_dir, vault, ["/curate"])
    assert ("memory: the curator stopped at its 2 s; 1 session(s) wait for the next pass "
            "(/curate now)") in text
    assert "1 session(s) waiting (the last pass stopped at its 2 s)" in text


# -- item 2: `missing` is looked for again; a folder that cannot be listed marks nothing ---------


def _unlistable(monkeypatch, folder) -> None:
    """The capture folder cannot be listed during a pass (a permission, a syncer's lock)."""
    real = os.listdir
    where = os.path.abspath(folder)

    def listdir(path="."):
        if os.path.abspath(path) == where:
            raise PermissionError(13, "Permission denied", os.fspath(path))
        return real(path)

    monkeypatch.setattr(curation_plan.os, "listdir", listdir)


def test_a_folder_that_cannot_be_listed_marks_nothing_and_its_session_waits(
        conn, data_dir, vault, monkeypatch):
    """The review's chmod 000 repro: before, every capture became `missing` for ever."""
    held = plant_session(conn, data_dir, vault, turns=2)
    with monkeypatch.context() as patch:
        _unlistable(patch, vault / "projects/demo-alpha/sessions/harness")
        outcome = run(conn, data_dir, vault)
    assert outcome.written == () and dict(outcome.held_back) == {"unreadable": 1}
    assert archived(conn) == {"no": 2} and outcome.waiting == 1
    (written,) = run(conn, data_dir, vault).written
    assert written.session_id == str(held.session_id) and written.captures == 2


def test_files_gone_for_a_moment_are_summarised_when_they_are_back(conn, data_dir, vault):
    """A syncer that takes the files away during one pass: they are `missing`, the session
    waits, and the next pass that finds them intact summarises them whole."""
    held = new_session(conn)
    paths = [vault / make_capture(conn, data_dir, vault, held, message=f"pregunta {n}")
             for n in range(3)]
    age(conn, held)
    aside = vault.parent / "aparte"
    aside.mkdir()
    for path in paths:
        path.rename(aside / path.name)
    away = run(conn, data_dir, vault)
    assert away.written == () and archived(conn) == {"missing": 3}
    assert curation_flow.status(conn).missing == 3
    for path in paths:
        (aside / path.name).rename(path)
    (written,) = run(conn, data_dir, vault).written
    assert written.captures == 3 and archived(conn) == {"no": 3}
    assert curation_flow.status(conn).missing == 0


def test_a_capture_back_after_its_session_was_summarised_gets_its_own_digest(
        conn, data_dir, vault):
    held = new_session(conn)
    paths = [vault / make_capture(conn, data_dir, vault, held, message=f"pregunta {n}")
             for n in range(2)]
    age(conn, held)
    kept = paths[0].read_bytes()
    paths[0].unlink()
    later = datetime.now(UTC) + curation_flow.MISSING_WAIT
    (first,) = run(conn, data_dir, vault, now=later).written
    assert first.captures == 1 and archived(conn) == {"missing": 1, "no": 1}
    paths[0].write_bytes(kept)  # intact: the same bytes its row was written with
    (second,) = run(conn, data_dir, vault, now=later).written
    assert second.captures == 1 and second.session_id == first.session_id
    assert run(conn, data_dir, vault, now=later).written == ()


def test_curate_says_the_captures_not_found(conn, data_dir, vault):
    from tests.unit.test_memory_curation_shell import converse

    held = new_session(conn)
    paths = [make_capture(conn, data_dir, vault, held) for _ in range(2)]
    age(conn, held)
    (vault / paths[0]).unlink()
    text, _ = converse(conn, data_dir, vault, ["/curate now", "/curate"])
    assert ("1 session(s) waiting, 1 capture(s) not found where they were written (looked for "
            "at each pass)") in text


# -- item 8: a refusal that repeats never blocks; one that may pass is tried again ---------------


def _refusing(monkeypatch, sessions: dict[str, str]) -> list[str]:
    """`write_digest` refuses the digest of these sessions (by project folder's session id in
    the digest's frontmatter), with these codes; the others are written. Returns the order the
    sessions were tried in."""
    tried: list[str] = []
    real = curation_flow.write_digest

    def write(root, project, name, data, temp_name):
        sid = next(line.split(": ", 1)[1] for line in data.decode().splitlines()
                   if line.startswith("session_id: "))
        tried.append(sid)
        if sid in sessions:
            raise DecisionRefused(sessions[sid], "refused for the test")
        return real(root, project, name, data, temp_name)

    monkeypatch.setattr(curation_flow, "write_digest", write)
    return tried


@pytest.mark.parametrize("code", ["too_large", "format"])
def test_a_session_refused_for_good_never_blocks_the_others(
        conn, data_dir, vault, monkeypatch, code):
    stuck = plant_session(conn, data_dir, vault, turns=2)
    other = plant_session(conn, data_dir, vault, turns=2)
    if code == "format":
        real = curator.render_digest

        def render(group, **kwargs):
            if group.session_id == str(stuck.session_id):
                raise ValueError("not one session in one folder")
            return real(group, **kwargs)

        monkeypatch.setattr(curator, "render_digest", render)
    else:
        _refusing(monkeypatch, {str(stuck.session_id): code})
    outcome = run(conn, data_dir, vault)
    assert [w.session_id for w in outcome.written] == [str(other.session_id)]
    assert dict(outcome.problems).keys() == {code}
    again = run(conn, data_dir, vault)
    assert again.written == () and again.problems == ()  # not tried again
    status = curation_flow.status(conn)
    assert status.not_summarisable == 1 and status.waiting == 0


@pytest.mark.parametrize("code", ["unsafe_target", "write_failed", "conflict", "missing"])
def test_a_refusal_that_may_pass_is_tried_again(conn, data_dir, vault, monkeypatch, code):
    """Before: a passing `unsafe_target` held its captures for ever, and any refusal stopped
    the pass (the oldest session went first and blocked the rest)."""
    stuck = plant_session(conn, data_dir, vault, turns=2)
    other = plant_session(conn, data_dir, vault, turns=2)
    with monkeypatch.context() as patch:
        _refusing(patch, {str(stuck.session_id): code})
        first = run(conn, data_dir, vault)
    assert [w.session_id for w in first.written] == [str(other.session_id)]
    assert curation_flow.status(conn).retried == 1
    (again,) = run(conn, data_dir, vault).written
    assert again.session_id == str(stuck.session_id)


def test_a_session_refused_today_goes_after_the_others(conn, data_dir, vault, monkeypatch):
    stuck = plant_session(conn, data_dir, vault, turns=1)
    other = plant_session(conn, data_dir, vault, turns=1)
    monkeypatch.setattr(curation_flow, "PASS_SESSIONS_MAX", 1)
    tried = _refusing(monkeypatch, {str(stuck.session_id): "write_failed"})
    assert run(conn, data_dir, vault).written == () and tried == [str(stuck.session_id)]
    (written,) = run(conn, data_dir, vault).written
    assert written.session_id == str(other.session_id)


def test_a_session_is_tried_at_most_three_times_a_day(conn, data_dir, vault, monkeypatch):
    stuck = plant_session(conn, data_dir, vault, turns=1)
    tried = _refusing(monkeypatch, {str(stuck.session_id): "write_failed"})
    now = datetime.now(UTC)
    for _ in range(curation_flow.RETRIES_A_DAY + 2):
        run(conn, data_dir, vault, now=now)
    assert len(tried) == curation_flow.RETRIES_A_DAY == 3
    outcome = run(conn, data_dir, vault, now=now)
    assert dict(outcome.held_back) == {"retries": 1} and len(tried) == 3
    run(conn, data_dir, vault, now=now + timedelta(days=1))
    assert len(tried) == 4


# -- measured with real delays (the review's numbers) -------------------------------------------


@pytest.mark.serial
@pytest.mark.parametrize(("delay", "sessions", "turns"), [(0.005, 20, 20), (0.02, 1, 100)])
def test_a_slow_vault_in_real_time(conn, data_dir, vault, monkeypatch, delay, sessions, turns):
    """Real sleeps in the reader, the pass's real clock. Serial: a wall-clock bound on work the
    test itself does. Bound: the designed one (2 s and a read, or one session's reads) and
    0.5 s for the rest of the pass (listing, hashing, the digest's write)."""
    for _ in range(sessions):
        plant_session(conn, data_dir, vault, turns=turns)
    real = curation_plan.read_vault_file
    reads: list[float] = []

    def slow(*args, **kwargs):
        start = time.perf_counter()
        time.sleep(delay)  # a sleep lasts at least `delay`; what it really lasted is counted
        reads.append(time.perf_counter() - start)
        return real(*args, **kwargs)

    monkeypatch.setattr(curation_plan, "read_vault_file", slow)
    seen = []
    for _ in range(10):
        reads.clear()
        start = time.perf_counter()
        outcome = run(conn, data_dir, vault)
        took = time.perf_counter() - start
        bound = max(curation_flow.PASS_SECONDS + max(reads), sum(reads[:turns])) + 0.5
        seen.append((round(took, 2), len(outcome.written)))
        assert took <= bound and outcome.written, (seen, bound)
        if outcome.waiting == 0:
            break
    print(f"{delay * 1000:g} ms x {sessions}x{turns}: (seconds, digests) per pass {seen}")
    assert len(digests(vault)) == sessions
