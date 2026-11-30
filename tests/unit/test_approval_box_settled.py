"""Third independent review of #63, BAJA-1: a row of the approval box counts as seen only when
it was drawn on a settled layout. The line under the region used to start empty and grow to
two rows, so the first frame drew one or two rows that the settled screen never showed, and a
jump past the rest enabled Approve. Also the resizes the reviewer found untested: what counts
as seen is exactly what some settled layout showed."""

from __future__ import annotations

from harness.mcp.config import LoadedConfig
from harness.shell.tui import ApprovalScreen, ProposalArea, SeenRows
from tests.tui_support import Tui
from tests.unit.test_approval_box_seen import _close, _open
from tests.unit.test_shell_tui_buttons import _button

HEADER = ["Approval requested", *(f"  line {n:02d}: synthetic header row" for n in range(1, 40))]
CONTENT = [f"| content row {n}" for n in range(6)]
DETAILS = ["  hash:     " + "a" * 64, "  expires:  2026-11-29T00:00:00+00:00 (UTC)"]


def _seen(box: ApprovalScreen) -> set[int]:
    """The rows of the region (in its scrolled coordinates) that count as seen."""
    seen: set[int] = set()
    for part in box.query(SeenRows):
        if part.display:
            seen |= {part.virtual_region.y + row for row in part.seen_rows}
    return seen


def _visible(box: ApprovalScreen) -> set[int]:
    """The rows of the three parts the settled screen shows now."""
    area = box.query_one(ProposalArea)
    top = area.scroll_offset.y
    window = set(range(top, top + area.scrollable_content_region.height))
    rows: set[int] = set()
    for part in box.query(SeenRows):
        if part.display:
            rows |= set(range(part.virtual_region.y, part.virtual_region.y + part.size.height))
    return rows & window


async def _settle(pilot, box: ApprovalScreen) -> None:
    for _ in range(6):  # a few looks of `_watch_scroll` (every 0.1 s)
        await pilot.pause(0.1)
    assert box.layout_settled()


async def test_a_jump_that_skips_rows_does_not_count_them(tmp_path):
    """The reviewer's case: 80x24, 40 header rows; the settled screen shows rows 0-12, the
    first frame also drew row 13. A jump to 14 and then to the end skips row 13: Approve stays
    disabled. Reading on enables it (negative control)."""
    tui = Tui(tmp_path / "datos", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(80, 24)) as pilot:
        box = await _open(tui, pilot, HEADER, CONTENT, DETAILS)
        await _settle(pilot, box)
        area = box.query_one(ProposalArea)
        shown = _visible(box)
        assert _seen(box) == shown  # exactly what the settled screen shows, nothing of a flash
        gap = max(shown) + 1
        area.scroll_to(y=gap + 1, animate=False)
        await _settle(pilot, box)
        area.scroll_end(animate=False)
        await _settle(pilot, box)
        assert gap not in _seen(box)
        assert box.rows_left() > 0 and _button(tui, "approve").disabled
        await tui.read_box(pilot)
        await tui.until(pilot, lambda: not _button(tui, "approve").disabled)
        await _close(tui, pilot)


async def _resizes(tmp_path, sizes) -> None:
    tui = Tui(tmp_path / "datos", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=sizes[0]) as pilot:
        box = await _open(tui, pilot, HEADER, CONTENT, DETAILS)
        await _settle(pilot, box)
        union = _visible(box)
        assert _seen(box) == union
        for size in sizes[1:]:
            await pilot.resize_terminal(*size)
            await _settle(pilot, box)
            union |= _visible(box)
            # What counts is what some settled layout showed: no more (a flash), no less.
            assert _seen(box) == union, size
            assert _button(tui, "approve").disabled == (not box.seen_end)
        await _close(tui, pilot)


async def test_a_window_that_grows_counts_the_rows_it_then_shows(tmp_path):
    await _resizes(tmp_path, [(80, 20), (80, 40)])


async def test_a_window_that_shrinks_keeps_what_it_showed(tmp_path):
    await _resizes(tmp_path, [(80, 40), (80, 20)])


async def test_a_window_that_shrinks_then_grows_counts_each_settled_screen(tmp_path):
    await _resizes(tmp_path, [(80, 30), (80, 16), (80, 44)])


async def test_the_region_has_its_rows_from_the_first_frame(tmp_path):
    """The line under the region starts with the text it keeps (the count of rows left): the
    first frame already lays the region out as it stays, so no row is drawn where the settled
    screen does not show it."""
    tui = Tui(tmp_path / "datos", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(80, 24)) as pilot:
        heights: list[int] = []

        class FirstFrame(ApprovalScreen):
            def _shown(self) -> None:  # right after the first frame is painted
                heights.append(self.query_one(ProposalArea).scrollable_content_region.height)
                super()._shown()

        box = FirstFrame(HEADER, CONTENT, "a" * 64, "Approve or Reject.", DETAILS)
        tui.app.push_screen(box)
        await tui.until(pilot, lambda: box.is_mounted and box.shown)
        area = box.query_one(ProposalArea)
        await _settle(pilot, box)
        first = heights[0]
        assert area.scrollable_content_region.height == first
        await _close(tui, pilot)
