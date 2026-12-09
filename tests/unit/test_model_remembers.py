"""model-remembers: the model looks in the memory before asking (the search-first rule), and a
fact the person said in plain text in one conversation is found by `memory.search` and read
back by `memory.read` in a later one, through the turn's capture alone (no `/remember`, no
box). A copy of the synthetic vault in `tmp_path` and the scripted Mock only."""

from __future__ import annotations

import asyncio
import re

from harness.mcp.config import LoadedConfig
from harness.memory import recall
from tests.conftest import fingerprint
from tests.plan_support import plan_reply
from tests.shell_support import CountingProvider, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import Recording, turn

ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo", "HARNESS_OUTPUT": "normal"}
NO_LIST = LoadedConfig(None)
FACT = ("El portal de demo está en http://127.0.0.1:1/portal-demo y me gustan las respuestas "
        "cortas")
FINAL = "Respuesta final sintetica: el portal de demo esta en la direccion guardada."


def converse(conn, data_dir, vault, lines, provider):
    terminal = ScriptedTerminal(list(lines), [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, vault=vault,
                                           environ=ENV, mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    return terminal.text


def results(prompt: str) -> str:
    found = re.search(r"<<<RESULTADOS (\S+)\n(.*?)\nRESULTADOS \1>>>", prompt, re.DOTALL)
    assert found is not None
    return found.group(2)


def test_the_rule_is_short_and_goes_with_the_memory_tools(conn, data_dir, vault):
    assert len(recall.SEARCH_FIRST_RULE) < 300
    assert recall.SEARCH_FIRST_RULE in recall.MEMORY_RULE_TOOLS
    assert recall.SEARCH_FIRST_RULE not in recall.MEMORY_RULE  # plain chat: no tool to call
    provider = Recording({turn(1): FINAL})
    converse(conn, data_dir, vault, ["léeme el correo de la cuenta demo"], provider)
    (prompt,) = provider.prompts
    assert "memory.search(" in prompt and recall.SEARCH_FIRST_RULE in prompt


def test_without_a_vault_the_rule_is_absent(conn, data_dir):
    provider = CountingProvider()
    converse(conn, data_dir, None, ["léeme el correo de la cuenta demo"], provider)
    (prompt,) = provider.prompts
    assert recall.SEARCH_FIRST_RULE not in prompt and "memory." not in prompt


def test_a_fact_said_in_plain_text_is_found_and_read_in_a_later_conversation(
        conn, data_dir, vault):
    """Conversation 1 says the fact; its turn is captured without asking. Conversation 2 (a
    new conversation and session over the same vault and data folder) searches with words of
    the fact, reads the note it found, and answers."""
    before = fingerprint(vault)
    converse(conn, data_dir, vault, [FACT], CountingProvider())
    (captured,) = [p for p in set(fingerprint(vault)) - set(before) if p.endswith(".md")]
    assert captured.startswith("daily/harness/")
    assert "127.0.0.1:1/portal-demo" in (vault / captured).read_text(encoding="utf-8")

    search = {"id": "s", "server": "memory", "tool": "search",
              "args": {"terms": "portal demo", "translation": "demo portal"}}
    read = {"id": "r", "server": "memory", "tool": "read", "args": {"path": captured}}
    provider = Recording({turn(1): plan_reply(search), turn(2): plan_reply(read),
                          turn(3): FINAL})
    text = converse(conn, data_dir, vault, ["abre el portal de demo, como la otra vez"],
                    provider)
    first, second, third = provider.prompts[:3]
    assert recall.SEARCH_FIRST_RULE in first
    assert captured in results(second)  # the search found the capture of conversation 1
    assert "http://127.0.0.1:1/portal-demo" in results(third)  # the read returns the fact
    assert "respuestas cortas" in results(third)
    assert FINAL in text
