"""memory-curator in the conversation (slice D2, task 2.5): a pass at the opening (after the
`memory:` lines, before the first prompt) and after a session switch, `/curate` and `/curate
now`, the opening line and the line after a pass, `/status` and the panel. The scenarios of
the spec are named as there. Synthetic vault copy in `tmp_path`, scripted Mock; nothing leaves
the machine."""

from __future__ import annotations

import asyncio
import os
import stat

import pytest

from harness.mcp.config import LoadedConfig
from tests.conftest import fingerprint
from tests.curation_support import ENV, age, digests, make_capture, new_session
from tests.shell_support import Action, CountingProvider, ScriptedTerminal, make_conversation

NO_LIST = LoadedConfig(None)
OPENING_ON = ("memory: closed sessions are summarised into the vault without asking: one new "
              "digest note per session")


def converse(conn, data_dir, vault, lines, *, environ=ENV, provider=None):
    terminal = ScriptedTerminal(list(lines))
    provider = provider if provider is not None else CountingProvider()
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, vault=vault,
                                           environ=environ, mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    return "\n".join(terminal.shown), provider


def closed_session(conn, data_dir, vault, project="demo-alpha", turns=2):
    held = new_session(conn, project)
    for n in range(turns):
        make_capture(conn, data_dir, vault, held, message=f"pregunta {n} sobre la cola")
    age(conn, held)
    return held


def test_una_pasada_al_abrir_no_envia_nada(conn, data_dir, vault):
    """Una pasada al abrir no envía nada: the digest exists before the first prompt and the
    Mock received nothing."""
    closed_session(conn, data_dir, vault)
    seen: dict[str, list[str]] = {}
    text, provider = converse(conn, data_dir, vault, [
        Action(lambda terminal: seen.setdefault("at_first_prompt", digests(vault)))])
    assert len(seen["at_first_prompt"]) == 1
    assert provider.calls == 0
    assert OPENING_ON in text
    assert text.index("memory: closed sessions are summarised") < text.index(
        "memory: curated 1 session(s): projects/demo-alpha/sessions/harness/")


def test_la_linea_tras_una_pasada(conn, data_dir, vault):
    """La línea tras una pasada: `memory: curated 1 session(s)` with the digest's path and its
    identifier. (`/forget <id>` and `/curate list` come with slice D5: not promised before.)"""
    closed_session(conn, data_dir, vault)
    text, _ = converse(conn, data_dir, vault, [])
    (made,) = digests(vault)
    line = next(row for row in text.split("\n") if row.startswith("memory: curated"))
    assert line.startswith(f"memory: curated 1 session(s): {made} (cur-")
    assert "/forget" not in text and "/curate list" not in text


def test_apagado_por_entorno(conn, data_dir, vault):
    """Apagado por entorno: the vault stays identical; the opening line and `/curate` say so."""
    closed_session(conn, data_dir, vault)
    before = fingerprint(vault)
    text, _ = converse(conn, data_dir, vault, ["/curate now", "/curate"],
                       environ={**ENV, "HARNESS_MEMORY_CAPTURE": "off",
                                "HARNESS_MEMORY_CURATE": "off"})
    assert fingerprint(vault) == before
    assert ("memory: closed sessions are not summarised into the vault "
            "(HARNESS_MEMORY_CURATE=off)") in text
    assert "curate: off (HARNESS_MEMORY_CURATE=off); nothing was written" in text
    assert "curate: off (HARNESS_MEMORY_CURATE=off), no pass yet" in text


def test_un_valor_no_valido_apaga(conn, data_dir, vault):
    """Un valor no válido apaga: nothing written, and the opening line says the value is not
    valid."""
    closed_session(conn, data_dir, vault)
    before = fingerprint(vault)
    text, _ = converse(conn, data_dir, vault, ["/curate now"],
                       environ={**ENV, "HARNESS_MEMORY_CURATE": "quizas"})
    assert fingerprint(vault) == before
    assert ("memory: closed sessions are not summarised into the vault "
            "(HARNESS_MEMORY_CURATE is not valid (neither on nor off))") in text


def test_vault_de_solo_lectura(conn, data_dir, vault):
    """Vault de solo lectura: the conversation opens, `write_failed` is said once, and a
    question to the Mock is answered."""
    closed_session(conn, data_dir, vault)
    folder = vault / "projects" / "demo-alpha" / "sessions" / "harness"
    mode = folder.stat().st_mode
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("this user can write a read-only folder (root)")
        text, provider = converse(conn, data_dir, vault, ["/new", "una pregunta"],
                                  environ={**ENV, "HARNESS_MEMORY_CAPTURE": "off"})
    finally:
        folder.chmod(mode)
    assert text.count("warning: memory: curation stopped (write_failed)") == 1
    assert "nothing of the conversation changed (said once)" in text
    assert provider.calls == 1 and "respuesta sintética" in text
    assert digests(vault) == []


