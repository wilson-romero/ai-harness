"""usage-stats on the full screen: the loop's footer gains `· today N` and the side panel says
the day's count. Scripted Mock only; nothing leaves the machine."""

from __future__ import annotations

import pytest

from tests.mcp_support import hang_guard  # noqa: F401
from tests.plan_support import McpList
from tests.tui_support import SIZE, Tui
from tests.unit.test_shell_agent import LoopMock, turn

LOOP = {"HARNESS_LOOP_PROVIDERS": "mock"}


@pytest.fixture
def mcp(tmp_path, hang_guard) -> McpList:  # noqa: F811
    return McpList(tmp_path / "mcp")


async def test_the_footer_and_the_side_panel_say_today(tmp_path, mcp):
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, LoopMock({turn(1): "Hola, sin plan."}), environ=LOOP,
              mcp_config=mcp.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "hola")
        await tui.until(pilot, lambda: "completed (answer), 1 send(s)" in tui.side())
        await tui.ready(pilot)
        await tui.until(pilot, lambda: "today: 1 messages to mock, 1 questions" in tui.side())
        footer = [line for block in tui.blocks("harness") for line in block.split("\n")
                  if line.startswith("mock · 1 send")]
        assert footer and footer[0].endswith(" · today 1"), footer
        await tui.send(pilot, "/exit")
