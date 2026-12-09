"""Whatever a person types, a command with a bad argument prints an error and the conversation
goes on (review 2026-11-25): no traceback, no exit, nothing sent."""

from __future__ import annotations

import pytest

from harness.shell.parser import COMMANDS
from tests.shell_support import ScriptedTerminal, make_conversation

# Arguments that once escaped as exceptions (`²` to int(), a NUL to os.lstat) and their kin.
HOSTILE = ["²", "٣", "a\x00b", "\udcff", "-1", "0", "9" * 30, "../x", "--x", "=", "a=", "=a",
           "--file", "x" * 5000, "​", "CON", "--project", "\x1b[31m"]
TEMPLATES = ["/new {}", "/new --project {}", "/resume {}", "/memory {}", "/skill {}",
             "/skill demo-echo {}", "/skill demo-echo --file {}", "/skill demo-echo --file text={}",
             "/skill demo-echo text={}", "/file {}", "/mode {}",
             "/plan {}",  # code-mode slice 2: with no MCP list, refused before sending
             "/agent {}",  # code-mode A3: without HARNESS_LOOP_PROVIDERS, refused the same
             "/workspace {}", "/workspace send {}",  # workspace-tools B2
             "/run {}", "/run --cwd {} x", "/run --timeout {} x",  # code-run: refused
             "/detail {}", "/output {}",  # loop-prompt-economy D3, D6
             "/permissions {}",  # permission-modes
             "/remember {}", "/remember --type {} x",  # memory-remember
             "/recall {}",  # memory-recall
             "/capture {}",  # memory-capture
             "/browser {}",  # browser-tool
             "/curate {}",  # memory-curator, slice D2
             "/rules {}",  # rules-once-per-conversation
             "/copy {}"]  # shell-tui D7, revised 2026-11-30


def test_every_command_that_takes_arguments_is_covered():
    taking = {name for name, (least, most) in COMMANDS.items() if most is None or most > 0}
    assert taking == {template.split()[0][1:] for template in TEMPLATES}


@pytest.mark.parametrize("template", TEMPLATES)
async def test_a_bad_argument_prints_an_error_and_the_conversation_goes_on(conn, data_dir, vault,
                                                                           template):
    lines = ["/sessions"]
    for value in HOSTILE:
        quoted = '"' + value.replace('"', "") + '"'
        lines += [template.format(quoted), "/status"]
    lines.append("/exit")
    terminal = ScriptedTerminal(lines)
    conversation, _, provider = make_conversation(conn, data_dir, terminal, vault=vault)
    assert await conversation.run(None, "demo-alpha") == 0
    assert sum(line.startswith("last request:") for line in terminal.shown) == len(HOSTILE)
    assert "leaving the conversation" in terminal.shown
    # With a vault, `/plan` and `/agent` have the memory reads to plan with (memory-recall cut
    # B): a hostile text is then a question to the model, not a refusal.
    if not template.startswith(("/skill", "/plan", "/agent")):
        assert provider.calls == 0


@pytest.mark.parametrize("template", ["/plan {}", "/agent {}"])
@pytest.mark.parametrize("recall_off", [False, True], ids=["no-vault", "recall-off"])
async def test_with_no_tool_a_plan_or_agent_is_refused_and_nothing_is_sent(
        conn, data_dir, vault, template, recall_off):
    """Independent review of #73, BAJA 7: without a tool to offer (no vault, or `/recall off`
    with one), `/plan` and `/agent` refuse a hostile text and send nothing, as before cut B."""
    lines = ["/sessions", *(["/recall off"] if recall_off else [])]
    for value in HOSTILE:
        quoted = '"' + value.replace('"', "") + '"'
        lines += [template.format(quoted), "/status"]
    lines.append("/exit")
    terminal = ScriptedTerminal(lines)
    conversation, _, provider = make_conversation(conn, data_dir, terminal,
                                                  vault=vault if recall_off else None)
    assert await conversation.run(None, "demo-alpha" if recall_off else None) == 0
    assert sum(line.startswith("last request:") for line in terminal.shown) == len(HOSTILE)
    assert "leaving the conversation" in terminal.shown
    assert provider.calls == 0


@pytest.mark.parametrize(("line", "said"), [
    ("/resume ²", "/resume takes a number from 1 to"),
    ("/file a\x00b", "cannot be read"),
    ("/skill demo-echo --file text=a\x00b", "cannot be read"),
])
async def test_the_inputs_the_review_found(conn, data_dir, line, said):
    terminal = ScriptedTerminal(["/sessions", line, "/exit"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal)
    assert await conversation.run() == 0
    assert any(row.startswith("error:") and said in row for row in terminal.shown)