def test_curate_now_after_a_session_closes_and_status_tells_it(conn, data_dir, vault):
    """A session of this conversation is left with /new; once it is old enough a session
    switch summarises it, and `/curate` and `/status` count it."""
    text, _ = converse(conn, data_dir, vault, [
        "/new demo-alpha", "una pregunta sobre la cola", "/curate",
        Action(lambda terminal: age_all(conn)),
        "/new", "/curate", "/status"])
    (made,) = digests(vault)
    assert made.startswith("projects/demo-alpha/sessions/harness/")
    assert "curate: on, no pass yet" in text or "curate: on, last run" in text
    assert text.count("memory: curated 1 session(s)") == 1
    assert "1 digest(s))" in text
    status = text[text.rindex("session:  "):]
    assert "curate: on, last run" in status


def age_all(conn):
    for (sid,) in conn.execute("SELECT DISTINCT session_id FROM memory_captures").fetchall():
        age(conn, sid)


def test_curate_now_with_nothing_closed_says_why(conn, data_dir, vault):
    text, _ = converse(conn, data_dir, vault, ["una pregunta", "/curate now"])
    assert "curate: nothing to summarise now; 1 session(s) waiting" in text
    assert digests(vault) == []


@pytest.mark.parametrize("lines", [["/capture off"], ["/recall off"],
                                   ["/capture off", "/recall off"]])
def test_the_session_s_switches_do_not_stop_curating_what_was_captured(conn, data_dir, vault,
                                                                       lines):
    """D12: `/capture off` writes no new capture and `/recall off` sends nothing of the vault;
    neither is about summarising what was already captured, which sends nothing."""
    text, provider = converse(conn, data_dir, vault, [
        *lines, Action(lambda terminal: closed_session(conn, data_dir, vault)), "/curate now"])
    assert len(digests(vault)) == 1 and provider.calls == 0
    assert "memory: curated 1 session(s)" in text


def test_no_machine_name_writes_nothing_and_says_why(conn, data_dir, vault):
    closed_session(conn, data_dir, vault)
    before = fingerprint(vault)
    text, _ = converse(conn, data_dir, vault, ["/curate now", "/curate"], environ={})
    assert fingerprint(vault) == before
    assert ("memory: closed sessions are not summarised into the vault "
            "(HARNESS_MEMORY_MACHINE is not set)") in text
    assert "curate: off (HARNESS_MEMORY_MACHINE is not set); nothing was written" in text


def test_no_vault_says_nothing_at_the_opening_and_curate_says_why(conn, data_dir, vault):
    closed_session(conn, data_dir, vault)
    before = fingerprint(vault)
    text, _ = converse(conn, data_dir, None, ["/curate", "/curate now"])
    assert fingerprint(vault) == before
    assert "closed sessions" not in text and "memory: curated" not in text
    assert text.count("curate: no vault is configured; nothing is summarised") == 2


def test_each_call_reads_the_environment_again(conn, data_dir, vault, monkeypatch):
    """The switch is read at each pass (the conversation's environment is the process's own,
    as in `chat`): turned off after the opening, `/curate now` writes nothing."""
    monkeypatch.setenv("HARNESS_MEMORY_MACHINE", "equipo-demo")
    terminal = ScriptedTerminal([
        Action(lambda terminal: monkeypatch.setenv("HARNESS_MEMORY_CURATE", "off")),
        Action(lambda terminal: closed_session(conn, data_dir, vault)),
        "/curate now"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, CountingProvider(),
                                           vault=vault, mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    text = "\n".join(terminal.shown)
    assert OPENING_ON in text  # on at the opening
    assert digests(vault) == []
    assert "curate: off (HARNESS_MEMORY_CURATE=off); nothing was written" in text


def test_curate_takes_nothing_or_now(conn, data_dir, vault):
    text, _ = converse(conn, data_dir, vault, ["/curate list", "/curate distill"])
    assert text.count("/curate takes nothing or now") == 2


def test_the_pass_never_runs_inside_a_turn(conn, data_dir, vault, monkeypatch):
    """Never inside a turn: no pass starts while the provider is asked."""
    from harness import curation_flow

    asking = {"now": False, "inside": 0, "passes": 0}
    real = curation_flow.curate_pass

    def counting(*args, **kwargs):
        asking["passes"] += 1
        asking["inside"] += asking["now"]
        return real(*args, **kwargs)

    class Watching(CountingProvider):
        async def ask(self, request, on_sent):
            asking["now"] = True
            try:
                await asyncio.sleep(0)
                return await super().ask(request, on_sent)
            finally:
                asking["now"] = False

    monkeypatch.setattr(curation_flow, "curate_pass", counting)
    provider = Watching()
    converse(conn, data_dir, vault, ["una pregunta", "/new", "otra pregunta"],
             provider=provider)
    assert provider.calls == 2 and asking["passes"] == 2 and asking["inside"] == 0
