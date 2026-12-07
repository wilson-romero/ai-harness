"""outcome-always-visible: every approval's outcome line is an `Outcome` with the state its
words say, and the plain terminal keeps its characters. A run's output comes before its
outcome, which is the last harness line of the run; the line said before the start says
"starting", never "running". No screen here: the full screen is in test_outcome_screen."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from harness.mcp.config import LoadedConfig
from harness.mcp.plan_flow import report_line
from harness.mcp.plan_run import PlanReport, StepResult
from harness.outcome import DONE, NOT_DONE, UNCERTAIN, Outcome, of_status
from harness.remember_flow import RememberOutcome
from harness.remember_flow import outcome_line as remember_line
from harness.workspace import run_flow
from harness.workspace.run import Capture, RunResult
from harness.workspace.undo_flow import UndoOutcome
from harness.workspace.undo_flow import outcome_line as undo_line
from harness.workspace.write_flow import WriteOutcome
from harness.workspace.write_flow import outcome_line as write_line
from tests.shell_support import CODE, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import Recording
from tests.workspace_support import run_environ

PATH = str(Path(sys.executable).parent)
NO_LIST = LoadedConfig(None)
STATES = {"applied": DONE, "completed": DONE, "not_approved": NOT_DONE, "refused": NOT_DONE,
          "uncertain": UNCERTAIN}


def test_an_outcome_is_its_text_and_knows_its_state():
    line = Outcome("written: a.md", DONE)
    assert line == "written: a.md" and line.state == DONE and f"{line}" == "written: a.md"
    with pytest.raises(ValueError):
        Outcome("x", "maybe")
    assert {status: of_status(status) for status in STATES} == STATES


@pytest.mark.parametrize("status", ["applied", "not_approved", "refused", "uncertain"])
def test_a_write_undo_and_note_outcome_has_the_state_of_its_status(status):
    code = {"applied": "ok", "not_approved": "rejected", "refused": "changed",
            "uncertain": "uncertain"}[status]
    lines = [
        write_line("docs/a.md", WriteOutcome(status, code, "detalle", "c1", "ab" * 32)),
        undo_line(UndoOutcome(status, code, "detalle", "c1", "docs/a.md", "ab" * 32)),
        remember_line(RememberOutcome(status, code, "detalle", "c1", "Memoria-CC/n.md",
                                      "ab" * 32, None, "preference")),
    ]
    for line in lines:
        assert isinstance(line, Outcome) and line.state == STATES[status], line
    if status == "uncertain":
        assert all("check the" in line for line in lines)
    if status in ("not_approved", "refused"):
        assert all("nothing was written" in line for line in lines)


def _result(stop: str, *, tree_ended: bool = True) -> RunResult:
    return RunResult(0 if stop == "exit" else None, stop, 1000, Capture(), Capture(),
                     tree_ended)


@pytest.mark.parametrize(("outcome", "state", "words"), [
    (run_flow.RunOutcome("completed", "ok", "exit 0 in 1.0 s", "c", ("python", "a.py"),
                         result=_result("exit")), DONE, "ran: python a.py: exit 0"),
    (run_flow.RunOutcome("completed", "timeout", "stopped at its timeout", "c", ("python",),
                         result=_result("timeout")), UNCERTAIN, "check the folder"),
    (run_flow.RunOutcome("completed", "interrupted", "interrupted (Ctrl+C)", "c", ("python",),
                         result=_result("interrupted")), UNCERTAIN, "check the folder"),
    (run_flow.RunOutcome("completed", "ok", "exit 0; WARNING", "c", ("python",),
                         result=_result("exit", tree_ended=False)), UNCERTAIN, "check the folder"),
    (run_flow.RunOutcome("not_approved", "rejected", "nothing was run", "c", ("python",)),
     NOT_DONE, "not run: python: rejected; nothing was run"),
    (run_flow.RunOutcome("refused", "start_failed", "it could not start", "c", ("python",)),
     NOT_DONE, "refused: run: start_failed"),
    (run_flow.RunOutcome("uncertain", "uncertain", "it may have run", "c", ("python",)),
     UNCERTAIN, "check the folder"),
])
def test_a_run_outcome_has_the_state_its_words_say(outcome, state, words):
    line = run_flow.outcome_line(outcome)
    assert isinstance(line, Outcome) and line.state == state and words in line


@pytest.mark.parametrize(("status", "state", "start"), [
    ("completed", DONE, "plan: p1 completed: 1 of 1 step(s)"),
    ("failed", NOT_DONE, "error: plan p1 failed"),
    ("interrupted", NOT_DONE, "interrupted: plan p1 stopped"),
    ("timeout", NOT_DONE, "error: plan p1 ran out"),
    ("not_run", NOT_DONE, "error: plan p1 was not run"),
])
def test_a_plan_report_line_has_the_state_of_how_the_plan_ended(status, state, start):
    step = StepResult(1, "a", "synthetic", "get", "completed" if status == "completed"
                      else "failed")
    line = report_line(PlanReport("p1", status, (step,), 1, "tool_error", "detalle"), 1, 30)
    assert isinstance(line, Outcome) and line.state == state and line.startswith(start)


def test_a_plain_run_shows_its_output_first_and_its_outcome_last(conn, data_dir, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "uno.py").write_text("print('salida uno')\n", encoding="utf-8", newline="\n")
    terminal = ScriptedTerminal([f"/workspace {work}", "/run python uno.py"], [CODE])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording({}),
                                           environ=run_environ(PATH),
                                           mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    shown = terminal.shown
    starting = next(n for n, line in enumerate(shown) if line.startswith("run: approved; "))
    output = next(n for n, line in enumerate(shown) if line == "| | salida uno")
    ran = next(n for n, line in enumerate(shown) if line.startswith("ran: python uno.py: "))
    assert starting < output < ran
    assert shown[starting].startswith("run: approved; starting python uno.py in ")
    assert shown[ran].endswith("; its output is above (foreign text)")
    assert not any(line.startswith(("|", "run:")) for line in shown[ran + 1:])
    assert "approved; running" not in terminal.text


@pytest.mark.parametrize(("status", "state"), [("completed", DONE), ("cancelled", NOT_DONE),
                                               ("failed", NOT_DONE),
                                               ("awaiting_approval", NOT_DONE),
                                               ("uncertain", UNCERTAIN)])
def test_a_skill_report_ends_in_one_outcome(conn, data_dir, status, state):
    from harness.skills.engine import RunOutcome

    class Recorder(ScriptedTerminal):
        def __init__(self) -> None:
            super().__init__([])
            self.outcomes: list[tuple[list[str], str]] = []

        def show_outcome(self, rows, state: str) -> None:
            from harness.shell.render import row_text

            self.outcomes.append(([row_text(row) for row in rows], state))

    terminal = Recorder()
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording({}),
                                           mcp_config=lambda: NO_LIST)
    conversation._skill_report(RunOutcome("r1", status, output="## Resumen\nTexto.",
                                          message="el mensaje", applied=("efecto/x.md",)))
    assert len(terminal.outcomes) == 1
    rows, got = terminal.outcomes[0]
    assert got == state, got
    assert rows[-1 if status != "awaiting_approval" else -2] == \
        f"skill: run r1 is {status}"
    if status == "completed":
        assert rows[0] == "applied: efecto/x.md" and "| Texto." in terminal.text
    else:
        assert rows[0] == "skill: r1: el mensaje"
