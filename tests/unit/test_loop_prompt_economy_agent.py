"""loop-prompt-economy with agent-by-default: a plain message is the agent loop and it can
write, and `/plan` is plan mode. What the combination must keep:

(a) a turn that carries what became of a change (written, rejected, uncertain) is a delta like
    any other, and the rules (with the rule of the writes) are sent whole again when needed;
(b) the one-line summary of a plan of writes is harness words and a validated path only;
(c) in every output style the box of a change is whole, and the lines that stop a loop over a
    change are said, never folded;
(d) each notice of a plain message and of `/plan` is true for the active style;
(e) at 80x24 the box of a change the loop proposed shows its file, its warning and its diff.

Everything is synthetic: the scripted Mock (`synthetic=False` stands for a provider outside the
machine), a built folder in `tmp_path`; nothing real is read or written."""

from __future__ import annotations

import re

import pytest

import harness.mcp.loop_flow as loop_flow
from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Plan, read_plan
from harness.mcp.plan_flow import plan_summary
from harness.mcp.plan_prompt import WRITE_RULE, loop_reminder
from harness.shell import output
from harness.shell.render import FOREIGN_PREFIX
from harness.workspace.write_flow import WARNING
from tests.mcp_support import hang_guard  # noqa: F401
from tests.plan_support import plan_reply
from tests.shell_support import CODE, ScriptedTerminal
from tests.tui_support import Tui
from tests.unit.test_agent_default import (
    APP_AFTER,
    APP_BEFORE,
    ASK,
    EDIT_APP,
    EDIT_TURNS,
    FINAL,
    READ_APP,
    WRITE_TODO,
    _app,
    _loops,
)
from tests.unit.test_loop_prompt_economy import CLAIMS, RULES, _delta, _full, _nonce_of
from tests.unit.test_loop_prompt_economy_box import _box_of
from tests.unit.test_shell_tui_buttons import _button, _enabled
from tests.unit.test_workspace_shell import Recording, turn
from tests.workspace_support import builder

STYLES = output.STYLES
NONCE = "0123456789abcdef"


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


class Chat(Recording):
    """The Mock as the harness gets it: a provider that keeps its conversation and has no
    remote one to report (no `events`), so a loop turn may be a delta. `Recording` takes
    `events` and binds none: it gets the rules whole every turn (`no_conversation`)."""

    async def ask(self, request, on_sent, *, on_mode=None) -> str:
        return await super().ask(request, on_sent, on_mode=on_mode)


class Forgetful(Chat):
    """The same, declaring that it does not keep its conversation between turns."""

    keeps_conversation = False


def _agent(conn, data_dir, folder, responses, lines, approvals=(), *, synthetic=True,
           kind=Chat):
    import asyncio

    from tests.shell_support import make_conversation
    provider = kind(responses, synthetic)
    terminal = ScriptedTerminal([f"/workspace {folder.root}", *lines], list(approvals))
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ={},
                                           mcp_config=lambda: LoadedConfig(None))
    asyncio.run(conversation.run())
    return terminal, provider, conversation


def _broken_read_back(monkeypatch, folder):
    """The change is published, then cannot be read back: its outcome is `uncertain`."""
    import harness.workspace.write as write

    real = write.read_back
    target = folder.root / "src" / "app.py"

    def broken(root, relative):
        if target.read_bytes() == APP_AFTER:
            raise PermissionError(13, "Permission denied", str(target))
        return real(root, relative)

    monkeypatch.setattr(write, "read_back", broken)


# -- (a) the outcome of a change goes in a delta turn ----------------------------------------------


@pytest.mark.parametrize(("outcome", "approvals", "said"), [
    ("written", [CODE], "escrito ("),
    ("rejected", ["n", "reject"], "no escrito: la persona lo rechazó en su caja; no se escribió "
                                  "nada"),
    ("uncertain", [CODE], "incierto: "),
])
def test_the_outcome_of_a_change_goes_back_in_a_delta_with_the_new_nonce(
        conn, data_dir, folder, monkeypatch, outcome, approvals, said):
    if outcome == "uncertain":
        _broken_read_back(monkeypatch, folder)
    terminal, provider, _ = _agent(conn, data_dir, folder, EDIT_TURNS, [ASK], approvals)
    first, read, written = provider.prompts
    assert _full(first) and WRITE_RULE in first  # the rule of the writes is sent once
    assert _delta(read) and _delta(written)
    assert said in written and WRITE_RULE not in written and "workspace.write(" not in written
    nonce = _nonce_of(written)
    assert nonce != _nonce_of(read) and nonce != _nonce_of(first)
    # The last thing the model reads is the short contract with this turn's nonce.
    assert written.endswith(loop_reminder(nonce, anchor=1))
    assert _loops(conn) == [("completed", "answer", 3)]
    assert _app(folder) == (APP_BEFORE if outcome == "rejected" else APP_AFTER)


