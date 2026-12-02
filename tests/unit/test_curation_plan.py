"""memory-curator D3-D6 (slice D1): the plan of a pass, read-only. Which closed sessions would
get a digest and a line of context, which captures would go to the archive, which sessions
wait and why; a session already digested is not planned again; nothing is ever written, and
a pass that dies half way leaves the vault and the record as they were."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from harness import curation_plan
from harness.mcp.audit import args_key
from harness.storage.database import transaction, utc_now
from tests.conftest import fingerprint
from tests.unit.test_curation_sources import make_capture, new_session, plant, rendered

TODAY = date.today()
CANARY = "CANARIO-CURADOR-3319"


def age(conn, held, hours: float = 2) -> None:
    """The session's capture attempts were made `hours` ago (the clock of a later pass)."""
    then = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    with transaction(conn):
        conn.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                     (then, str(held.session_id)))


def plan(conn, data_dir, vault, *, open_session=None, machine="equipo-demo"):
    return curation_plan.plan_pass(conn, vault.resolve(), args_key(data_dir), machine=machine,
                                   open_session=open_session, now=datetime.now(UTC),
                                   today=TODAY)


def three_sessions(conn, data_dir, vault):
    alpha, daily, live = new_session(conn), new_session(conn, None), new_session(conn)
    for n in range(3):
        make_capture(conn, data_dir, vault, alpha, message=f"pregunta {n} {CANARY}",
                     answer=f"respuesta {CANARY}")
    make_capture(conn, data_dir, vault, daily, message="una pregunta sin proyecto larga")
    make_capture(conn, data_dir, vault, live, message="todavía hablando")
    age(conn, alpha)
    age(conn, daily)
    return alpha, daily, live


def test_two_closed_sessions_and_one_that_waits(conn, data_dir, vault):
    alpha, daily, live = three_sessions(conn, data_dir, vault)
    made = plan(conn, data_dir, vault)
    planned = {item.group.session_id: item for item in made.sessions}
    assert set(planned) == {str(alpha.session_id), str(daily.session_id)}
    assert len(planned[str(alpha.session_id)].group.turns) == 3
    assert planned[str(alpha.session_id)].digest_folder == (
        "projects", "demo-alpha", "sessions", "harness")
    assert planned[str(daily.session_id)].digest_folder == ("daily", "harness")
    assert all(item.digest_bytes and item.bullet_bytes for item in made.sessions)
    assert [(w.session_id, w.captures) for w in made.waiting] == [(str(live.session_id), 1)]
    assert "60 min" in made.waiting[0].why
    assert made.context_folder and made.scanned == 5 and made.missing == 0


def test_the_session_open_in_this_process_waits(conn, data_dir, vault):
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held)
    age(conn, held)
    made = plan(conn, data_dir, vault, open_session=str(held.session_id))
    assert made.sessions == () and made.waiting[0].why == "open in this process"


def test_a_pending_row_keeps_its_session_waiting(conn, data_dir, vault):
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held)
    with transaction(conn):  # a capture of the same session died while it was written
        conn.execute("INSERT INTO memory_captures (capture_id, session_id, turn, day, state, "
                     "code, created_at) VALUES ('cap-00000000000000ee', ?, 2, '2026-12-01', "
                     "'pending', 'pending', ?)", (str(held.session_id), utc_now()))
    age(conn, held)
    made = plan(conn, data_dir, vault)
    assert made.sessions == () and made.waiting[0].why == "a capture is still being written"


