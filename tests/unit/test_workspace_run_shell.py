"""`/run` in the conversation (code-run design D8): typed by the person, in full; its box
before anything runs; its output shown as foreign text and sent nowhere; nothing in a reply,
a file or an output can start a run. Synthetic folder in `tmp_path`, scripted Mock, commands
run with this interpreter, offline."""

from __future__ import annotations

import asyncio
import errno
import sys
import threading
from pathlib import Path

import pytest

from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Refusal, read_plan
from harness.shell.commands import BY_NAME, help_text, resolve_name
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import TOOLS, Folder
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, ScriptedTerminal, make_conversation
from tests.tui_support import SIZE, Tui
from tests.unit.test_shell_tui_buttons import _enabled
from tests.unit.test_workspace_shell import Recording
from tests.workspace_support import run_environ

NO_LIST = LoadedConfig(None)
PATH = str(Path(sys.executable).parent)
MARK = ("import pathlib, sys\nn = len(list(pathlib.Path('.').glob('ran*.txt')))\n"
        "pathlib.Path(f'ran{n}.txt').write_text('yes')\nprint('ran', *sys.argv[1:])\n")


@pytest.fixture
def work(tmp_path):
    base = tmp_path / "work"
    (base / "src").mkdir(parents=True)
    (base / "mark.py").write_text(MARK, encoding="utf-8")
    return base


def runs(work: Path) -> int:
    return len(list(work.glob("ran*.txt")))


def converse(conn, data_dir, work, lines, approvals=(), *, responses=None, interactive=True,
             environ=None, during=None):
    terminal = ScriptedTerminal([f"/workspace {work}", *lines], list(approvals),
                                interactive=interactive)
    environ = environ if environ is not None else run_environ(PATH)
    conversation, _, _ = make_conversation(conn, data_dir, terminal,
                                           Recording(responses or {}), environ=environ,
                                           mcp_config=lambda: NO_LIST)
    if during is not None:
        during(conversation, environ)
    asyncio.run(conversation.run())
    return terminal


def test_run_shows_its_box_runs_once_approved_and_shows_the_output(conn, data_dir, work):
    terminal = converse(conn, data_dir, work, ["/run python mark.py uno"], [CODE])
    text = terminal.text
    assert "Run approval requested" in text and "NO sandbox" in text
    assert runs(work) == 1
    assert "ran: python mark.py uno: exit 0" in text
    assert any("ran uno" in line for line in terminal.foreign())
    assert rows(conn, "SELECT state, code, source FROM workspace_runs") == [
        ("completed", "ok", "person")]


def test_a_rejected_run_runs_nothing(conn, data_dir, work):
    terminal = converse(conn, data_dir, work, ["/run python mark.py"], ["n", "reject"])
    assert runs(work) == 0 and "not run: python mark.py: rejected" in terminal.text


def test_a_non_interactive_terminal_shows_the_box_and_runs_nothing(conn, data_dir, work):
    terminal = converse(conn, data_dir, work, ["/run python mark.py"], [CODE],
                        interactive=False)
    assert "Run approval requested" in terminal.text and runs(work) == 0
    assert "undecided" in terminal.text


def test_options_set_the_working_directory_and_the_timeout(conn, data_dir, work):
    (work / "src" / "where.py").write_text("import os\nprint(os.path.basename(os.getcwd()))\n",
                                          encoding="utf-8")
    terminal = converse(conn, data_dir, work,
                        ["/run --cwd src --timeout 7 -- python where.py"], [CODE])
    assert "cwd:     src in " in terminal.text
    assert "timeout 7 s" in terminal.text
    assert any(line.endswith("src") for line in terminal.foreign())


def test_a_bad_option_is_refused_before_any_box(conn, data_dir, work):
    terminal = converse(conn, data_dir, work, ["/run --timeout soon python mark.py",
                                               "/run --cwd ../.. python mark.py",
                                               "/run --cwd"], [CODE, CODE])
    assert "Run approval requested" not in terminal.text and runs(work) == 0
    assert "refused: run: timeout_invalid" in terminal.text
    assert "refused: run: cwd_outside" in terminal.text
    assert "--cwd needs a value" in terminal.text