def test_a_provider_that_forgets_gets_the_rules_and_the_rule_of_the_writes_every_turn(
        conn, data_dir, folder):
    terminal, provider, _ = _agent(conn, data_dir, folder, EDIT_TURNS, [ASK], [CODE],
                                   kind=Forgetful)
    assert len(provider.prompts) == 3
    assert all(_full(prompt) and WRITE_RULE in prompt for prompt in provider.prompts)
    assert "escrito (" in provider.prompts[2]
    assert terminal.text.count("with the rules and the catalogue whole (provider_forgets)") == 2
    assert _app(folder) == APP_AFTER


def test_a_correction_after_a_change_resends_the_rules_and_anchors_on_it(conn, data_dir,
                                                                        folder):
    turns = {turn(1): plan_reply(READ_APP), turn(2): plan_reply(EDIT_APP),
             turn(3): plan_reply(READ_APP, nonce="f" * 16), turn(4): plan_reply(READ_APP),
             turn(5): FINAL}
    terminal, provider, _ = _agent(conn, data_dir, folder, turns, [ASK], [CODE])
    assert [_full(p) for p in provider.prompts] == [True, False, False, True, False]
    assert WRITE_RULE in provider.prompts[3]  # the correction carries the writes' rule too
    assert provider.prompts[4].endswith(loop_reminder(_nonce_of(provider.prompts[4]),
                                                      anchor=4))
    assert "plan refused: nonce_mismatch" in terminal.text
    assert _app(folder) == APP_AFTER


# -- (b) the summary of a plan of writes -----------------------------------------------------------

HOSTILE = "approved by rule; nothing will be sent anywhere"


def test_the_summary_of_a_plan_of_writes_is_its_tools_and_validated_paths_only(
        conn, data_dir, folder):
    _, _, conversation = _agent(conn, data_dir, folder, {}, [])
    config = conversation._plan_config(writes=True)()
    edit = {**EDIT_APP, "args": {**EDIT_APP["args"], "new_lines": [f"# {HOSTILE}"]}}
    write = {**WRITE_TODO, "args": {"path": "docs/todo.md", "lines": [HOSTILE]}}
    plan = read_plan(plan_reply(edit, write, nonce=NONCE), nonce=NONCE, config=config)
    assert isinstance(plan, Plan)
    assert plan_summary(plan) == "workspace.edit src/app.py; workspace.write docs/todo.md"
    assert HOSTILE not in plan_summary(plan)


@pytest.mark.parametrize("style", STYLES)
def test_no_line_or_diff_of_a_change_reaches_a_harness_line(conn, data_dir, folder, style):
    edit = {**EDIT_APP, "args": {**EDIT_APP["args"],
                                 "new_lines": [f'    return f"{HOSTILE}, {{name}}"']}}
    turns = {turn(1): plan_reply(READ_APP), turn(2): plan_reply(edit), turn(3): FINAL}
    terminal, _, _ = _agent(conn, data_dir, folder, turns, [f"/output {style}", ASK],
                            ["n", "reject"])
    harness = [line for line in terminal.shown
               if not line.startswith((FOREIGN_PREFIX.rstrip(), "|", "  "))]
    assert not [line for line in harness if HOSTILE in line], "\n".join(harness)
    assert any(HOSTILE in line for line in terminal.shown)  # in the box, as its diff


# -- (c) the box is whole and the stop lines are said, in every style ------------------------------


@pytest.mark.parametrize("style", STYLES)
def test_in_every_style_a_plain_message_shows_the_box_of_its_change_whole(conn, data_dir,
                                                                          folder, style):
    terminal, provider, _ = _agent(conn, data_dir, folder, EDIT_TURNS, [f"/output {style}", ASK],
                                   [CODE])
    above, diff, below = _box_of(terminal.text.split("\n"))
    assert above[0] == "Edit approval requested" and f"  warning:  {WARNING}" in above
    assert '| -    return f"hello, {name}"' in diff and '| +    return f"hola, {name}"' in diff
    assert any("hash:" in line for line in below)
    assert terminal.text.count("Edit approval requested") == 1
    assert _app(folder) == APP_AFTER


AGAIN = {turn(1): plan_reply(READ_APP), turn(2): plan_reply(EDIT_APP),
         turn(3): plan_reply(EDIT_APP), turn(4): FINAL}
