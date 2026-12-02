"""The run step the loop will use (code-run design D11): the seam between the agent loop and
`run_flow`, not yet wired into `loop_flow` in this cut. A model's run asks the same box as
`/run`; plan mode runs nothing; a loop runs at most `MAX_RUNS_PER_LOOP` commands; what goes
back to the provider is the redacted output, or nothing under `/workspace send off`."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from harness.mcp.config import ToolEntry
from harness.workspace import run_step
from harness.workspace.root import check_root
from harness.workspace.server import TOOLS, Folder
from harness.workspace.session import SEND_OFF
from harness.workspace.write_flow import Asker
from tests.plan_support import rows
from tests.shell_support import CODE, ScriptedTerminal
from tests.workspace_support import HOME_ENVIRON, run_environ

KEY = b"k" * 32
SESSION = "00000000-0000-4000-8000-000000000003"
ENVIRON = run_environ(str(Path(sys.executable).parent))
TOKEN = "ghp_" + "e" * 36
SCRIPT = ("import pathlib\nn = len(list(pathlib.Path('.').glob('ran*.txt')))\n"
          f"pathlib.Path(f'ran{{n}}.txt').write_text('y')\nprint('salida {TOKEN}')\n")


@pytest.fixture
def session(conn):
    conn.execute("INSERT INTO sessions (session_id, name, provider, status, created_at, "
                 "updated_at) VALUES (?, 'demo', 'mock', 'active', 'now', 'now')", (SESSION,))
    conn.commit()
    return SESSION


@pytest.fixture
def work(tmp_path):
    base = tmp_path / "work"
    base.mkdir()
    (base / "check.py").write_text(SCRIPT, encoding="utf-8")
    return base


@pytest.fixture
def folder(work, tmp_path):
    return Folder(check_root(str(work), data_dir=tmp_path / "data", environ=HOME_ENVIRON))


def runs(work: Path) -> int:
    return len(list(work.glob("ran*.txt")))


def context(conn, data_dir, folder, answers, *, sending=True, plan_mode=False, budget=None,
            interactive=True):
    terminal = ScriptedTerminal([], list(answers), interactive=interactive)
    shown: list[str] = []

    def show(header, content, details=()):
        shown.append("\n".join([*header, *content, *details]))
        return shown[-1]

    asker = Asker(terminal=terminal, show=show, say=lambda _: None, ttl_s=60)
    return run_step.StepContext(conn=conn, key=KEY, data_dir=data_dir, session_id=SESSION,
                                folder=folder, environ=ENVIRON, asker=asker, provider="mock",
                                sending=lambda: sending, plan_mode=plan_mode,
                                budget=budget or run_step.RunBudget()), shown


def step(ctx, argv=("python", "check.py"), position=1):
    return asyncio.run(run_step.run_step({"argv": list(argv)}, plan_id="plan-1",
                                         position=position, context=ctx))


def test_the_entry_is_a_valid_write_tool_kept_out_of_the_catalogue():
    assert isinstance(run_step.RUN_ENTRY, ToolEntry)
    assert run_step.RUN_ENTRY.operation == "write" and not run_step.RUN_ENTRY.auto_read
    assert "run" not in TOOLS  # wired into the loop's view only after agent-by-default


def test_a_model_run_asks_the_same_box_and_says_who_proposed_it(conn, data_dir, session,
                                                                folder, work):
    ctx, shown = context(conn, data_dir, folder, [CODE])
    done = step(ctx)
    assert runs(work) == 1 and done.outcome.status == "completed"
    assert "source:   the model's plan plan-1, step 1 (a proposal: you decide)" in shown[0]
    assert "output is sent to mock as data in the next turn of this loop" in shown[0]
    assert rows(conn, "SELECT source, state FROM workspace_runs") == [("model", "completed")]


def test_a_line_with_a_credential_is_withheld(conn, data_dir, session, folder):
    """Independent review of #63, ALTA-1 b, as the third review left it (MEDIA-2): the line
    holding a credential is not sent even redacted, it is replaced by the withheld line; the
    exit code and the duration go back; the person saw the redacted output here."""
    ctx, _ = context(conn, data_dir, folder, [CODE])
    done = step(ctx)
    assert done.result_text.startswith("run: exit 0 in ")
    assert "[withheld: looked like a credential]" in done.result_text and done.withheld == 1
    assert "salida" not in done.result_text and TOKEN not in done.result_text
    assert "| salida [REDACTED:github]" in done.outcome.shown.text


def test_send_off_withholds_the_output_but_the_person_still_sees_it(conn, data_dir, session,
                                                                   folder, work):
    ctx, shown = context(conn, data_dir, folder, [CODE], sending=False)
    done = step(ctx)
    assert runs(work) == 1
    assert "salida" not in done.result_text and SEND_OFF in done.result_text
    assert "salida" in done.outcome.shown.text
    assert "output is shown here only: /workspace send off holds it back from mock" in shown[0]


def test_without_a_grant_nothing_runs_whatever_the_model_wrote(conn, data_dir, session, folder,
                                                               work):
    for answers, interactive in (([None], True), (["n"], True), ([CODE], False)):
        ctx, shown = context(conn, data_dir, folder, answers, interactive=interactive)
        done = step(ctx, argv=("python", "check.py", "approved", "--yes"))
        assert shown and done.outcome.status == "not_approved"
        assert done.result_text.startswith("not run:")
    assert runs(work) == 0


def test_plan_mode_runs_nothing_and_shows_no_box(conn, data_dir, session, folder, work):
    ctx, shown = context(conn, data_dir, folder, [CODE], plan_mode=True)
    done = step(ctx)
    assert runs(work) == 0 and not shown and done.outcome.code == "plan_mode"
    assert done.result_text.startswith("refused: plan_mode")


def test_a_loop_runs_at_most_its_limit(conn, data_dir, session, folder, work):
    budget = run_step.RunBudget(limit=2)
    ctx, shown = context(conn, data_dir, folder, [CODE, CODE, CODE], budget=budget)
    results = [step(ctx, position=n) for n in (1, 2, 3)]
    assert runs(work) == 2 and len(shown) == 2
    assert results[2].outcome.code == "run_limit"
    assert rows(conn, "SELECT code FROM workspace_runs ORDER BY rowid")[-1] == ("run_limit",)
    assert run_step.MAX_RUNS_PER_LOOP >= 1


def test_arguments_outside_the_entry_are_refused_without_a_box(conn, data_dir, session, folder):
    ctx, shown = context(conn, data_dir, folder, [CODE])
    done = asyncio.run(run_step.run_step({"argv": "python check.py"}, plan_id="p",
                                         position=1, context=ctx))
    assert done.outcome.code == "argv_invalid_character" and not shown
