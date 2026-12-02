"""memory-capture D4, D5, D10-D12: one attempt to capture a turn (`harness/capture_flow.py`):
its switches (no vault, environment, session, machine), its bounds per session and per day, its
row without text, and that it never raises. A copy of the synthetic vault; no provider."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from harness import capture_flow
from harness.core.contracts import Session, SessionStatus
from harness.core.errors import DataDirInsideVault, MemoryNotConfigured
from harness.memory import capture
from harness.memory.notes import parse_frontmatter
from harness.storage import repositories as repo
from harness.storage.database import transaction
from tests.conftest import fingerprint

ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo"}
NOW = datetime(2026, 12, 1, 17, 5, 12, tzinfo=UTC)
CANARY = "CANARIO-CAPTURA-7731"


def session(conn, project="demo-alpha", **fields) -> Session:
    made = Session(session_id=uuid4(), name="Prueba", project_id=project, provider="mock",
                   status=SessionStatus.ACTIVE, created_at=NOW, updated_at=NOW, **fields)
    with transaction(conn):
        repo.insert_session(conn, made)
    return made


def attempt(conn, data_dir, vault, held, *, environ=ENV, message="hola", answer="ok",
            now=NOW):
    def root():
        if vault is None:
            raise MemoryNotConfigured("no vault")
        return vault.resolve()

    return capture_flow.capture_turn(
        conn, data_dir=data_dir, session=held, environ=environ, vault=root,
        turn=capture.Turn(message=message, answer=answer), now=lambda: now)


def rows(conn):
    return conn.execute("SELECT * FROM memory_captures ORDER BY created_at, turn").fetchall()


def test_a_turn_is_written_and_its_row_holds_no_text(conn, data_dir, vault):
    held = session(conn)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held, message=f"pregunta {CANARY}")
    assert (outcome.state, outcome.code) == ("applied", "ok")
    assert outcome.relative.startswith("projects/demo-alpha/sessions/harness/")
    assert set(fingerprint(vault)) - set(before) == {"projects/demo-alpha/sessions/harness",
                                                     outcome.relative}
    text = (vault / outcome.relative).read_text(encoding="utf-8")
    fields = parse_frontmatter(text)[0].fields
    assert fields["session_id"] == str(held.session_id) and fields["turn"] == "1"
    (row,) = rows(conn)
    assert row["state"] == "applied" and row["code"] == "ok" and row["turn"] == 1
    assert len(row["path_hmac"]) == 64 and len(row["content_hmac"]) == 64
    dump = "\n".join(conn.iterdump())
    assert CANARY not in dump and outcome.relative not in dump and "hola" not in dump


def test_the_turn_number_follows_the_session(conn, data_dir, vault):
    held = session(conn)
    numbers = []
    for _ in range(3):
        relative = attempt(conn, data_dir, vault, held).relative
        text = (vault / relative).read_text(encoding="utf-8")
        numbers.append(parse_frontmatter(text)[0].fields["turn"])
    assert numbers == ["1", "2", "3"]


def test_no_vault_writes_nothing_and_leaves_no_row(conn, data_dir, vault):
    held = session(conn)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, None, held)
    assert (outcome.state, outcome.code) == ("skipped", "no_vault")
    assert fingerprint(vault) == before and rows(conn) == []


def test_a_data_folder_inside_the_vault_writes_nothing(conn, data_dir, vault):
    held = session(conn)
    before = fingerprint(vault)

    def inside():
        raise DataDirInsideVault("the data folder is inside the vault")

    outcome = capture_flow.capture_turn(
        conn, data_dir=data_dir, session=held, environ=ENV, vault=inside,
        turn=capture.Turn(message="m", answer="a"), now=lambda: NOW)
    assert (outcome.state, outcome.code) == ("skipped", "data_dir_in_vault")
    assert fingerprint(vault) == before


@pytest.mark.parametrize(("environ", "code"), [
    ({**ENV, "HARNESS_MEMORY_CAPTURE": "off"}, "capture_off_env"),
    ({**ENV, "HARNESS_MEMORY_CAPTURE": "maybe"}, "capture_off_env"),
    ({}, "machine_not_set"),
    ({"HARNESS_MEMORY_MACHINE": "equipo demo"}, "machine_invalid"),
])
def test_the_environment_can_stop_it(conn, data_dir, vault, environ, code):
    held = session(conn)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held, environ=environ)
    assert (outcome.state, outcome.code) == ("skipped", code)
    assert fingerprint(vault) == before and rows(conn) == []


def test_the_session_switch_stops_it(conn, data_dir, vault):
    held = session(conn, capture="off")
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held)
    assert (outcome.state, outcome.code) == ("skipped", "capture_off_session")
    assert fingerprint(vault) == before


def test_the_state_says_why(conn, data_dir, vault):
    held = session(conn)
    assert capture_flow.capture_state(held, ENV) == (True, None)
    assert capture_flow.capture_state(held, {})[0] is False
    assert "HARNESS_MEMORY_MACHINE" in capture_flow.capture_state(held, {})[1]
    off = session(conn, capture="off")
    assert capture_flow.capture_state(off, ENV) == (False, "/capture off in this session")


def _fill(conn, held, count, day="2026-12-01"):
    with transaction(conn):
        for n in range(count):
            conn.execute(
                "INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
                "created_at) VALUES (?, ?, ?, ?, 'applied', 'ok', ?)",
                (capture.new_capture_id(), str(held.session_id), n + 1, day, NOW.isoformat()))


def test_the_bound_of_a_session(conn, data_dir, vault):
    held = session(conn)
    _fill(conn, held, capture.SESSION_MAX)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held)
    assert (outcome.state, outcome.code) == ("refused", "cap_session")
    assert fingerprint(vault) == before
    assert rows(conn)[-1]["code"] == "cap_session"


def test_the_bound_of_a_day_counts_every_session(conn, data_dir, vault):
    for _ in range(capture.DAY_MAX // 50):
        _fill(conn, session(conn), 50, day=NOW.astimezone().strftime("%Y-%m-%d"))
    other = session(conn)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, other)
    assert (outcome.state, outcome.code) == ("refused", "cap_day")
    assert fingerprint(vault) == before
    _fill(conn, session(conn), 1, day="2026-11-30")  # another day does not count


def test_a_refused_write_is_a_row_and_nothing_raises(conn, data_dir, vault):
    import shutil

    from tests.conftest import make_symlink

    shutil.rmtree(vault / "projects" / "demo-alpha" / "sessions")
    make_symlink(vault / "projects" / "demo-alpha" / "sessions", vault / "Memoria-CC")
    held = session(conn)
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held)
    assert (outcome.state, outcome.code) == ("refused", "unsafe_target")
    assert fingerprint(vault) == before
    assert rows(conn)[-1]["state"] == "refused"


def test_an_unforeseen_error_never_reaches_the_turn(conn, data_dir, vault, monkeypatch):
    held = session(conn)

    def boom(*_args, **_kwargs):
        raise RuntimeError("sorpresa")

    monkeypatch.setattr(capture_flow, "write_capture", boom)
    outcome = attempt(conn, data_dir, vault, held)
    assert outcome.state == "uncertain" and outcome.code == "uncertain"


def test_a_broken_database_never_reaches_the_turn(data_dir, vault):
    from harness.storage.database import open_database

    conn = open_database(data_dir)
    held = session(conn)
    conn.close()
    outcome = attempt(conn, data_dir, vault, held)  # a closed connection raises inside
    assert outcome.state in ("refused", "uncertain", "applied")
    assert isinstance(outcome.detail, str)


def test_the_loop_s_steps_become_a_trace_with_exit_codes():
    from harness.mcp.loop_flow import TracedStep

    steps = (
        TracedStep("workspace", "read", "completed"),
        TracedStep("workspace", "read", "completed"),
        TracedStep("workspace", "write", "completed", path="docs/todo.md"),
        TracedStep("workspace", "edit", "denied", path="docs/otro.md"),
        TracedStep("workspace", "run", "completed", argv=("pytest", "-q"), call_id="c1"),
        TracedStep("workspace", "run", "completed",
                   argv=("/usr/bin/docker", "login", "-p", "Hunter2024"), call_id="c2"),
        TracedStep("memory", "search", "completed"),
    )
    codes = {"c1": 3, "c2": 0}
    turn = capture_flow.turn_of_loop("pregunta", "respuesta", steps, "answer",
                                     exit_code=codes.get)
    assert turn.tools == ("workspace.read", "workspace.read", "workspace.write",
                          "workspace.edit", "workspace.run", "workspace.run", "memory.search")
    assert turn.files == ("docs/todo.md",)  # the denied edit wrote nothing
    # Review of #75, M1: the program only, never an argument (`-p Hunter2024`).
    assert turn.commands == (capture.Command("pytest", 3), capture.Command("docker", 0))
    assert "Hunter2024" not in repr(turn)
    assert turn.kind == "agent" and turn.outcome == "answer"


def test_a_never_sent_name_never_reaches_the_trace():
    from harness.mcp.loop_flow import TracedStep

    steps = (
        TracedStep("workspace", "write", "completed", path="config/.env"),
        TracedStep("workspace", "write", "completed", path="keys/server.pem"),
        TracedStep("workspace", "run", "completed", argv=("cat", ".env.local"), call_id="c1"),
        TracedStep("workspace", "write", "completed", path="docs/ok.md"),
    )
    turn = capture_flow.turn_of_loop("m", "a", steps, "answer", exit_code=lambda _c: 0)
    assert turn.files == ("docs/ok.md",) and turn.commands == ()


def test_a_project_without_a_folder_writes_nothing(conn, data_dir, vault):
    held = session(conn, project="demo-ausente")
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held)
    assert (outcome.state, outcome.code) == ("skipped", "project_not_found")
    assert fingerprint(vault) == before and rows(conn) == []


def test_without_a_project_it_goes_to_daily(conn, data_dir, vault):
    held = session(conn, project=None)
    outcome = attempt(conn, data_dir, vault, held)
    assert outcome.relative.startswith("daily/harness/") and outcome.written


# -- review of #75, B4: the bounds hold with processes at once ------------------------------------


def test_a_pending_capture_counts_against_the_bound(conn, data_dir, vault):
    """A row is `pending` from before the write until its outcome: it is counted, so a
    second process at the bound cannot also write; a process that died while writing leaves
    its row pending and counted (it may have published)."""
    held = session(conn)
    _fill(conn, held, capture.SESSION_MAX - 1)
    with transaction(conn):
        conn.execute(
            "INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
            "created_at) VALUES (?, ?, ?, ?, 'pending', 'pending', ?)",
            (capture.new_capture_id(), str(held.session_id), capture.SESSION_MAX,
             "2026-12-01", NOW.isoformat()))
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, held)
    assert (outcome.state, outcome.code) == ("refused", "cap_session")
    assert fingerprint(vault) == before


def test_the_row_is_pending_while_the_note_is_written(conn, data_dir, vault, monkeypatch):
    held = session(conn)
    seen = []
    original = capture_flow.write_capture

    def spy(*args, **kwargs):
        seen.extend(tuple(r) for r in conn.execute(
            "SELECT state, code FROM memory_captures WHERE session_id = ?",
            (str(held.session_id),)).fetchall())
        return original(*args, **kwargs)

    monkeypatch.setattr(capture_flow, "write_capture", spy)
    outcome = attempt(conn, data_dir, vault, held)
    assert outcome.written and seen == [("pending", "pending")]
    (only,) = rows(conn)
    assert (only["state"], only["code"]) == ("applied", "ok") and only["path_hmac"]


def test_a_second_process_at_the_bound_while_one_writes_is_refused(conn, data_dir, vault,
                                                                   monkeypatch):
    """Two processes, one capture of room: the one that counts second sees the first's
    pending row and is refused; never both written."""
    from harness.storage.database import open_database

    held = session(conn)
    _fill(conn, held, capture.SESSION_MAX - 1)
    other = open_database(data_dir)
    original = capture_flow.write_capture
    inner, started = [], []

    def racing(*args, **kwargs):
        if not started:
            started.append(True)  # the other process's own write goes straight through
            inner.append(attempt(other, data_dir, vault, held))  # the other process, now
        return original(*args, **kwargs)

    monkeypatch.setattr(capture_flow, "write_capture", racing)
    try:
        first = attempt(conn, data_dir, vault, held)
    finally:
        other.close()
    assert first.written
    assert (inner[0].state, inner[0].code) == ("refused", "cap_session")
    (applied,) = conn.execute(
        "SELECT COUNT(*) FROM memory_captures WHERE session_id = ? AND state = 'applied'",
        (str(held.session_id),)).fetchone()
    assert applied == capture.SESSION_MAX


def test_turn_numbers_are_never_given_twice(conn, data_dir, vault, monkeypatch):
    from harness.storage.database import open_database

    held = session(conn)
    other = open_database(data_dir)
    original = capture_flow.write_capture
    inner, started = [], []

    def racing(*args, **kwargs):
        if not started:
            started.append(True)  # the other process's own write goes straight through
            inner.append(attempt(other, data_dir, vault, held))
        return original(*args, **kwargs)

    monkeypatch.setattr(capture_flow, "write_capture", racing)
    try:
        attempt(conn, data_dir, vault, held)
    finally:
        other.close()
    turns = [r["turn"] for r in rows(conn)]
    assert sorted(turns) == [1, 2]


def test_a_pending_capture_counts_against_the_day_bound(conn, data_dir, vault):
    """Second review of #75: the day bound counts pending rows too, of any session."""
    day = NOW.astimezone().strftime("%Y-%m-%d")
    for _ in range(capture.DAY_MAX // 50 - 1):
        _fill(conn, session(conn), 50, day=day)
    _fill(conn, session(conn), 49, day=day)
    other = session(conn)
    with transaction(conn):
        conn.execute(
            "INSERT INTO memory_captures (capture_id, session_id, turn, day, state, code, "
            "created_at) VALUES (?, ?, 1, ?, 'pending', 'pending', ?)",
            (capture.new_capture_id(), str(other.session_id), day, NOW.isoformat()))
    before = fingerprint(vault)
    outcome = attempt(conn, data_dir, vault, session(conn))
    assert (outcome.state, outcome.code) == ("refused", "cap_day")
    assert fingerprint(vault) == before
