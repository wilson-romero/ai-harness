"""outcome-always-visible: on the full screen, what became of every approval is on the screen
as soon as the harness says it, whole and after the words of its state, at every size the
tests use; never inside the folded block of the box's notice, never under a command's output.

Before (measured on 2026-12-02 at 80x24, develop `5e3a807`): the outcome line joined the
notice block of the box, which arrived folded; `ok`, `start_failed` and `uncertain` showed the
same `… 7 more lines · enter/click to expand`. The kinds of approval are those of the code:
every caller of `approvals.decide` (write_flow.ask for runs, writes, edits, undos and notes;
plan_flow for a plan; loop_flow for a send; the skill engine for a skill's step).

The oracle is the composed screen cut to the pane (`tests.outcome_support.pane`), never the
rows of a block. Synthetic folder, vault and MCP server; the Mock; commands run with this
interpreter. No real provider, browser or vault."""

from __future__ import annotations

import errno
import sys
from pathlib import Path

import pytest

from harness.mcp.config import LoadedConfig
from tests.mcp_support import hang_guard  # noqa: F401 - fixture
from tests.outcome_support import (
    SIZE_IDS,
    SIZES,
    Held,
    decide,
    last_said,
    outcome_shown,
    pane,
    squash,
)
from tests.plan_support import ALPHA, BETA, QUESTION, McpList, plan_reply, scripted_mock
from tests.tui_support import Tui
from tests.workspace_support import builder, run_environ

PATH = str(Path(sys.executable).parent)
NO_LIST = LoadedConfig(None)
MARK = ("import pathlib, sys\nn = len(list(pathlib.Path('.').glob('ran*.txt')))\n"
        "pathlib.Path(f'ran{n}.txt').write_text('yes')\nprint('ran', *sys.argv[1:])\n")
LONG = "for n in range(400):\n    print('line', n)\n"
FAIL = "import sys\nprint('failing')\nsys.exit(3)\n"
SLEEP = "import time\ntime.sleep(30)\n"
# The smallest pane where a run's box can still be read and approved (below it the box fails
# closed: `NO_ROOM`), measured here.
TINY = (60, 18)


def _work(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    for name, text in (("mark.py", MARK), ("long.py", LONG), ("fail.py", FAIL),
                       ("sleep.py", SLEEP)):
        (work / name).write_text(text, encoding="utf-8", newline="\n")
    return work


def _runs(work: Path) -> int:
    return len(list(work.glob("ran*.txt")))


def _data(tmp_path: Path) -> Path:
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    return data_dir


async def _workspace(tui, pilot, folder: Path) -> None:
    await tui.send(pilot, f"/workspace {folder}")
    await tui.until(pilot, lambda: "Workspace" in tui.side() or "workspace:" in tui.text())
    await tui.ready(pilot)


# -- /run: every outcome of a command the person typed ------------------------------------------


@pytest.mark.parametrize("size", [*SIZES, TINY], ids=[*SIZE_IDS, "tiny"])
async def test_every_outcome_of_a_run_is_on_the_screen(tmp_path, monkeypatch, size):
    from harness.workspace import run

    work = _work(tmp_path)
    tui = Tui(_data(tmp_path), arm_s=0.0, environ=run_environ(PATH), mcp_config=lambda: NO_LIST)
    real_start = run._create_platform_compatible_process

    async def cannot_start(**_kwargs):
        raise OSError(errno.ENAMETOOLONG, "The filename or extension is too long")

    async def breaks(**_kwargs):
        raise RuntimeError("an error after the start was asked")

    async with tui.app.run_test(size=size) as pilot:
        await _workspace(tui, pilot, work)
        # done: exit 0, and a long output that comes before the outcome, never after it
        await tui.send(pilot, "/run python mark.py uno")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "+ python mark.py uno — exit 0", "done")
        await tui.send(pilot, "/run python long.py")
        await decide(tui, pilot, "approve")
        # concise (tui-messages): one short line; the whole `ran:` line is in the details
        await outcome_shown(tui, pilot, "+ python long.py — exit 0", "done")
        assert "ran: python long.py: exit 0" in tui.app.shown_text("all")
        assert "its output is above" in tui.app.shown_text("all")
        # done with a failing exit: it ran, and the line says how it ended
        await tui.send(pilot, "/run python fail.py")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "! python fail.py — exit 3", "done")
        # declined: rejected, and undecided (Ctrl+C at the box)
        await tui.send(pilot, "/run python mark.py dos")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not run: python mark.py dos: rejected; nothing was run",
                            "not_done")
        await tui.send(pilot, "/run python mark.py tres")
        await decide(tui, pilot, "interrupt")
        await outcome_shown(tui, pilot, "not run: python mark.py tres: undecided", "not_done")
        # refused before any box (a shell, by name) and after the approval (it cannot start)
        await tui.send(pilot, "/run bash -c true")
        await outcome_shown(tui, pilot, "refused: run: ", "not_done")
        monkeypatch.setattr(run, "_create_platform_compatible_process", cannot_start)
        await tui.send(pilot, "/run python mark.py cuatro")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "refused: run: start_failed:", "not_done")
        # uncertain: an error once the start was asked, and a run stopped by its timeout
        monkeypatch.setattr(run, "_create_platform_compatible_process", breaks)
        await tui.send(pilot, "/run python mark.py cinco")
        await decide(tui, pilot, "approve")
        line = await outcome_shown(tui, pilot, "uncertain: python mark.py cinco:", "uncertain")
        assert "check the folder" in line
        monkeypatch.setattr(run, "_create_platform_compatible_process", real_start)
        await tui.send(pilot, "/run --timeout 1 python sleep.py")
        await decide(tui, pilot, "approve")
        line = await outcome_shown(tui, pilot, "ran: python sleep.py: stopped at its timeout",
                                   "uncertain")
        assert "check the folder" in line
        # The line said before the start never reads "running" next to a refusal.
        assert "approved; running" not in tui.text()
        await tui.send(pilot, "/exit")
    assert _runs(work) == 1  # only `uno` wrote its mark: nothing else that writes one ran