def test_captures_already_digested_or_archived_are_not_planned_again(conn, data_dir, vault):
    """Una sesión retomada (D4): only the captures no digest comes from make a second one."""
    held = new_session(conn)
    for _ in range(3):
        make_capture(conn, data_dir, vault, held)
    ids = [r[0] for r in conn.execute("SELECT capture_id FROM memory_captures ORDER BY turn")]
    with transaction(conn):
        conn.execute("INSERT INTO memory_curations (curation_id, kind, session_id, state, code, "
                     "day, created_at, updated_at) VALUES ('cur-0123456789abcdef', 'digest', ?, "
                     "'applied', 'ok', '2026-12-01', ?, ?)",
                     (str(held.session_id), utc_now(), utc_now()))
        conn.executemany("INSERT INTO memory_curation_sources VALUES "
                         "('cur-0123456789abcdef', ?)", [(i,) for i in ids[:2]])
    age(conn, held)
    (item,) = plan(conn, data_dir, vault).sessions
    assert [t.capture_id for t in item.group.turns] == ids[2:]
    with transaction(conn):
        conn.execute("UPDATE memory_captures SET archived = 'yes' WHERE capture_id = ?",
                     (ids[2],))
    assert plan(conn, data_dir, vault).sessions == ()


def test_a_digest_that_failed_does_not_count_as_done(conn, data_dir, vault):
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held)
    (ident,) = [r[0] for r in conn.execute("SELECT capture_id FROM memory_captures")]
    with transaction(conn):
        conn.execute("INSERT INTO memory_curations (curation_id, kind, session_id, state, code, "
                     "day, created_at, updated_at) VALUES ('cur-0123456789abcdef', 'digest', ?, "
                     "'refused', 'write_failed', '2026-12-01', ?, ?)",
                     (str(held.session_id), utc_now(), utc_now()))
        conn.execute("INSERT INTO memory_curation_sources VALUES ('cur-0123456789abcdef', ?)",
                     (ident,))
    age(conn, held)
    assert len(plan(conn, data_dir, vault).sessions) == 1


def test_a_capture_that_disappeared_is_counted_missing(conn, data_dir, vault):
    held = new_session(conn)
    relative = make_capture(conn, data_dir, vault, held)
    (vault / relative).unlink()
    assert plan(conn, data_dir, vault).missing == 1


def test_without_a_machine_nothing_would_be_written(conn, data_dir, vault):
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held)
    age(conn, held)
    made = plan(conn, data_dir, vault, machine=None)
    assert [item.digest_bytes for item in made.sessions] == [None]
    lines = curation_plan.dry_run_lines(made)
    assert "write 0 digest(s)" in lines[-1] and "archive 0 capture(s)" in lines[-1]


def test_without_memoria_there_is_no_line_of_context(conn, data_dir, vault):
    import shutil

    shutil.rmtree(vault / "Memoria")
    held = new_session(conn)
    make_capture(conn, data_dir, vault, held, message="una pregunta bastante larga")
    age(conn, held)
    made = plan(conn, data_dir, vault)
    assert not made.context_folder
    assert any("no Memoria/ folder" in line for line in curation_plan.dry_run_lines(made))


def test_an_old_capture_with_a_credential_line_is_withheld_in_what_would_be_written(
        conn, data_dir, vault):
    """Una credencial en un mensaje antiguo: a capture written before the detector knew the
    rule holds the line in clear; its row vouches for it; the digest and the line of context
    a pass would write do not hold it."""
    held = new_session(conn)
    note = rendered(held, message="la nota de hoy")
    data = note.data.replace(b"la nota de hoy", "contraseña: Hunter2024!".encode())
    plant(conn, data_dir, vault, held, note.relative, data, ident="cap-0000000000000abc")
    age(conn, held)
    (item,) = plan(conn, data_dir, vault).sessions
    from harness.memory import curator

    digest = curator.render_digest(item.group, machine="equipo-demo",
                                   curation_id="cur-0123456789abcdef")
    bullet = curator.render_bullet(item.group, digest_relative=digest.relative,
                                   curation_id="cur-0123456789abcdef", today=TODAY)
    assert "Hunter2024" not in digest.text and "Hunter2024" not in bullet


