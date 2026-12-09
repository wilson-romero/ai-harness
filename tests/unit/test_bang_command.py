"""`!COMMAND` in the conversation (bang command): typed by the person, run at once with their
shell in the work folder, no box; its output shown with its exit code and duration, capped and
redacted as `/run`'s, and sent with the next question only. Synthetic folder in `tmp_path`, the
counting Mock, offline."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from harness.mcp.config import LoadedConfig
from harness.workspace import bang
from tests.credential_table import HEX48
from tests.plan_support import rows
from tests.shell_support import CountingProvider, ScriptedTerminal, make_conversation
from tests.workspace_support import run_environ

PYTHON_DIR = str(Path(sys.executable).parent)


@pytest.fixture
def work(tmp_path):
    base = tmp_path / "work"
    base.mkdir()
    return base


def converse(conn, data_dir, work, lines, *, provider=None):
    import os

    path = os.pathsep.join([PYTHON_DIR, *os.environ.get("PATH", "").split(os.pathsep)])
    # Plain chat (the loop off): the prompt the Mock receives is exactly what was sent.
    environ = run_environ(path, HARNESS_LOOP_PROVIDERS="",
                          **({"SHELL": "/bin/sh"} if os.name != "nt" else {}))
    terminal = ScriptedTerminal([f"/workspace {work}", *lines], [])
    provider = provider or CountingProvider()
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ=environ,
                                           mcp_config=lambda: LoadedConfig(None))
    asyncio.run(conversation.run())
    return terminal, provider


def test_echo_shows_output_and_exit_zero_and_sends_nothing(conn, data_dir, work):
    terminal, provider = converse(conn, data_dir, work, ["!echo hola"])
    assert any("hola" in line for line in terminal.foreign())
    assert "ran !echo hola: exit 0 in " in terminal.text
    assert "goes to the provider with your next question" in terminal.text
    assert "approval requested" not in terminal.text.casefold()
    assert provider.calls == 0
    assert rows(conn, "SELECT state, code, source, approval, exit_code FROM workspace_runs") == [
        ("completed", "ok", "person", "granted", 0)]


def test_a_failing_command_shows_its_exit_code(conn, data_dir, work):
    terminal, _ = converse(conn, data_dir, work, ["!exit 3"])
    assert "ran !exit 3: exit 3 in " in terminal.text


def test_the_next_question_carries_the_output_once(conn, data_dir, work):
    _, provider = converse(conn, data_dir, work,
                           ["!echo marca-unica", "primera pregunta", "segunda pregunta"])
    first, second = provider.prompts
    assert first.count("$ echo marca-unica") == 1 and first.count("| marca-unica") == 1
    assert "marca-unica" not in second


def test_send_off_after_the_run_still_holds_the_output_back(conn, data_dir, work):
    provider = CountingProvider(synthetic=False)
    terminal, _ = converse(conn, data_dir, work,
                           ["!echo marca-retenida", "/workspace send off", "pregunta"],
                           provider=provider)
    assert "marca-retenida" not in provider.prompts[0]
    assert "not attached: the output of 1 ! command(s)" in terminal.text


def test_a_reply_that_starts_with_a_bang_runs_nothing(conn, data_dir, work):
    provider = CountingProvider(answer="!python -c \"open('hecho.txt','w')\"")
    terminal, _ = converse(conn, data_dir, work, ["pregunta"], provider=provider)
    assert not (work / "hecho.txt").exists()
    assert rows(conn, "SELECT count(*) FROM workspace_runs") == [(0,)]


def test_an_empty_bang_shows_the_usage(conn, data_dir, work):
    terminal, _ = converse(conn, data_dir, work, ["!", "!   "])
    assert terminal.text.count(bang.USAGE) == 2
    assert rows(conn, "SELECT count(*) FROM workspace_runs") == [(0,)]


def test_output_over_the_cap_is_cut_with_its_notice(conn, data_dir, work):
    terminal, _ = converse(conn, data_dir, work,
                           ['!python -c "for i in range(5000): print(i)"', "pregunta"])
    assert "lines not shown" in terminal.text
    assert "| 4999" in terminal.text and "| 2500" not in terminal.text


def test_a_credential_in_the_output_is_withheld_from_the_prompt(conn, data_dir, work):
    terminal, provider = converse(conn, data_dir, work, [f"!echo {HEX48}", "pregunta"])
    assert "look like credentials will not be sent" in terminal.text
    assert HEX48 not in provider.prompts[0] and "withheld" in provider.prompts[0]


async def test_the_full_screen_runs_a_bang_line(tmp_path, work):
    from tests.tui_support import Tui
    from tests.unit.test_workspace_shell import Recording

    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({}), arm_s=0.2, environ=run_environ(PYTHON_DIR),
              mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(100, 30)) as pilot:
        await tui.send(pilot, f"/workspace {work}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, "!echo pantalla")
        await tui.until(pilot, lambda: "exit 0 in" in tui.text())
        assert "| pantalla" in tui.text()
        await tui.send(pilot, "/exit")


def _program(folder: Path, name: str) -> Path:
    folder.mkdir(exist_ok=True)
    found = folder / name
    found.write_text("", encoding="utf-8")
    found.chmod(0o755)
    return found


def test_the_shell_is_chosen_by_the_environment_not_the_platform(tmp_path):
    """No spawning: fake programs in `tmp_path` and a synthetic environment."""
    posix_shell = _program(tmp_path / "posix", "fake-shell")
    windows = tmp_path / "windows"
    powershell = _program(windows, "powershell.EXE")
    cmd = _program(windows, "cmd.EXE")
    only_cmd = tmp_path / "only-cmd"
    cmd_only = _program(only_cmd, "cmd.EXE")
    comspec = str(cmd)

    assert bang.shell_argv("ls", {"PATH": str(windows), "SHELL": str(posix_shell)}) == (
        str(posix_shell), "-c", "ls")
    # Windows-style even where a terminal also sets SHELL: PowerShell wins.
    assert bang.shell_argv("dir", {"PATH": str(windows), "PATHEXT": ".EXE", "COMSPEC": comspec,
                                   "SHELL": str(posix_shell)}) == (
        str(powershell), "-NoProfile", "-Command", bang.POWERSHELL_UTF8 + "dir")
    assert bang.shell_argv("dir", {"PATH": str(only_cmd), "PATHEXT": ".EXE",
                                   "COMSPEC": comspec}) == (str(cmd_only), "/c", "dir")
    assert bang.shell_argv("dir", {"PATH": str(tmp_path / "posix"), "COMSPEC": comspec}) == (
        comspec, "/c", "dir")


@pytest.mark.parametrize(("typed", "command", "changed"), [
    ("\ufeffpython -m pip", "python -m pip", 1),
    (" \u00a0uv tool install pytest", "uv tool install pytest", 1),
    ("py\u200bthon --version", "python --version", 1),
    ("\u200epython\u202f-V", "python -V", 2),
    ('python -c "print(1)"', 'python -c "print(1)"', 0),
])
def test_a_pasted_command_loses_its_invisible_characters(typed, command, changed):
    assert bang.clean_command(typed) == (command, changed)


def test_the_cleaning_is_said_only_when_something_changed(conn, data_dir, work):
    terminal, _ = converse(conn, data_dir, work, ["!\u200becho limpio", "!echo normal"])
    assert terminal.text.count("invisible character(s)") == 1
    assert "ran !echo limpio: exit 0 in " in terminal.text