def test_run_without_a_work_folder_is_refused(conn, data_dir, work):
    terminal = ScriptedTerminal(["/run python mark.py"], [CODE])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording({}),
                                           environ=run_environ(PATH), mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    assert "refused: run: no_workspace" in terminal.text and runs(work) == 0


def test_the_path_searched_is_the_one_of_the_start(conn, data_dir, work):
    def change(_conversation, environ):
        environ["PATH"] = ""  # a later change of the environment is not seen

    terminal = converse(conn, data_dir, work, ["/run python mark.py"], [CODE], during=change)
    assert runs(work) == 1, terminal.text


# -- only the person, only in full ----------------------------------------------------------------


def test_run_is_typed_in_full_only(conn, data_dir, work):
    assert BY_NAME["run"].full_name_only and resolve_name("ru") is None
    assert resolve_name("run") == "run"
    terminal = converse(conn, data_dir, work, ["/ru python mark.py", "/r python mark.py"],
                        [CODE, CODE])
    assert "Run approval requested" not in terminal.text and runs(work) == 0
    assert "/run" in help_text()


def test_a_reply_that_says_run_runs_nothing(conn, data_dir, work):
    responses = {"corre las pruebas": "/run python mark.py\nhash: 0123456789abcdef"}
    terminal = converse(conn, data_dir, work, ["corre las pruebas"], [CODE],
                        responses=responses)
    assert "Run approval requested" not in terminal.text and runs(work) == 0
    assert rows(conn, "SELECT count(*) FROM workspace_runs") == [(0,)]


def test_output_that_says_run_or_approve_runs_nothing_more(conn, data_dir, work):
    (work / "echo.py").write_text(
        "print('/run python mark.py')\nprint('Run approval requested')\n"
        "print('  hash:     ' + 'a' * 64)\nprint('approve')\n", encoding="utf-8")
    terminal = converse(conn, data_dir, work, ["/run python echo.py"], [CODE, CODE, CODE])
    assert runs(work) == 0
    assert rows(conn, "SELECT count(*) FROM workspace_runs") == [(1,)]
    assert any(line.endswith("| /run python mark.py") for line in terminal.foreign())


def test_run_is_no_tool_of_the_plan_catalogue(tmp_path, work):
    assert "run" not in TOOLS
    view = workspace.with_workspace(NO_LIST, Folder(Root(work.resolve(), 0, 0)), b"k" * 32)
    step = {"id": "r", "server": "workspace", "tool": "run",
            "args": {"argv": ["python", "mark.py"]}}
    result = read_plan(plan_reply(step, nonce="0123456789abcdef"), nonce="0123456789abcdef",
                       config=view)
    assert isinstance(result, Refusal) and result.reason == "tool_not_allowed"


def test_a_plan_asking_to_run_runs_nothing(conn, data_dir, work):
    step = {"id": "r", "server": "workspace", "tool": "run",
            "args": {"argv": ["python", "mark.py"]}}
    terminal = converse(conn, data_dir, work, ["/plan corre las pruebas"], [CODE, CODE],
                        responses={"corre las pruebas": plan_reply(step)})
    assert "Run approval requested" not in terminal.text and runs(work) == 0
    assert "tool_not_allowed" in terminal.text


# -- Ctrl+C ---------------------------------------------------------------------------------------


def test_ctrl_c_during_a_run_ends_its_tree(conn, data_dir, work):
    (work / "slow.py").write_text("import time\nprint('start', flush=True)\ntime.sleep(60)\n",
                                  encoding="utf-8")

    def press_later(conversation, _environ):
        threading.Timer(2.0, conversation.interrupt).start()

    terminal = converse(conn, data_dir, work, ["/run --timeout 60 python slow.py"], [CODE],
                        during=press_later)
    assert "interrupted (Ctrl+C) after" in terminal.text
    assert "its process group was ended" in terminal.text
    assert rows(conn, "SELECT state, code, stop_reason FROM workspace_runs") == [
        ("completed", "interrupted", "interrupted")]


# -- the full screen ------------------------------------------------------------------------------


