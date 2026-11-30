"""Copying what the conversation shows (shell-tui D7, revised 2026-11-30): `/copy`, `/copy
all`, `/copy file` and a mouse selection released. The clipboard tools are fakes
(`tests/tui_support.FakeClipboard`); no test runs a real one.
"""

from __future__ import annotations

import base64

import pytest
from textual import events
from textual.selection import Selection

from harness.shell.commands import BY_NAME, help_text
from harness.shell.completion import CompletionData, suggest
from harness.shell.parser import Command, LineError, parse_line, parse_short
from harness.shell.tui import ForeignBlock
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.tui_support import SIZE, FakeClipboard, Tui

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