# -- a command the model proposed (`workspace.run` in the agent's loop) -------------------------


RUN = {"id": "r", "server": "workspace", "tool": "run", "args": {"argv": ["python", "mark.py"]}}


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_model_run_is_on_the_screen(tmp_path, monkeypatch, size):
    from harness.workspace import run

    work = _work(tmp_path)
    provider = Held({"corre-a": plan_reply(RUN), "corre-b": plan_reply(RUN),
                     "corre-c": plan_reply(RUN)})
    tui = Tui(_data(tmp_path), provider, arm_s=0.0, environ=run_environ(PATH),
              mcp_config=lambda: NO_LIST)

    async def breaks(**_kwargs):
        raise RuntimeError("an error after the start was asked")

    async with tui.app.run_test(size=size) as pilot:
        await _workspace(tui, pilot, work)
        await tui.send(pilot, "corre-a")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "+ python mark.py — exit 0", "done",
                            waiting=provider.waiting)
        provider.release()
        await tui.ready(pilot)
        await tui.send(pilot, "corre-b")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not run: python mark.py: rejected", "not_done")
        monkeypatch.setattr(run, "_create_platform_compatible_process", breaks)
        await tui.send(pilot, "corre-c")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "uncertain: python mark.py:", "uncertain",
                            waiting=lambda: provider.waiting() or tui.terminal.waiting_for_line())
        provider.release()
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert _runs(work) == 1


# -- a write and an edit the model proposed -----------------------------------------------------


def _write(path: str) -> dict:
    return {"id": "w", "server": "workspace", "tool": "write",
            "args": {"path": path, "lines": [f"Linea {n} sintetica." for n in range(40)]}}