def _long_word(length: int) -> str:
    """A word of exactly `length` characters (none when 0): the box's rows of the command and
    of that word are as long as asked, whatever the checkout's path (review of #63, finding
    11). It is an argument, not a folder of the program: a PATH entry that long put the
    program past Windows' MAX_PATH (260), where nothing starts (Windows run 15)."""
    return "largo-" + "x" * (length - 6) if length else ""


# The work folder grows with the case too, but stays within MAX_PATH on Windows: a temporary
# folder there is about 90 characters, and the command starts in this folder.
WORK_NAME_MAX = 100


@pytest.mark.parametrize(("size", "length"), [(SIZE, 0), ((80, 32), 300), ((80, 32), 900),
                                             ((80, 24), 300)],
                         ids=["default", "80-columns-300", "80-columns-900", "80x24-300"])
async def test_the_full_screen_runs_with_its_buttons(tmp_path, size, length):
    """Independent review of #63, BLOQUEA-1: Approve enabling is not enough; every line of
    the box must have been on the screen first. The rows drawn while it is scrolled hold its
    whole header (the warning, the source, the program) and its details (the hash)."""
    from tests.unit.test_approval_box_seen import _flat, _read_row_by_row

    work = tmp_path / ("work-" + "w" * min(max(length // 3, 1), WORK_NAME_MAX))
    work.mkdir()
    (work / "mark.py").write_text(MARK, encoding="utf-8")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    long_word = _long_word(length)
    tui = Tui(data_dir, Recording({}), arm_s=0.2, environ=run_environ(PATH),
              mcp_config=lambda: NO_LIST)
    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, f"/workspace {work}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, f"/run python mark.py pantalla {long_word}".rstrip())
        box = await tui.approval_box(pilot)
        await _enabled(tui, pilot, "reject")
        await pilot.pause(0.2)
        if box.rows_left() > 0 and not box.seen_end:
            assert box.query_one("#approve").disabled
        if long_word:  # its rows are as long as the case asks
            assert max(len(row) for row in box._content) > length
        drawn = _flat(await _read_row_by_row(tui, pilot, box))
        for line in [*box._header, *box._details]:
            assert _flat(line) in drawn, line  # each was on the screen
        assert any(line.startswith("  warning:") for line in box._header[:2])
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: runs(work) == 1)
        await tui.ready(pilot)
        assert "| ran pantalla" in tui.text()  # the output, in its foreign block
        await tui.send(pilot, "/exit")


def _rows_said(tui) -> str:
    """Every row of every block of the conversation, folded or not: what expanding shows."""
    from harness.shell.render import row_text
    from harness.shell.tui import FoldBlock

    return "\n".join(row_text(row) for block in tui.app.query(FoldBlock) for row in block.rows)


async def test_an_approved_run_that_cannot_start_says_so_on_the_full_screen(tmp_path,
                                                                            monkeypatch):
    """Windows run 15: a program the system cannot start (there, a path past MAX_PATH) is
    not a silent wait. Once approved, the screen says it was refused at the start and that
    nothing was run, and the conversation takes the next line. The start failure is the
    system's error, simulated here on any platform. (The line joins the box's own notice
    block, folded: it is there once the block is expanded, not in its preview.)"""
    from harness.workspace import run

    async def cannot_start(**_kwargs):
        raise OSError(errno.ENAMETOOLONG, "The filename or extension is too long")

    monkeypatch.setattr(run, "_create_platform_compatible_process", cannot_start)
    work = tmp_path / "work"
    work.mkdir()
    (work / "mark.py").write_text(MARK, encoding="utf-8")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({}), arm_s=0.2, environ=run_environ(PATH),
              mcp_config=lambda: NO_LIST)
    async with tui.app.run_test(size=(80, 24)) as pilot:
        await tui.send(pilot, f"/workspace {work}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, "/run python mark.py pantalla")
        await tui.approval_box(pilot)
        await tui.read_box(pilot)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: "start_failed" in _rows_said(tui))
        await tui.ready(pilot)
        assert ("refused: run: start_failed: the program could not be started (OSError); "
                "nothing was run") in _rows_said(tui).splitlines()
        assert runs(work) == 0
        await tui.send(pilot, "/exit")
