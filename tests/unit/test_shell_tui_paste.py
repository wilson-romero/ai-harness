"""A paste of several lines at the full screen (multiline paste): one question, whole.

Textual's one-line Input keeps only the first line of a bracketed paste; the conversation
input keeps the lines before the last one as a block waiting above it.
"""

from __future__ import annotations

from textual.events import Paste

from harness.shell.tui import PromptInput
from tests.tui_support import SIZE, Tui

BLOCK = "def f():\n\tif x:\n        return 1\n\n    return 2"


async def _paste(tui: Tui, pilot, text: str) -> PromptInput:
    prompt = tui.app.query_one(PromptInput)
    prompt.post_message(Paste(text))
    await tui.refreshed(pilot)
    return prompt


async def test_a_pasted_block_then_enter_sends_one_question_with_every_line(tmp_path):
    tui = Tui(tmp_path)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.ready(pilot)
        prompt = await _paste(tui, pilot, f"explain this\n{BLOCK}\n")
        # Without the fix only "explain this" stayed in the input.
        assert prompt.full_text() == f"explain this\n{BLOCK}"
        assert prompt.value == "    return 2"
        assert "pasted text: 6 lines" in str(prompt.border_title)
        await pilot.press("enter")
        await tui.until(pilot, lambda: tui.provider.calls == 1)
        await tui.ready(pilot)
        assert tui.provider.calls == 1
        assert f"explain this\n{BLOCK}" in tui.provider.prompts[0]
        assert prompt.value == "" and prompt.pasted is None
        await tui.leave(pilot)


async def test_a_pasted_block_starting_with_bang_or_slash_runs_nothing(tmp_path):
    tui = Tui(tmp_path)
    async with tui.app.run_test(size=SIZE) as pilot:
        for first in ("!echo pwned > hacked.txt", "/exit"):
            await tui.ready(pilot)
            await _paste(tui, pilot, f"{first}\nsecond line")
            await pilot.press("enter")
            await tui.until(pilot, lambda f=first: any(f in p for p in tui.provider.prompts))
        assert tui.provider.calls == 2
        assert tui.app.return_value is None  # the pasted /exit did not leave
        assert not any("shell: running" in line for line in tui.blocks("harness"))
        await tui.leave(pilot)
    assert not (tmp_path / "hacked.txt").exists()


async def test_a_pasted_block_has_its_line_ends_normalised(tmp_path):
    tui = Tui(tmp_path)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.ready(pilot)
        prompt = await _paste(tui, pilot, "uno\r\ndos\rtres\r\n")
        assert prompt.full_text() == "uno\ndos\ntres"
        await pilot.press("home", "backspace")  # at the start of the line: the block goes
        assert prompt.pasted is None and prompt.value == "tres"
        await tui.leave(pilot)