READ = {"id": "a", "server": "workspace", "tool": "read", "args": {"path": "src/app.py"}}
EDIT = {"id": "e", "server": "workspace", "tool": "edit",
        "args": {"path": "src/app.py", "old_lines": ['    return f"hello, {name}"'],
                 "new_lines": ['    return f"hola, {name}"']}}


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_write_is_on_the_screen(tmp_path, monkeypatch, size):
    from harness.workspace import write_flow
    from harness.workspace.codes import WorkspaceRefused
    from harness.workspace.write import WriteUncertain

    made = builder.build(tmp_path / "base")
    provider = Held({"escribe-a": plan_reply(_write("docs/a.md")),
                     "escribe-b": plan_reply(_write("docs/b.md")),
                     "escribe-c": plan_reply(_write("docs/c.md")),
                     "escribe-d": plan_reply(_write("docs/d.md")),
                     "lee-y-cambia": [plan_reply(READ), plan_reply(EDIT)]})
    tui = Tui(_data(tmp_path), provider, arm_s=0.0, environ={}, mcp_config=lambda: NO_LIST)
    real_apply = write_flow.apply_change

    def refused(*_args, **_kwargs):
        raise WorkspaceRefused("changed", "the file changed while the box was open")

    def unsure(*_args, **_kwargs):
        raise WriteUncertain("the file may or may not have changed")

    async with tui.app.run_test(size=size) as pilot:
        await _workspace(tui, pilot, made.root)
        await tui.send(pilot, "escribe-a")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "written: step 1 of 1 (w): workspace.write docs/a.md",
                            "done", waiting=provider.waiting)
        provider.release()
        await tui.ready(pilot)
        await tui.send(pilot, "escribe-b")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not written: step 1 of 1 (w): workspace.write "
                            "docs/b.md: rejected; nothing was written", "not_done")
        monkeypatch.setattr(write_flow, "apply_change", refused)
        await tui.send(pilot, "escribe-c")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "refused: step 1 of 1 (w): workspace.write docs/c.md: "
                            "changed:", "not_done",
                            waiting=lambda: provider.waiting() or tui.terminal.waiting_for_line())
        provider.release()
        await tui.ready(pilot)
        monkeypatch.setattr(write_flow, "apply_change", unsure)
        await tui.send(pilot, "escribe-d")
        await decide(tui, pilot, "approve")
        line = await outcome_shown(tui, pilot, "uncertain: step 1 of 1 (w): workspace.write "
                                   "docs/d.md:", "uncertain",
                                   waiting=lambda: provider.waiting()
                                   or tui.terminal.waiting_for_line())
        assert "check the file" in line
        provider.release()
        await tui.ready(pilot)
        monkeypatch.setattr(write_flow, "apply_change", real_apply)
        # an edit: the loop reads the file in its first turn and proposes the edit next
        await tui.send(pilot, "lee-y-cambia")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "written: step 1 of 1 (e): workspace.edit src/app.py",
                            "done", waiting=provider.waiting)
        provider.release()
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert (made.root / "docs" / "a.md").exists()
    assert not (made.root / "docs" / "b.md").exists()


# -- /undo ----------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_an_undo_is_on_the_screen(tmp_path, monkeypatch, size):
    """`/undo` puts back the last edit of the session; a session that only created files is
    refused before any box (it never deletes a file)."""
    from harness.workspace import undo_flow

    made = builder.build(tmp_path / "base")
    provider = Held({"pide-crear-x1": plan_reply(_write("docs/a.md")),
                     "pide-editar-x2": [plan_reply(READ), plan_reply(EDIT)]})
    tui = Tui(_data(tmp_path), provider, arm_s=0.0, environ={}, mcp_config=lambda: NO_LIST)

    def unsure(*_args, **_kwargs):
        raise RuntimeError("an error while writing")

    async def change(question: str) -> None:
        await tui.send(pilot, question)
        await decide(tui, pilot, "approve")
        await tui.until(pilot, provider.waiting)
        provider.release()
        await tui.ready(pilot)

    async with tui.app.run_test(size=size) as pilot:
        await _workspace(tui, pilot, made.root)
        await change("pide-crear-x1")
        await tui.send(pilot, "/undo")
        await outcome_shown(tui, pilot, "refused: undo: created_file:", "not_done")
        await change("pide-editar-x2")
        await tui.send(pilot, "/undo")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not undone: src/app.py: rejected; nothing was written",
                            "not_done")
        await tui.send(pilot, "/undo")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "undone: src/app.py, back to sha256", "done")
        await change("pide-editar-x2")
        monkeypatch.setattr(undo_flow, "apply_change", unsure)
        await tui.send(pilot, "/undo")
        await decide(tui, pilot, "approve")
        line = await outcome_shown(tui, pilot, "uncertain: undo of src/app.py:", "uncertain")
        assert "check the file" in line
        await tui.send(pilot, "/exit")


