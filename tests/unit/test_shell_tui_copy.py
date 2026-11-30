"""Copying what the conversation shows (shell-tui D7, revised 2026-11-30): `/copy`, `/copy
all`, `/copy file` and a mouse selection released. The clipboard tools are fakes
(`tests/tui_support.FakeClipboard`); no test runs a real one.
"""

from __future__ import annotations

import base64
import os
import sys
import threading

import pytest
from textual import events
from textual.selection import Selection

from harness.shell import clipboard as clipboard_module
from harness.shell.clipboard import TOOLS, search_at_start
from harness.shell.commands import BY_NAME, help_text
from harness.shell.completion import CompletionData, suggest
from harness.shell.parser import Command, LineError, parse_line, parse_short
from harness.shell.tui import ForeignBlock
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.tui_support import SIZE, FakeClipboard, RealClipboard, Tui
from tests.workspace_support import builder

BY_TOOL = {tool.name: tool for tool in TOOLS}

SECRET = "clave-" + "sintetica-123"
# Built in pieces, as tests/unit/test_redaction.py does: no URL with a password in the source.
ANSWER = "## Resumen\nver https://" + "ana:" + SECRET + "@" + "example.invalid/x\n- uno"
SHOWN = "## Resumen\nver https://" + "[REDACTED:url-credentials]" + "@" + "example.invalid/x\n- uno"


def _copied(tui: Tui) -> list[str]:
    return [data.decode("utf-8") for _, data in tui.clipboard.taken]


def _said(tui: Tui) -> list[str]:
    return [line for block in tui.blocks("harness") for line in block.split("\n")
            if line.startswith("copy: ")]


def _osc52(written: list[str]) -> list[str]:
    found = []
    for data in written:
        start = data.find("\x1b]52;c;")
        if start >= 0:
            found.append(base64.b64decode(data[start + 7:data.index("\a", start)]).decode())
    return found


def test_the_command_is_in_the_one_table_and_in_help():
    assert parse_line("/copy") == Command("copy", ())
    assert parse_line("/copy all") == Command("copy", ("all",))
    assert parse_line("/copy file") == Command("copy", ("file",))
    assert BY_NAME["copy"].usage in help_text()
    assert parse_short("/cop all") == Command("copy", ("all",))
    assert parse_short("/con") == Command("context", ())
    with pytest.raises(LineError, match="more than one command"):
        parse_short("/c")  # /context and /copy both start so
    assert [item.insert for item in suggest("/copy ", CompletionData()).items] == \
        ["all", "file"]


async def test_copy_takes_the_newest_block_as_shown_redacted(tmp_path, monkeypatch):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    tui.provider.answer = ANSWER
    async with tui.app.run_test(size=SIZE) as pilot:
        written: list[str] = []
        monkeypatch.setattr(tui.app._driver, "write", lambda data: written.append(data))
        await tui.send(pilot, "pregunta uno")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        assert _copied(tui) == [SHOWN]
        assert SECRET not in _copied(tui)[0]
        assert _said(tui) == [f"copy: copied {len(SHOWN)} chars to the clipboard"]
        assert _osc52(written) == [SHOWN]  # the terminal's clipboard too, where it takes it
        await tui.send(pilot, "/exit")
    assert not (tmp_path / "copies").exists()


async def test_copy_all_takes_the_session_before_the_line(tmp_path):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"clip": 0}))
    tui.provider.answer = "respuesta sintética"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "pregunta uno")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.send(pilot, "/copy all")
        await tui.until(pilot, lambda: _said(tui))
        [(tool, data)] = tui.clipboard.taken
        text = data.decode("utf-16")
        assert tool == "clip"
        assert "> pregunta uno\n" in text and "respuesta sintética" in text
        assert "/copy" not in text  # the line that asked is not part of it
        await tui.send(pilot, "/exit")


async def test_copy_file_saves_under_the_data_directory_only(tmp_path):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    tui.provider.answer = "respuesta sintética"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "pregunta uno")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.send(pilot, "/copy file")
        await tui.until(pilot, lambda: _said(tui))
        session = str(tui.conversation._session_id)
        [saved] = list((tmp_path / "copies" / session).iterdir())
        text = saved.read_text(encoding="utf-8")
        assert _said(tui) == [f"copy: saved {len(text)} chars to {saved}"]
        assert "> pregunta uno\n" in text and "respuesta sintética" in text
        assert tui.clipboard.taken == []
        await tui.send(pilot, "/exit")