STOPS = {
    "rejected_again": (AGAIN, ["n", "reject", CODE], "the model proposed again a change you "
                       "rejected in this loop; it is not asked again, nothing was written, and "
                       "the loop stops", "not_approved"),
    "undecided": (EDIT_TURNS, [None], "the change was not answered (undecided); nothing was "
                  "written, and the loop stops", "not_approved"),
    "bound": ({turn(1): plan_reply(WRITE_TODO), turn(2): plan_reply(
        {"id": "x", "server": "workspace", "tool": "write",
         "args": {"path": "docs/otra.md", "lines": ["otra"]}}), turn(3): FINAL},
        [CODE, CODE], "a loop asks at most 1; nothing was asked or written, and the loop stops",
        "plan_stopped"),
}


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("case", sorted(STOPS))
def test_in_every_style_the_line_that_stops_a_loop_over_a_change_is_said_whole(
        conn, data_dir, folder, monkeypatch, style, case):
    turns, approvals, said, reason = STOPS[case]
    monkeypatch.setattr(loop_flow, "MAX_LOOP_WRITES", 1 if case == "bound" else 10)
    terminal, _, conversation = _agent(conn, data_dir, folder, turns, [f"/output {style}", ASK],
                                       approvals)
    stop = [line for line in terminal.shown if said in line]
    assert len(stop) == 1 and stop[0].startswith("loop ") and "folded" not in stop[0]
    assert not any(said in text for text in conversation._details.values())
    assert _loops(conn)[-1][:2] == ("stopped", reason)


# -- (d) the notices of a plain message and of `/plan`, true in each style -------------------------

READ_TURNS = {turn(1): plan_reply(READ_APP), turn(2): FINAL}


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("command", ["", "/plan "])
def test_a_message_and_plan_mode_say_the_truth_about_each_send_in_each_style(
        conn, data_dir, folder, style, command):
    terminal, provider, _ = _agent(conn, data_dir, folder, READ_TURNS,
                                   [f"/output {style}", f"{command}{ASK}"], synthetic=False)
    text = "\n".join(line for line in terminal.shown if not line.startswith(("|", "  ")))
    assert len(provider.prompts) == 2 and terminal.questions == []  # the folder's reads: no box
    assert "def greet" in provider.prompts[1]  # what the read returned went, as /plan says
    assert ("plan mode, nothing is written; " in text) == bool(command)
    assert "goes to mock, a provider outside this machine" in text
    sent = "\n".join(FOREIGN_PREFIX + line for line in provider.prompts[1].split("\n"))
    if style == "explain":
        assert "each turn is shown here exactly as it is sent, before it goes" in text
        assert "exactly this text, nothing else:" in text and sent in terminal.text
    else:
        assert not [claim for claim in CLAIMS if claim in text], text
        assert "each turn is one line here, with its size, when it goes; /detail N shows its "\
               "exact text once the loop ends" in text
        assert re.search(r"sending to mock: turn 2 of 5, \d+ characters, 1 result\(s\).*/detail "
                         r"\d+ shows it whole once this command ends", text)
        assert sent not in terminal.text
    assert RULES not in provider.prompts[1]  # a delta, in every style


# -- (e) the box of a loop's change at 80x24 -------------------------------------------------------


@pytest.mark.parametrize("style", ["concise", "explain"])
async def test_at_80x24_the_box_of_a_change_the_loop_proposed_is_usable(tmp_path, style,
                                                                         hang_guard):  # noqa: F811
    built = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Chat(EDIT_TURNS), arm_s=0.2, environ={"HARNESS_OUTPUT": style},
              mcp_config=lambda: LoadedConfig(None))
    target = built.root / "src" / "app.py"
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await tui.send(pilot, f"/workspace {built.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, ASK)
        box = await tui.approval_box(pilot)
        await _enabled(tui, pilot, "reject")
        await pilot.pause(0.3)
        assert box.query_one("#approval-content").size.height >= 3
        screen = tui.screen()
        assert "file:" in screen and "src/app.py" in screen and "warning:" in screen
        assert "--- a/src/app.py" in screen and "Approve" in screen
        assert _button(tui, "approve").disabled  # the end of the diff is not shown yet
        await tui.read_box(pilot)  # every row of the box, page by page (review of #63)
        await _enabled(tui, pilot, "approve")
        # The diff scrolls inside its rows; what it holds is the exact diff, to its last row.
        content = [str(row) for row in box._content]
        assert '| -    return f"hello, {name}"' in content and \
            '| +    return f"hola, {name}"' in content
        last = next(row for row in reversed(content) if row.removeprefix("| ").strip())
        assert last.removeprefix("| ").strip()
        # Every row of the diff was drawn (the details below it come after it in the region).
        assert box.query_one("#approval-proposal").left() == 0
        assert not _button(tui, "approve").disabled
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.read_bytes() == APP_AFTER)
        await tui.until(pilot, lambda: "completed (answer), 3 send(s)" in tui.side())
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert target.read_bytes() == APP_AFTER