# -- /remember -------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_note_to_remember_is_on_the_screen(tmp_path, monkeypatch,
                                                                     vault, size):
    from harness import remember_flow
    from harness.memory.decisions import DecisionRefused
    from tests.unit.test_memory_remember_shell import ENV

    tui = Tui(_data(tmp_path), arm_s=0.0, vault=vault, environ=ENV,
              mcp_config=lambda: NO_LIST)

    def refused(*_args, **_kwargs):
        raise DecisionRefused("write_failed", "the vault refused the new file")

    def unsure(*_args, **_kwargs):
        raise RuntimeError("an error while writing")

    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, "/remember --project demo-alpha Prefiero notas breves uno")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "remembered: ", "done")
        await tui.send(pilot, "/remember --project demo-alpha Prefiero notas breves dos")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not remembered: ", "not_done")
        monkeypatch.setattr(remember_flow, "write_note", refused)
        await tui.send(pilot, "/remember --project demo-alpha Prefiero notas breves tres")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "refused: remember: write_failed:", "not_done")
        monkeypatch.setattr(remember_flow, "write_note", unsure)
        await tui.send(pilot, "/remember --project demo-alpha Prefiero notas breves cuatro")
        await decide(tui, pilot, "approve")
        line = await outcome_shown(tui, pilot, "uncertain: ", "uncertain")
        assert "check the vault" in line
        await tui.send(pilot, "/exit")


# -- a plan of MCP reads (/plan) ---------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_plan_is_on_the_screen(tmp_path, hang_guard, size):
    mcp = McpList(tmp_path / "mcp")
    tui = Tui(_data(tmp_path), scripted_mock(plan_reply(ALPHA, BETA)), arm_s=0.0,
              mcp_config=mcp.load, environ={"HARNESS_LOOP_PROVIDERS": "none"})
    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, f"/plan {QUESTION}")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, " completed: 2 of 2 step(s); the results are only on "
                            "this screen", "done")
        await tui.send(pilot, f"/plan {QUESTION}")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, " was rejected; nothing was run", "not_done")
        mcp.write("die")
        await tui.send(pilot, f"/plan {QUESTION}")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "error: plan ", "not_done")  # it failed: not done
        await tui.send(pilot, "/exit")


# -- a send of the agent's results -------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_send_is_on_the_screen(tmp_path, hang_guard, size):
    """Declined: the outcome says nothing was sent. Approved: what became of the send is the
    provider's reply, in its titled block, or the harness's error."""
    from tests.unit.test_shell_agent import AUTO, LoopMock
    from tests.unit.test_workspace_shell import turn

    made = builder.build(tmp_path / "base")
    mcp = McpList(tmp_path / "mcp", tools=AUTO)
    step = {"id": "w", "server": "workspace", "tool": "read", "args": {"path": "src/app.py"}}
    provider = LoopMock({turn(1): plan_reply(step, ALPHA), turn(2): FINAL_SEND},
                        synthetic=False)
    tui = Tui(_data(tmp_path), provider, arm_s=0.0, mcp_config=mcp.load,
              environ={"PATH": PATH, "HARNESS_LOOP_PROVIDERS": "mock"})
    async with tui.app.run_test(size=size) as pilot:
        await _workspace(tui, pilot, made.root)
        await tui.send(pilot, f"/agent {QUESTION}")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "the results were not approved to be sent (rejected); "
                            "nothing was sent and the loop stops", "not_done")
        await tui.send(pilot, f"/agent {QUESTION}")
        await decide(tui, pilot, "approve")
        await tui.until(pilot, lambda: FINAL_SEND in tui.text())
        await tui.ready(pilot)
        from tests.outcome_support import refreshed

        await refreshed(tui, pilot)
        assert on_reply(tui)
        await tui.send(pilot, "/exit")


FINAL_SEND = "Respuesta final sintetica del envio."


def on_reply(tui) -> bool:
    return squash(FINAL_SEND) in squash(pane(tui))


# -- a skill's step ----------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
async def test_every_outcome_of_a_skill_is_on_the_screen(tmp_path, monkeypatch, size):
    from tests.unit.test_shell_tui import SKILL_LINE, _skill_tui

    tui, effect = _skill_tui(tmp_path)

    def breaks(*_args, **_kwargs):
        raise RuntimeError("the effect broke after writing")

    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, SKILL_LINE)
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, " is completed", "done")
        assert squash("applied: efecto/salida.md") in squash(pane(tui))
        await tui.send(pilot, SKILL_LINE)
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, " is cancelled", "not_done")
        assert squash("the approval was rejected") in squash(pane(tui))
        await tui.send(pilot, SKILL_LINE)
        await decide(tui, pilot, "interrupt")
        await outcome_shown(tui, pilot, " is awaiting_approval", "not_done")
        monkeypatch.setattr(effect, "apply", breaks)
        await tui.send(pilot, "/new")
        await tui.ready(pilot)
        await tui.send(pilot, SKILL_LINE)
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, " is uncertain", "uncertain")
        assert squash("the effect may have been applied") in squash(pane(tui))
        await tui.send(pilot, "/exit")
    assert len(effect.written()) == 1


