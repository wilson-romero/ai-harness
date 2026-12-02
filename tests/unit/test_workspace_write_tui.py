"""The full-screen box of a file change with a long diff (workspace-write; coordinator's check
after the review of `1adfc1f`): the buttons arm only after the delay, and Approve stays
disabled while the last row of the diff is hidden. Synthetic folder in `tmp_path`, scripted
Mock; nothing real is read or written."""

from __future__ import annotations

import pytest

from harness.mcp.config import LoadedConfig
from tests.plan_support import plan_reply
from tests.tui_support import SIZE, Tui
from tests.unit.test_shell_tui_buttons import _box, _button, _enabled, _text
from tests.unit.test_workspace_shell import Recording
from tests.workspace_support import builder

ASK = "crea una nota larga"
LINES = [f"linea {n} de una nota sintetica" for n in range(150)]
WRITE = {"id": "w", "server": "workspace", "tool": "write",
         "args": {"path": "docs/larga.md", "lines": LINES}}


# It must see the box still arming within its first 0.4 s; a loaded macOS runner (CI,
# 2026-12-02) took longer than that to get from the box to the check.
@pytest.mark.serial
async def test_a_long_diff_arms_late_and_approves_only_once_its_end_is_shown(tmp_path):
    built = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({ASK: plan_reply(WRITE)}), arm_s=0.4, environ={},
              mcp_config=lambda: LoadedConfig(None))
    target = built.root / "docs" / "larga.md"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, f"/workspace {built.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, ASK)
        await tui.approval_box(pilot)
        assert _button(tui, "approve").disabled and _button(tui, "reject").disabled  # arming
        await _enabled(tui, pilot, "reject")  # armed
        await pilot.pause(0.2)
        assert _button(tui, "approve").disabled  # the end of the diff is not on the screen
        assert "line(s) of the box not shown yet" in _text(tui, "approval-more")
        await pilot.click("#approve")
        await pilot.pause(0.1)
        assert not _box(tui).pressed and not target.exists()
        await pilot.press("pagedown")
        await pilot.pause(0.1)
        assert _button(tui, "approve").disabled
        await tui.read_box(pilot)  # every row of the box, page by page (review of #63)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.exists())
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert target.read_text(encoding="utf-8") == "\n".join(LINES) + "\n"
