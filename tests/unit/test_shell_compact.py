"""tui-messages: the concise full screen shows one short line per step and folds the
harness's narration of a turn into its details; it never shortens or hides an alert."""

from __future__ import annotations

import pytest

from harness.shell.compact import DETAILS, KEEP, SHORT, Compactor
from tests.mcp_support import hang_guard  # noqa: F401 - fixture

LOOP = "loop 01a25c71-aaaa-bbbb-cccc-000000000000"
PLAN = "01a25c73-aaaa-bbbb-cccc-000000000000"


def _turn() -> Compactor:
    compactor = Compactor()
    compactor.start_turn(100.0)
    return compactor


def test_a_turn_of_two_reads_is_two_short_lines_a_send_and_a_footer():
    c = _turn()
    assert c.harness(f"{LOOP}: turn 1 of 5: the question, with the catalogue",
                     now=100).how == DETAILS
    assert c.harness("plan: 2 steps: workspace.read calc.py; workspace.read test_calc.py; "
                     "folded: /detail 11 shows it whole once this command ends",
                     now=100).how == DETAILS
    assert c.harness(f"running plan: {PLAN}, 2 step(s), every one a read", now=100).how \
        == DETAILS
    assert c.foreign() == DETAILS  # the canonical steps under it
    assert c.foreign() == KEEP  # and nothing after them
    first = c.harness("step 1 of 2 (read_calc): workspace.read completed in 1 ms, 123 bytes, "
                      "0 credential(s) redacted", now=101)
    assert (first.how, first.short, first.warn) == (SHORT, "+ read calc.py (123 bytes)", False)
    second = c.harness("step 2 of 2 (t): workspace.read completed in 0 ms, 9 bytes, "
                       "2 credential(s) redacted", now=101)
    assert second.short == "+ read test_calc.py (9 bytes), 2 credential(s) redacted"
    assert second.warn  # a redaction is never hidden
    sent = c.harness("sending to copilot_web: turn 2 of 5, 1454 characters, 2 result(s); the "
                     "rules", now=102)
    assert sent.short == "! sent 2 results to copilot_web (1454 characters)"
    assert c.harness(f"{LOOP}: the reply holds no plan; it is the answer", now=110).how \
        == DETAILS
    end = c.harness(f"{LOOP}: completed (answer) after 2 send(s) to copilot_web", now=114)
    assert end.short == "copilot_web · 2 sends · 14 s"


def test_the_provider_outside_the_machine_is_said_once_per_session_in_short():
    c = _turn()
    line = (f"{LOOP}: from here on, what the reads return goes to copilot_web, a provider "
            "outside this machine; each turn is one line here")
    first = c.harness(line, now=1, session="s1")
    assert first.how == SHORT and first.warn
    assert first.short == "! reads and command output are sent to copilot_web"
    assert c.harness(line, now=2, session="s1").how == DETAILS
    assert c.harness(line, now=3, session="s2").how == SHORT  # a new session: said again


@pytest.mark.parametrize("line", [
    "error: step 1 of 1 (e): workspace.edit failed: the old lines are not in the file",
    "warning: 2 credential(s) redacted",
    "interrupted: step 1 of 2 (a): workspace.read interrupted: Ctrl+C",
    "step 1 of 2 (a): workspace.read not run: the plan stopped",
    f"{LOOP}: completed (limit) after 5 send(s) to mock",
    "plan: the reply holds no plan; it is the answer, and nothing was run",
    "Edit approval requested",
    "anything else the harness says",
])
def test_alerts_refusals_and_unknown_lines_are_shown_as_they_are(line):
    assert _turn().harness(line, now=0).how == KEEP


def test_only_a_completed_plan_of_reads_is_a_shorter_outcome():
    c = _turn()
    done = (f"plan: {PLAN} completed: 2 of 2 step(s); the results go back to mock in the next "
            "turn; that turn is one line here when it goes")
    assert c.outcome(done, done=True).short == \
        "plan completed: 2 of 2 step(s); the results go to mock"
    assert c.outcome(done, done=False) is None
    assert c.outcome("written: step 1 of 1 (e): workspace.edit src/app.py, sha256 ab, 1 bytes",
                     done=True) is None


TREE = "its process group was ended; a program that left the group is not tracked"