async def test_no_clipboard_tool_falls_back_to_a_file(tmp_path):
    tui = Tui(tmp_path)  # no tool found
    tui.provider.answer = "respuesta sintética"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "pregunta uno")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        [line] = _said(tui)
        assert line.startswith("copy: could not reach the clipboard: no clipboard tool")
        saved = next((tmp_path / "copies").rglob("copy-*.txt"))
        assert line.endswith(f"; saved to {saved}")
        assert saved.read_text(encoding="utf-8") == "respuesta sintética"
        await tui.send(pilot, "/exit")


async def test_a_mouse_selection_released_is_copied(tmp_path):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    tui.provider.answer = ANSWER
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "pregunta uno")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.ready(pilot)
        screen = tui.app.screen
        screen.post_message(events.TextSelected())  # a click: nothing selected
        await pilot.pause(0.2)
        assert tui.clipboard.taken == []
        block = tui.app.query_one(ForeignBlock)
        screen.selections = {block: Selection(None, None)}
        screen.post_message(events.TextSelected())
        await tui.until(pilot, lambda: tui.clipboard.taken)
        [text] = _copied(tui)
        assert "[REDACTED:url-credentials]" in text and SECRET not in text
        await tui.send(pilot, "/exit")


async def test_copy_in_plain_text_points_to_the_terminal(conn, data_dir):
    terminal = ScriptedTerminal(["hola", "/copy", "/exit"])
    conversation, _, provider = make_conversation(conn, data_dir, terminal)
    assert await conversation.run() == 0
    assert any(line.startswith("copy: in plain text") for line in terminal.shown)
    assert provider.calls == 1  # the question; /copy sends nothing
    assert not (data_dir / "copies").exists()


# -- independent review of #71: the LOW findings and Ctrl+C during a copy ---------------------


async def _one_reply(tui: Tui, pilot, answer: str = "respuesta sintética") -> None:
    tui.provider.answer = answer
    await tui.send(pilot, "pregunta uno")
    await tui.until(pilot, lambda: tui.blocks("foreign"))


async def test_copy_twice_copies_the_reply_both_times(tmp_path):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    async with tui.app.run_test(size=SIZE) as pilot:
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: len(_said(tui)) == 1)
        await tui.send(pilot, "/cop")  # a cut name, and its `running:` line, too
        await tui.until(pilot, lambda: len(_said(tui)) == 2)
        assert _copied(tui) == ["respuesta sintética", "respuesta sintética"]
        await tui.send(pilot, "/exit")


async def test_an_unexpected_failure_still_ends_with_one_line(tmp_path):
    clipboard = FakeClipboard({"pbcopy": 0})

    def boom() -> None:
        raise RuntimeError("inesperado")

    clipboard.before_run = boom
    tui = Tui(tmp_path, clipboard=clipboard)
    async with tui.app.run_test(size=SIZE) as pilot:
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        assert _said(tui) == ["copy: failed: RuntimeError"]
        assert tui.app.is_running
        await tui.send(pilot, "/exit")


async def test_a_long_text_skips_osc52_and_says_so(tmp_path, monkeypatch):
    from harness.shell import tui as tui_module
    monkeypatch.setattr(tui_module, "OSC52_MAX_CHARS", 5)
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    async with tui.app.run_test(size=SIZE) as pilot:
        written: list[str] = []
        monkeypatch.setattr(tui.app._driver, "write", lambda data: written.append(data))
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        assert _osc52(written) == []
        assert _said(tui)[0].endswith("(not sent to the terminal's clipboard: over 5 chars)")
        assert _copied(tui) == ["respuesta sintética"]
        await tui.send(pilot, "/exit")


async def test_copy_file_sends_nothing_to_the_terminal(tmp_path, monkeypatch):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    async with tui.app.run_test(size=SIZE) as pilot:
        written: list[str] = []
        monkeypatch.setattr(tui.app._driver, "write", lambda data: written.append(data))
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy file")
        await tui.until(pilot, lambda: _said(tui))
        assert _osc52(written) == [] and tui.clipboard.taken == []
        await tui.send(pilot, "/exit")