def test_the_dry_run_lines_hold_no_text_of_a_note(conn, data_dir, vault):
    three_sessions(conn, data_dir, vault)
    lines = curation_plan.dry_run_lines(plan(conn, data_dir, vault))
    text = "\n".join(lines)
    assert CANARY not in text and "pregunta" not in text and "todavía" not in text
    assert "-harness-resumen-<id8>.md" in text
    assert "archive: 3 capture(s) -> projects/demo-alpha/sessions/harness/archivo/" in text
    assert lines[-1].startswith("curate: would write 2 digest(s) and 2 context line(s), and "
                                "archive 4 capture(s); 1 session(s) waiting")


def test_planning_twice_writes_nothing_and_says_the_same(conn, data_dir, vault):
    three_sessions(conn, data_dir, vault)
    before, record = fingerprint(vault), list(conn.iterdump())
    first = curation_plan.dry_run_lines(plan(conn, data_dir, vault))
    second = curation_plan.dry_run_lines(plan(conn, data_dir, vault))
    assert first == second
    assert fingerprint(vault) == before and list(conn.iterdump()) == record


def test_a_pass_that_dies_half_way_leaves_everything_as_it_was(conn, data_dir, vault,
                                                               monkeypatch):
    three_sessions(conn, data_dir, vault)
    before, record = fingerprint(vault), list(conn.iterdump())
    from harness.memory import curator

    real, calls = curator.parse_capture, []

    def dies(relative, text):
        calls.append(relative)
        if len(calls) == 3:
            raise KeyboardInterrupt
        return real(relative, text)

    monkeypatch.setattr(curator, "parse_capture", dies)
    with pytest.raises(KeyboardInterrupt):
        plan(conn, data_dir, vault)
    assert fingerprint(vault) == before and list(conn.iterdump()) == record
    monkeypatch.setattr(curator, "parse_capture", real)
    assert len(plan(conn, data_dir, vault).sessions) == 2


# -- review of #79, item 6: a row's time never makes the plan raise or lie ---------------------


def _set_time(conn, held, value: str) -> None:
    with transaction(conn):
        conn.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                     (value, str(held.session_id)))


@pytest.mark.parametrize("value", ["2026-11-01T09:00:00", "ayer por la tarde", "",
                                   "2026-13-45T99:00:00+00:00"])
def test_a_time_without_a_zone_or_not_a_time_is_not_verifiable(conn, data_dir, vault, value):
    alpha, daily, _ = three_sessions(conn, data_dir, vault)
    _set_time(conn, alpha, value)
    made = plan(conn, data_dir, vault)  # never raises
    assert made.counts.get("bad_time") == 3
    assert [item.group.session_id for item in made.sessions] == [str(daily.session_id)]
    assert "bad_time: 3" in "\n".join(curation_plan.dry_run_lines(made))


def test_one_unreadable_time_keeps_its_whole_session_waiting(conn, data_dir, vault):
    alpha, _, _ = three_sessions(conn, data_dir, vault)
    with transaction(conn):
        conn.execute("UPDATE memory_captures SET created_at = '2026-11-01T09:00:00' WHERE "
                     "capture_id = (SELECT max(capture_id) FROM memory_captures WHERE "
                     "session_id = ?)", (str(alpha.session_id),))
    made = plan(conn, data_dir, vault)
    assert str(alpha.session_id) not in {item.group.session_id for item in made.sessions}
    (waits,) = [w for w in made.waiting if w.session_id == str(alpha.session_id)]
    assert waits.captures == 2 and waits.why == "the time of one of its captures cannot be read"


def test_a_capture_dated_in_the_future_says_so(conn, data_dir, vault):
    alpha, _, _ = three_sessions(conn, data_dir, vault)
    _set_time(conn, alpha, (datetime.now(UTC) + timedelta(days=365)).isoformat())
    made = plan(conn, data_dir, vault)
    (waits,) = [w for w in made.waiting if w.session_id == str(alpha.session_id)]
    assert waits.why == "its last capture is dated in the future"