@pytest.mark.parametrize(("code", "short", "warn"), [
    ("0", "+ pytest -q — exit 0 (0.8 s)", False),
    ("1", "! pytest -q — exit 1 (0.8 s)", True),
])
def test_a_command_that_ran_to_its_exit_is_one_short_line(code, short, warn):
    ran = f"ran: pytest -q: exit {code} in 0.8 s; {TREE}; its output is above (foreign text)"
    route = _turn().outcome(ran, done=True)
    assert (route.how, route.short, route.warn) == (SHORT, short, warn)
    again = f"plan: {PLAN}: run: exit {code} in 0.8 s; {TREE}; how it ended goes back to mock"
    assert _turn().harness(again, now=0).how == DETAILS


@pytest.mark.parametrize("line", [
    "ran: pytest -q: stopped at its timeout of 60 s after 60.0 s; "
    f"{TREE}; it may have done only part of its work: check the folder; its output is above "
    "(foreign text)",
    "ran: pytest -q: interrupted (Ctrl+C) after 1.0 s; "
    f"{TREE}; it may have done only part of its work: check the folder; its output is above "
    "(foreign text)",
    "ran: pytest -q: exit 0 in 0.8 s; WARNING: something it started may still be running; "
    "it may have done only part of its work: check the folder; its output is above "
    "(foreign text)",
    "refused: run: not_allowed: the program is not on the list; nothing was run",
    "not run: pytest -q: rejected; nothing was run",
    "uncertain: pytest -q: an error once the start was asked; check the folder",
])
def test_a_run_that_did_not_simply_exit_stays_whole(line):
    assert _turn().outcome(line, done=True) is None
    assert _turn().outcome(line, done=False) is None


@pytest.mark.parametrize("line", [
    f"plan: {PLAN}: run: stopped at its timeout of 60 s after 60.0 s; {TREE}; how it ended",
    f"plan: {PLAN}: not run: the person rejected it in its box; nothing more is sent",
    "run: approved; starting pytest -q",
])
def test_the_plan_line_of_a_run_that_did_not_simply_exit_is_kept(line):
    assert _turn().harness(line, now=0).how == KEEP


def test_a_decided_box_folds_to_its_title_and_two_lines():
    from harness.shell.compact import box_preview

    edit = ["Edit approval requested", "  file:     src/app.py", "  warning:  w",
            "  bytes:    151 -> 150", "  hash:     h"]
    assert box_preview(edit) == [0, 1, 3]
    run = ["Run approval requested", "  warning:  w", "  source:   the model's plan",
           "  output:   o", "  risks:    r"]
    assert box_preview(run) == [0, 2]
    assert box_preview(["Plan approval requested", "a", "b", "c"]) == [0, 1, 2]


@pytest.mark.parametrize("line", [
    f"plan: {PLAN}: one command; it is shown with its exact words and asked in its own box, "
    "like /run",
    "step 1 of 1 (r): workspace.run output (foreign text)",
])
def test_the_run_step_narration_goes_to_the_details(line):
    c = _turn()
    assert c.harness(line, now=0).how == DETAILS
    assert c.foreign() == KEEP  # the command's output that follows stays on the screen


async def test_the_copy_of_a_decided_edit_box_is_folded_whole_and_opens(tmp_path, hang_guard):  # noqa: F811
    from harness.mcp.config import LoadedConfig
    from harness.shell.tui import BoxCopyBlock
    from tests.tui_support import Tui
    from tests.unit.test_agent_default import ASK, EDIT_TURNS
    from tests.unit.test_loop_prompt_economy_agent import Chat
    from tests.unit.test_shell_tui_buttons import _enabled
    from tests.workspace_support import builder

    built = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Chat(EDIT_TURNS), arm_s=0.0, environ={},
              mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await tui.send(pilot, f"/workspace {built.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, ASK)
        await tui.approval_box(pilot)
        await tui.read_box(pilot)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: "completed (answer)" in tui.side())
        await tui.ready(pilot)
        block = tui.app.query_one(BoxCopyBlock)
        shown = str(block.render())
        assert shown.splitlines()[0] == "Edit approval requested"
        assert "file:" in shown and "bytes:" in shown and "hash:" not in shown
        assert f"… {block.total - 3} more lines · enter/click to expand" in shown
        assert "hash:" in tui.app.shown_text("all")  # whole in /copy all
        tui.app.toggle_item(block)
        await pilot.pause(0.05)
        assert "hash:" in str(block.render())  # one keypress opens every line
        await tui.send(pilot, "/exit")