# -- a turn whose outcome was not done or uncertain stays open -----------------------------------


async def test_a_turn_with_an_outcome_not_done_never_folds_by_itself(tmp_path):
    """Two lines later, the turn of a rejected run is still open (older turns fold by
    themselves), and closed by hand its line says `not done`. Negative control: the turn of a
    run that was done folds by itself."""
    work = _work(tmp_path)
    tui = Tui(_data(tmp_path), arm_s=0.0, environ=run_environ(PATH), mcp_config=lambda: NO_LIST)
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await _workspace(tui, pilot, work)
        await tui.send(pilot, "/run python mark.py uno")
        await decide(tui, pilot, "approve")
        await outcome_shown(tui, pilot, "+ python mark.py uno —", "done")
        await tui.send(pilot, "/run python mark.py dos")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not run: python mark.py dos", "not_done")
        for line in ("/status", "/status", "/status"):
            await tui.send(pilot, line)
            await tui.ready(pilot)
        turns = {turn.line: turn for turn in tui.app.session_log.turns}
        done, rejected = turns["/run python mark.py uno"], turns["/run python mark.py dos"]
        assert done.closed and not rejected.closed
        rejected.set_closed(True, manual=True)
        assert "not done" in str(rejected.summary_line.render())
        await tui.send(pilot, "/exit")


# -- the pane goes to the outcome even when the person scrolled up -------------------------------


GATED = ("import pathlib, time\nwhile not pathlib.Path('go').exists():\n    time.sleep(0.01)\n"
         "print('gated')\n")


async def test_the_outcome_is_shown_when_the_person_scrolled_up_while_it_ran(tmp_path):
    """While the command runs the person scrolls up to read; the outcome still comes into view
    when it arrives (other new output would leave the pane where the person put it). The
    command waits for a file the test creates, so the scroll happens before its end."""
    work = _work(tmp_path)
    (work / "gated.py").write_text(GATED, encoding="utf-8", newline="\n")
    tui = Tui(_data(tmp_path), arm_s=0.0, environ=run_environ(PATH), mcp_config=lambda: NO_LIST)
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await _workspace(tui, pilot, work)
        for _ in range(3):
            await tui.send(pilot, "/help")
            await tui.ready(pilot)
        await tui.send(pilot, "/run python gated.py")
        await decide(tui, pilot, "approve")
        await tui.until(pilot, lambda: last_said(tui, "run: approved; starting") is not None)
        log = tui.app._log()
        log.scroll_home(animate=False)
        await pilot.pause()
        assert log.max_scroll_y > 0 and log.scroll_y < log.max_scroll_y - 1  # scrolled up
        (work / "go").write_text("", encoding="utf-8", newline="\n")
        await outcome_shown(tui, pilot, "+ python gated.py —", "done")
        await tui.send(pilot, "/exit")


# -- /copy holds the outcome as the harness said it ---------------------------------------------


async def test_copy_holds_the_outcome_as_said_without_the_words_of_its_state(tmp_path):
    """`/copy` (the newest block: no reply in this turn) is the outcome's rows, and `/copy all`
    holds them too: the same characters the plain terminal prints, without the badge."""
    from harness.shell.render import row_text
    from harness.shell.tui import OutcomeBlock

    work = _work(tmp_path)
    tui = Tui(_data(tmp_path), arm_s=0.0, environ=run_environ(PATH), mcp_config=lambda: NO_LIST)
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await _workspace(tui, pilot, work)
        await tui.send(pilot, "/run python mark.py dos")
        await decide(tui, pilot, "reject")
        await outcome_shown(tui, pilot, "not run: python mark.py dos", "not_done")
        block = list(tui.app.query(OutcomeBlock))[-1]
        text = "\n".join(row_text(row) for row in block.rows)
        assert text.startswith("not run: python mark.py dos: rejected")
        assert tui.app.shown_text("last") == text
        assert text in tui.app.shown_text("all")
        await tui.send(pilot, "/exit")
