"""One `/remember` attempt (memory-remember D1-D8), on a copy of the synthetic vault: the box is
required, nothing is ever replaced, a credential refuses the note, the write stays inside
`Memoria-CC/`, and every attempt leaves one row with keyed hashes only."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from harness.core.errors import DataDirInsideVault, MemoryNotConfigured
from harness.memory import decisions
from harness.memory.remember import MEMORY_DIR
from harness.remember_flow import (
    CODES,
    RememberRequest,
    outcome_line,
    recover_notes,
    run_remember,
)
from harness.mcp.audit import call_lock
from harness.workspace.write_flow import Asker
from tests.conftest import SECRET_SAMPLES, fingerprint, make_symlink
from tests.skill_support import ApprovingTerminal, FakeTerminal

KEY = b"k" * 32
ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo"}
TEXT = "Responder siempre con un diagrama de contexto"
DAY = date(2026, 11, 29)


def asker(terminal, *, ttl_s: int = 900, clock=None, interrupted=lambda: False) -> Asker:
    return Asker(terminal=terminal, show=lambda header, rows, details: "\n".join(
                     [*header, *rows, *details]),
                 say=lambda line: None, ttl_s=ttl_s, interrupted=interrupted,
                 **({"clock": clock} if clock is not None else {}))


def remember(conn, data_dir, vault, text=TEXT, *, terminal=None, env=ENV, kind="feedback",
             project=None, vault_fn=None, **options):
    request = RememberRequest(text=text, kind=kind, project=project, session="s-1",
                              surface="cli")
    return run_remember(conn, key=KEY, data_dir=data_dir,
                        vault=vault_fn or (lambda: vault.resolve(strict=True)), environ=env,
                        request=request, asker=asker(terminal or ApprovingTerminal(), **options),
                        today=lambda: DAY)


def rows(conn) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM memory_notes ORDER BY rowid").fetchall()


def notes_in(vault: Path) -> set[str]:
    return {p.name for p in (vault / MEMORY_DIR).iterdir()} if (vault / MEMORY_DIR).exists() \
        else set()


# -- the box is required ---------------------------------------------------------------------------


def test_an_approved_note_is_one_new_file_and_nothing_else(conn, data_dir, vault):
    before = fingerprint(vault)
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, terminal=terminal)
    assert outcome.status == "applied", outcome
    after = fingerprint(vault)
    assert set(after) - set(before) == {outcome.relative}
    assert outcome.relative.startswith(f"{MEMORY_DIR}/feedback_") and \
        outcome.relative.count("/") == 1
    for key, value in before.items():  # nothing else changed; a folder may get a new entry
        assert after[key][0] == value[0], key
        if value[0] != "dir":
            assert after[key] == value, key
    written = (vault / outcome.relative).read_text(encoding="utf-8")
    shown = terminal.shown[-1]
    # The box showed every line of the note, as a new file's diff, before it was written.
    assert all(f"+{line}" in shown for line in written.splitlines())
    assert "Memory note approval requested" in shown
    assert os.lstat(vault / outcome.relative).st_nlink == 1
    assert outcome_line(outcome).startswith(f"remembered: {outcome.relative}, sha256 ")


@pytest.mark.parametrize(("answers", "decision"), [
    (["n"], "rejected"),  # the CLI's box rejects on n
    ([None], "undecided"),  # end of input at the prompt
    (["otra-cosa", "x", "y"], "undecided"),  # three wrong codes
])
def test_a_box_not_granted_writes_nothing(conn, data_dir, vault, answers, decision):
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, terminal=FakeTerminal(answers))
    assert (outcome.status, outcome.code) == ("not_approved", decision)
    assert fingerprint(vault) == before
    (row,) = rows(conn)
    assert (row["state"], row["approval"], row["code"]) == ("not_approved", decision, "ok")
    assert row["content_hmac"] is None


def test_without_an_interactive_terminal_nothing_is_written(conn, data_dir, vault):
    before = fingerprint(vault)
    terminal = ApprovingTerminal(interactive=False)
    outcome = remember(conn, data_dir, vault, terminal=terminal)
    assert (outcome.status, outcome.code) == ("not_approved", "undecided")
    assert terminal.questions == 0 and "Memory note approval requested" in terminal.shown[-1]
    assert fingerprint(vault) == before


def test_a_box_answered_after_it_expired_writes_nothing(conn, data_dir, vault):
    start = datetime(2026, 11, 29, 12, tzinfo=UTC)
    times = iter([start, start + timedelta(seconds=901)])
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, clock=lambda: next(times))
    assert (outcome.status, outcome.code) == ("not_approved", "expired")
    assert fingerprint(vault) == before


def test_ctrl_c_while_the_box_was_open_writes_nothing(conn, data_dir, vault):
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, interrupted=lambda: True)
    assert (outcome.status, outcome.code) == ("not_approved", "undecided")
    assert fingerprint(vault) == before


def test_a_missing_folder_is_created_only_after_the_approval(conn, data_dir, vault):
    import shutil

    shutil.rmtree(vault / MEMORY_DIR)
    remember(conn, data_dir, vault, terminal=FakeTerminal(["n"]))
    assert not (vault / MEMORY_DIR).exists()
    outcome = remember(conn, data_dir, vault)
    assert outcome.status == "applied" and (vault / outcome.relative).is_file()


# -- a credential refuses the note -------------------------------------------------------------------


@pytest.mark.parametrize("kind", sorted(SECRET_SAMPLES))
def test_a_note_with_a_credential_is_refused_before_any_box(conn, data_dir, vault, kind):
    before = fingerprint(vault)
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, f"La clave del entorno es {SECRET_SAMPLES[kind]}",
                       terminal=terminal)
    assert (outcome.status, outcome.code) == ("refused", "credential_in_note")
    assert terminal.shown == [] and fingerprint(vault) == before
    assert "never keeps one, masked or not" in outcome.detail


def test_a_credential_split_by_an_invisible_character_is_still_refused(conn, data_dir, vault):
    sample = next(iter(SECRET_SAMPLES.values()))
    hidden = sample[:6] + "​" + sample[6:]
    outcome = remember(conn, data_dir, vault, f"clave {hidden}")
    assert outcome.code == "credential_in_note"


@pytest.mark.parametrize(("text", "code"), [
    ("", "empty_text"), ("   \n  ", "empty_text"),
    ("x" * 1501, "text_too_long"),
    ("con\ttabulador", "invisible_in_note"), ("con ‮ marca", "invisible_in_note"),
    ("separador de línea", "invisible_in_note"), ("cero​ancho", "invisible_in_note"),
])
def test_a_text_that_cannot_be_written_as_shown_is_refused(conn, data_dir, vault, text, code):
    before = fingerprint(vault)
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, text, terminal=terminal)
    assert (outcome.status, outcome.code) == ("refused", code)
    assert terminal.shown == [] and fingerprint(vault) == before


def test_exactly_the_limit_is_accepted(conn, data_dir, vault):
    assert remember(conn, data_dir, vault, "x" * 1500).status == "applied"


# -- the configuration ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("env", "code"), [
    ({}, "machine_not_set"), ({"HARNESS_MEMORY_MACHINE": " "}, "machine_not_set"),
    ({"HARNESS_MEMORY_MACHINE": "con espacio"}, "machine_invalid"),
])
def test_without_a_machine_name_nothing_is_shown_or_written(conn, data_dir, vault, env, code):
    terminal = ApprovingTerminal()
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, env=env, terminal=terminal)
    assert outcome.code == code and terminal.shown == [] and fingerprint(vault) == before
    assert "HARNESS_MEMORY_MACHINE" in outcome.detail


def test_the_note_says_the_configured_machine_never_the_host(conn, data_dir, vault):
    import socket

    outcome = remember(conn, data_dir, vault)
    text = (vault / outcome.relative).read_text(encoding="utf-8")
    assert "machine: equipo-demo\n" in text
    assert socket.gethostname() not in text.replace("equipo-demo", "")


@pytest.mark.parametrize(("error", "code"), [
    (MemoryNotConfigured("HARNESS_VAULT_ROOT is not set"), "no_vault"),
    (DataDirInsideVault("HARNESS_DATA_DIR is inside HARNESS_VAULT_ROOT"), "data_dir_in_vault"),
])
def test_a_vault_that_cannot_be_used_is_a_closed_refusal(conn, data_dir, vault, error, code):
    def broken():
        raise error

    outcome = remember(conn, data_dir, vault, vault_fn=broken)
    assert (outcome.status, outcome.code) == ("refused", code)
    assert rows(conn)[0]["code"] == code


@pytest.mark.parametrize(("kind", "project", "code"), [
    ("lesson", None, "bad_type"), ("persona", None, "bad_type"),
    ("feedback", "../demo-alpha", "bad_project"), ("feedback", "no-existe", "project_not_found"),
])
def test_bad_arguments_are_closed_refusals(conn, data_dir, vault, kind, project, code):
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, kind=kind, project=project)
    assert outcome.code == code and fingerprint(vault) == before


def test_a_project_note_is_tagged_and_a_global_one_is_not(conn, data_dir, vault):
    tagged = remember(conn, data_dir, vault, project="demo-alpha")
    loose = remember(conn, data_dir, vault, "Otra preferencia global")
    assert "tags: [demo-alpha]\n" in (vault / tagged.relative).read_text(encoding="utf-8")
    assert "tags: []\n" in (vault / loose.relative).read_text(encoding="utf-8")


# -- never replaces ------------------------------------------------------------------------------------


def test_the_same_note_twice_is_a_duplicate_and_the_first_is_untouched(conn, data_dir, vault):
    first = remember(conn, data_dir, vault)
    kept = (vault / first.relative).read_bytes()
    terminal = ApprovingTerminal()
    again = remember(conn, data_dir, vault, "  responder SIEMPRE con un diagrama de contexto ",
                     terminal=terminal)
    assert (again.status, again.code) == ("refused", "duplicate_memory")
    assert terminal.shown == [] and (vault / first.relative).read_bytes() == kept


def test_a_hand_note_with_the_same_identifier_is_a_duplicate(conn, data_dir, vault):
    first = remember(conn, data_dir, vault)
    (vault / first.relative).rename(vault / MEMORY_DIR / "a-mano.md")
    assert remember(conn, data_dir, vault).code == "duplicate_memory"


def test_a_name_that_exists_is_never_replaced(conn, data_dir, vault):
    first = remember(conn, data_dir, vault, terminal=FakeTerminal(["n"]))
    (vault / first.relative).write_bytes(b"nota de la persona\n")
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, terminal=terminal)
    assert (outcome.status, outcome.code) == ("refused", "conflict")
    assert terminal.shown == []  # refused before the box: nothing to approve
    assert (vault / first.relative).read_bytes() == b"nota de la persona\n"


def test_a_name_taken_while_the_box_was_open_is_never_replaced(conn, data_dir, vault):
    target: list[Path] = []

    class Racing(ApprovingTerminal):
        def ask(self, question):
            name = next(li for li in self.shown[-1].splitlines() if "file:" in li).split()[1]
            path = vault / name.rstrip(":")
            path.write_bytes(b"llego antes\n")
            target.append(path)
            return super().ask(question)

    outcome = remember(conn, data_dir, vault, terminal=Racing())
    assert (outcome.status, outcome.code) == ("refused", "conflict")
    assert target[0].read_bytes() == b"llego antes\n"
    assert not any(p.name.startswith(".harness-") for p in (vault / MEMORY_DIR).iterdir())
    (row,) = rows(conn)
    assert (row["state"], row["approval"], row["code"]) == ("refused", "granted", "conflict")


# -- confinement ---------------------------------------------------------------------------------------


def test_a_linked_notes_folder_is_refused_and_nothing_is_written_through_it(
        conn, data_dir, vault, tmp_path):
    outside = tmp_path / "fuera"
    outside.mkdir()
    import shutil

    shutil.rmtree(vault / MEMORY_DIR)
    make_symlink(vault / MEMORY_DIR, outside)
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, terminal=terminal)
    assert (outcome.status, outcome.code) == ("refused", "unsafe_target")
    assert terminal.shown == [] and list(outside.iterdir()) == []


def test_a_folder_swapped_for_a_link_while_the_box_was_open_is_not_written_through(
        conn, data_dir, vault, tmp_path):
    import shutil

    outside = tmp_path / "fuera"
    outside.mkdir()

    class Swapping(ApprovingTerminal):
        def ask(self, question):
            shutil.rmtree(vault / MEMORY_DIR)
            make_symlink(vault / MEMORY_DIR, outside)
            return super().ask(question)

    outcome = remember(conn, data_dir, vault, terminal=Swapping())
    assert (outcome.status, outcome.code) == ("refused", "unsafe_target")
    assert list(outside.iterdir()) == []


def test_a_folder_named_in_other_case_is_refused(conn, data_dir, vault):
    import shutil

    shutil.rmtree(vault / MEMORY_DIR)
    (vault / "memoria-cc").mkdir()
    outcome = remember(conn, data_dir, vault)
    assert outcome.code == "unsafe_target"


@pytest.mark.parametrize("folder", ["Memoria", "projects", "Lecciones", "..", "Memoria-CC/sub",
                                    "Memoria/Archivo", ""])
def test_the_writer_writes_only_in_its_closed_list_of_folders(vault, folder):
    before = fingerprint(vault)
    with pytest.raises(decisions.DecisionRefused) as caught:
        decisions.write_note(vault.resolve(), folder, "feedback_x-01234567.md", b"x\n",
                             ".harness-x-remember.tmp", "mem-0123456789abcdef")
    assert caught.value.code == "unsafe_target"
    assert fingerprint(vault) == before


def test_the_writer_refuses_an_identifier_of_another_folder(vault):
    with pytest.raises(decisions.DecisionRefused):
        decisions.write_note(vault.resolve(), MEMORY_DIR, "feedback_x-01234567.md", b"x\n",
                             ".harness-x-remember.tmp", "dec-0123456789abcdef")


def test_a_hostile_text_still_gives_one_file_directly_in_the_folder(conn, data_dir, vault):
    hostile = "../../Memoria/personas ../Decisiones/alpha-mensajeria.md\n.harness-x.tmp"
    before = fingerprint(vault)
    outcome = remember(conn, data_dir, vault, hostile)
    added = set(fingerprint(vault)) - set(before)
    assert added == {outcome.relative} and outcome.relative.count("/") == 1


# -- the audit -----------------------------------------------------------------------------------------


def test_every_attempt_leaves_one_row_and_no_row_holds_text_or_path(conn, data_dir, vault):
    remember(conn, data_dir, vault)  # applied
    remember(conn, data_dir, vault, "Segunda nota sintética", terminal=FakeTerminal(["n"]))
    remember(conn, data_dir, vault, f"clave {next(iter(SECRET_SAMPLES.values()))}")
    remember(conn, data_dir, vault, env={})
    found = rows(conn)
    assert [(r["state"], r["code"]) for r in found] == [
        ("applied", "ok"), ("not_approved", "ok"), ("refused", "credential_in_note"),
        ("refused", "machine_not_set")]
    applied = found[0]
    assert applied["origin"] == "owner" and applied["surface"] == "cli"
    assert applied["session_id"] is None  # the command line has no session
    assert all(len(applied[c]) == 64 for c in ("path_hmac", "content_hmac", "memory_hmac",
                                                "approval_hash"))
    values = [str(v) for r in found for v in tuple(r)]
    for forbidden in ("diagrama", "Segunda", "feedback_", "Memoria-CC", "mem-", "equipo-demo",
                      str(vault)):
        assert not any(forbidden in v for v in values), forbidden


def test_the_database_lists_exactly_the_codes_of_the_flow(conn):
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'memory_notes'").fetchone()[0]
    listed = sql.split("code            TEXT NOT NULL CHECK (code IN", 1)[1].split(")", 1)[0]
    assert {c.strip(" ('") for c in listed.replace("\n", " ").split(",")} == set(CODES)


def test_a_note_left_applying_by_a_dead_process_becomes_uncertain(conn, data_dir):
    now = "2026-11-29T12:00:00+00:00"
    conn.execute("INSERT INTO memory_notes (call_id, surface, origin, code, approval, state, "
                 "created_at) VALUES ('c-1', 'cli', 'owner', 'uncertain', 'granted', "
                 "'applying', ?)", (now,))
    conn.commit()
    lock = call_lock(data_dir, "c-2")
    conn.execute("INSERT INTO memory_notes (call_id, surface, origin, code, approval, state, "
                 "created_at) VALUES ('c-2', 'cli', 'owner', 'uncertain', 'granted', "
                 "'applying', ?)", (now,))
    conn.commit()
    assert lock.acquire()
    try:
        assert recover_notes(conn, data_dir) == 1  # c-2 is held by a live writer
    finally:
        lock.release()
    states = dict(conn.execute("SELECT call_id, state FROM memory_notes").fetchall())
    assert states == {"c-1": "uncertain", "c-2": "applying"}


def test_an_error_after_the_publication_began_is_uncertain_never_retried(
        conn, data_dir, vault, monkeypatch):
    original = decisions._publish

    def publish_then_fail(*args, **kwargs):
        original(*args, **kwargs)
        raise decisions.DecisionUncertain("the published note cannot be checked")

    monkeypatch.setattr(decisions, "_publish", publish_then_fail)
    outcome = remember(conn, data_dir, vault)
    assert (outcome.status, outcome.code) == ("uncertain", "uncertain")
    assert "never written again on its own" in outcome_line(outcome)
    (row,) = rows(conn)
    assert row["state"] == "uncertain" and row["content_hmac"] is not None


# -- what recall will send (independent review of fdca5f3, BAJA-1 and BAJA-3) ---------------------


def _recalled(vault: Path, relative: str, project: str) -> tuple[int, bool]:
    """Bytes the note takes in a project's context, and whether recall cuts it: recall's own
    rendering, with all the room in the world."""
    import hashlib

    from harness.memory.context import _render
    from harness.memory.notes import Note, parse_frontmatter

    raw = (vault / relative).read_bytes()
    text = raw.decode("utf-8")
    frontmatter, body = parse_frontmatter(text)
    note = Note(relative=relative, text=text, body=body, frontmatter=frontmatter,
                sha256=hashlib.sha256(raw).hexdigest(), size=len(raw))
    rendered, truncated, _, _ = _render(note, 10**6, first=True, slug=project)
    return len(rendered.encode("utf-8")), truncated


def _body(vault: Path, relative: str) -> bytes:
    from harness.memory.notes import parse_frontmatter

    _, body = parse_frontmatter((vault / relative).read_text(encoding="utf-8"))
    return body.strip("\n").encode("utf-8")


def test_a_note_that_recall_would_cut_is_refused_before_the_box(conn, data_dir, vault):
    from harness.memory.context import NOTE_MAX_BYTES

    terminal = ApprovingTerminal()
    before = fingerprint(vault)
    text = "&" * 1400  # 1400 characters, 7000 bytes once inert (`&amp;`)
    outcome = remember(conn, data_dir, vault, text, terminal=terminal, project="demo-alpha")
    assert (outcome.status, outcome.code) == ("refused", "too_large_for_recall")
    assert f"at most {NOTE_MAX_BYTES} bytes" in outcome.detail and terminal.shown == []
    assert fingerprint(vault) == before
    assert rows(conn)[0]["code"] == "too_large_for_recall"


def test_the_largest_note_allowed_is_recalled_whole(conn, data_dir, vault):
    from harness.memory.context import NOTE_MAX_BYTES

    def text_of(n: int) -> str:
        return "a" * 80 + "\n" + "&" * n  # `&` is 5 bytes once inert (`&amp;`)

    fits = [n for n in range(500, 700) if remember(
        conn, data_dir, vault, text_of(n), terminal=FakeTerminal(["n", "reject"]),
        project="demo-alpha").code != "too_large_for_recall"]
    assert fits and fits[-1] < 699  # the cap is inside the range probed
    outcome = remember(conn, data_dir, vault, text_of(fits[-1]), project="demo-alpha")
    assert outcome.status == "applied", outcome
    _, truncated = _recalled(vault, outcome.relative, "demo-alpha")
    assert not truncated
    assert NOTE_MAX_BYTES - 5 < len(_body(vault, outcome.relative)) <= NOTE_MAX_BYTES


def test_the_box_says_how_much_of_the_context_a_project_note_takes(conn, data_dir, vault):
    # memory-recall D1: a feedback or user note is a preference now; a reference note is
    # still data of the project block, and the box counts its bytes there.
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, terminal=terminal, project="demo-alpha",
                       kind="reference")
    size, truncated = _recalled(vault, outcome.relative, "demo-alpha")
    assert not truncated
    assert f"enters the context of demo-alpha ({size} of 8192 bytes)" in terminal.shown[-1]


def test_the_box_uses_the_configured_context_size(conn, data_dir, vault):
    terminal = ApprovingTerminal()
    remember(conn, data_dir, vault, terminal=terminal, project="demo-alpha", kind="reference",
             env={**ENV, "HARNESS_VAULT_ROOT": str(vault),
                  "HARNESS_MEMORY_CONTEXT_MAX_BYTES": "4096"})
    assert " of 4096 bytes)" in terminal.shown[-1]


def test_a_global_note_enters_no_context(conn, data_dir, vault):
    terminal = ApprovingTerminal()
    remember(conn, data_dir, vault, terminal=terminal, kind="reference")
    assert "enters the context" not in terminal.shown[-1]
    assert "a global note (no project) of this type: no question sends it" in terminal.shown[-1]


def test_a_feedback_note_says_it_goes_as_a_preference(conn, data_dir, vault):
    """memory-recall D1: the box says where the note goes now, by its type and scope."""
    for project, said in ((None, "a global note: it enters every question as a preference"),
                          ("demo-alpha", "tagged demo-alpha: it enters the questions of a "
                                         "session of project demo-alpha as a preference")):
        terminal = ApprovingTerminal()
        remember(conn, data_dir, vault, f"{TEXT} {project}", terminal=terminal,
                 project=project)
        assert said in terminal.shown[-1]
        assert "enters the context of" not in terminal.shown[-1]


def test_the_box_shows_the_inert_text_exactly_as_written(conn, data_dir, vault):
    terminal = ApprovingTerminal()
    text = "usa #proyecto-b y [x](obsidian://open?vault=v) o https://example.com & <b>"
    outcome = remember(conn, data_dir, vault, text, terminal=terminal)
    written = (vault / outcome.relative).read_text(encoding="utf-8")
    assert "&#35;proyecto-b" in written and "]&#40;obsidian&#58;//" in written
    assert "https://example.com" in written
    shown_rows = [line for line in terminal.shown[-1].splitlines() if line.startswith("+")
                  and not line.startswith("+++")]
    assert shown_rows == [f"+{line}" for line in written.splitlines()]


@pytest.mark.parametrize("line", ["DB_PASSWORD=Tr0ub4dor3xQ9", "export API_KEY=abcd1234efgh5678",
                                  "PASSWORD=correcthorse9"])
def test_a_line_that_looks_like_a_credential_is_refused(conn, data_dir, vault, line):
    """Review of #68, MEDIA-2: what `/run` withholds from an output, `/remember` refuses."""
    terminal = ApprovingTerminal()
    outcome = remember(conn, data_dir, vault, f"Usa la base local\n{line}", terminal=terminal)
    assert outcome.code == "credential_in_note" and not terminal.shown