async def test_the_tool_runs_off_the_screen_thread_in_a_worker_that_cannot_end_the_app(
        tmp_path, monkeypatch):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    workers: list[dict] = []
    original = tui.app.run_worker

    def spy(work, *args, **kwargs):
        workers.append(kwargs)
        return original(work, *args, **kwargs)

    monkeypatch.setattr(tui.app, "run_worker", spy)
    async with tui.app.run_test(size=SIZE) as pilot:
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        screen_thread = threading.current_thread().name
        assert tui.clipboard.threads and screen_thread not in tui.clipboard.threads
        assert [w.get("exit_on_error") for w in workers if w.get("group") == "copy"] == [False]
        await tui.send(pilot, "/exit")


async def test_a_click_copies_nothing_and_says_nothing(tmp_path):
    tui = Tui(tmp_path, clipboard=FakeClipboard({"pbcopy": 0}))
    async with tui.app.run_test(size=SIZE) as pilot:
        await _one_reply(tui, pilot)
        await tui.ready(pilot)
        tui.app.screen.post_message(events.TextSelected())
        await pilot.pause(0.3)
        assert tui.clipboard.taken == [] and len(tui.app._notifications) == 0
        await tui.send(pilot, "/exit")


async def _with_work_folder(tui: Tui, pilot, root) -> None:
    await tui.send(pilot, f"/workspace {root}")
    await tui.until(pilot, lambda: str(root.resolve()) in tui.side().replace("\n", ""))


async def test_the_screen_tells_the_runner_to_refuse_the_work_folder(tmp_path):
    """Review of #71 at 768af4e, item 2: `_copy_out` passes the work folder of now."""
    built = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, clipboard=FakeClipboard({"pbcopy": 0}))
    async with tui.app.run_test(size=(140, 40)) as pilot:
        await _with_work_folder(tui, pilot, built.root)
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        assert tui.clipboard.refused == [(built.root.resolve(),)]
        await tui.send(pilot, "/exit")


@pytest.mark.skipif(os.name != "posix" or " " in sys.executable,
                    reason="needs a script started by its #! line")
async def test_a_tool_planted_in_the_work_folder_on_the_path_is_never_started(tmp_path):
    """Started elsewhere; the work folder (set with /workspace) has a planted `xclip` and is
    on the frozen PATH: the real runner refuses it, and the copy goes to the file."""
    built = builder.build(tmp_path / "base")
    planted_bin = built.root / "bin"
    planted_bin.mkdir()
    marker = tmp_path / "ran"
    planted = planted_bin / "xclip"
    planted.write_text(f"#!{sys.executable}\nopen({str(marker)!r}, 'w').write('ran')\n",
                       encoding="utf-8")
    planted.chmod(0o755)
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    search = search_at_start({"PATH": str(planted_bin)}, cwd=tmp_path / "elsewhere")
    tui = Tui(data_dir, clipboard=RealClipboard(search))
    async with tui.app.run_test(size=(140, 40)) as pilot:
        await _with_work_folder(tui, pilot, built.root)
        await _one_reply(tui, pilot)
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: _said(tui))
        assert not marker.exists()
        assert _said(tui)[0].startswith("copy: could not reach the clipboard: no clipboard tool")
        await tui.send(pilot, "/exit")
    # the control: the same planted program, the work folder not set, is started
    control = search_at_start({"PATH": str(planted_bin)}, cwd=tmp_path / "elsewhere")
    assert clipboard_module._run(BY_TOOL["xclip"], b"x", control, ()) == 0 and marker.exists()


async def test_ctrl_c_still_interrupts_while_a_copy_runs(tmp_path, monkeypatch):
    release = threading.Event()
    clipboard = FakeClipboard({"pbcopy": 0})
    clipboard.before_run = lambda: release.wait(10)
    tui = Tui(tmp_path, clipboard=clipboard)
    async with tui.app.run_test(size=SIZE) as pilot:
        await _one_reply(tui, pilot)
        interrupts: list[int] = []
        original = tui.terminal.interrupt
        monkeypatch.setattr(tui.terminal, "interrupt",
                            lambda: (interrupts.append(1), original())[1])
        await tui.send(pilot, "/copy")
        await tui.until(pilot, lambda: clipboard.threads)  # the copy is in its run
        await pilot.press("ctrl+c")
        await tui.until(pilot, lambda: interrupts)
        assert tui.app.is_running and _said(tui) == []
        release.set()
        await tui.until(pilot, lambda: _said(tui))
        await tui.send(pilot, "/exit")
