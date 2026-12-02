"""Independent review of #63, BLOQUEA-1: on the full screen, every approval box (a run, a
write, an edit, an undo, a plan, the send box, a note to remember) enables Approve only once
every row of it (its header, its content and its details) has been drawn on the screen at
least once, at any size; where its one scrolling region has too few rows it fails closed and
says why (`NO_ROOM`). Before: the header was a `Static` with a height cap and no scroll, cut
mid-`limits:` at 80x24, while Approve enabled once the content's end was shown.

The lines of each kind are those its real flow hands the screen (captured from a plain
conversation through `expect_approval`); the box is then drawn at each size. The oracle is
the screen itself: the rows drawn while the region is scrolled one row at a time hold every
line of the box. Synthetic folder and Mock, offline."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import pytest

from harness.mcp.config import LoadedConfig
from harness.shell.tui import NO_ROOM, ApprovalScreen, ProposalArea
from tests.mcp_support import hang_guard  # noqa: F401 - fixture
from tests.plan_support import ALPHA, BETA, QUESTION, McpList, plan_reply, scripted_mock
from tests.shell_support import CODE, ScriptedTerminal, make_conversation
from tests.tui_support import Tui
from tests.unit.test_shell_tui_buttons import _button, _text
from tests.unit.test_workspace_shell import Recording, turn
from tests.workspace_support import builder

PATH = str(Path(sys.executable).parent)
SIZES = [(80, 24), (100, 30), (120, 40)]
TINY = (40, 10)
FINAL = "Respuesta final sintetica."
MARK = "import pathlib\npathlib.Path('ran.txt').write_text('yes')\nprint('ran')\n"


class Capturing(ScriptedTerminal):
    """A plain terminal that keeps the pieces of each box the conversation hands it."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.boxes: list[tuple[list[str], list[str], list[str]]] = []

    def expect_approval(self, shown, header, content, details=()) -> None:
        self.boxes.append((list(header), list(content), list(details)))


def _capture(tmp_path: Path, lines, approvals, *, responses=None, provider=None,
             mcp_config=None, environ=None, **options):
    from harness.storage.database import open_database

    data_dir = tmp_path / "data"
    conn = open_database(data_dir)
    terminal = Capturing(list(lines), list(approvals))
    conversation, _, _ = make_conversation(
        conn, data_dir, terminal, provider or Recording(responses or {}),
        environ={"PATH": PATH, **(environ or {})},
        mcp_config=mcp_config or (lambda: LoadedConfig(None)), **options)
    asyncio.run(conversation.run())
    conn.close()
    assert terminal.boxes, terminal.text
    return terminal.boxes[-1]


def _folder(tmp_path: Path):
    made = builder.build(tmp_path / "base")
    (made.root / "mark.py").write_text(MARK, encoding="utf-8")
    tool = made.root / "tool.py"
    tool.write_text(f"#!{sys.executable}\n" + MARK, encoding="utf-8")
    tool.chmod(0o755)
    return made


RUN_STEP = {"id": "r", "server": "workspace", "tool": "run",
            "args": {"argv": ["./tool.py", "mark.py", "/etc/passwd"]}}
WRITE_STEP = {"id": "w", "server": "workspace", "tool": "write",
              "args": {"path": "docs/nueva.md",
                       "lines": [f"Linea {n} de la nota sintetica." for n in range(60)]}}
READ_STEP = {"id": "a", "server": "workspace", "tool": "read", "args": {"path": "src/app.py"}}
EDIT_STEP = {"id": "e", "server": "workspace", "tool": "edit",
             "args": {"path": "src/app.py", "old_lines": ['    return f"hello, {name}"'],
                      "new_lines": ['    return f"hola, {name}"']}}


def _kind_run(tmp_path, request):
    made = _folder(tmp_path)
    return _capture(tmp_path, [f"/workspace {made.root}", "corre"], [None],
                    responses={turn(1): plan_reply(RUN_STEP), turn(2): FINAL})


def _kind_write(tmp_path, request):
    made = _folder(tmp_path)
    return _capture(tmp_path, [f"/workspace {made.root}", "escribe"], [None],
                    responses={turn(1): plan_reply(WRITE_STEP), turn(2): FINAL})


def _kind_edit(tmp_path, request):
    made = _folder(tmp_path)
    return _capture(tmp_path, [f"/workspace {made.root}", "cambia"], [None],
                    responses={turn(1): plan_reply(READ_STEP), turn(2): plan_reply(EDIT_STEP),
                               turn(3): FINAL})


def _kind_undo(tmp_path, request):
    made = _folder(tmp_path)
    return _capture(tmp_path, [f"/workspace {made.root}", "escribe", "/undo"], [CODE, None],
                    responses={turn(1): plan_reply(WRITE_STEP), turn(2): FINAL})


def _kind_plan(tmp_path, request):
    mcp = McpList(tmp_path / "mcp")
    return _capture(tmp_path, [f"/plan {QUESTION}"], [None],
                    provider=scripted_mock(plan_reply(ALPHA, BETA)), mcp_config=mcp.load,
                    environ={"HARNESS_LOOP_PROVIDERS": "none"})


def _kind_send(tmp_path, request):
    from tests.unit.test_shell_agent import AUTO, LoopMock

    made = _folder(tmp_path)
    mcp = McpList(tmp_path / "mcp", tools=AUTO)
    provider = LoopMock({turn(1): plan_reply({**READ_STEP, "id": "w"}, ALPHA), turn(2): FINAL},
                        synthetic=False)
    return _capture(tmp_path, [f"/workspace {made.root}", f"/agent {QUESTION}"], [None],
                    provider=provider, mcp_config=mcp.load,
                    environ={"HARNESS_LOOP_PROVIDERS": "mock"})


def _kind_remember(tmp_path, request):
    from tests.unit.test_memory_remember_shell import BIG, ENV

    vault = request.getfixturevalue("vault")
    return _capture(tmp_path, [f"/remember --project demo-alpha {BIG}"], [None], vault=vault,
                    environ=ENV)


KINDS = {"run": _kind_run, "write": _kind_write, "edit": _kind_edit, "undo": _kind_undo,
         "plan": _kind_plan, "send": _kind_send, "remember": _kind_remember}
# The fields each kind's header must show (the review's list, where the kind has them).
FIELDS = {"run": ("warning:", "source:", "output:", "paths:", "files:", "inside:", "hash:"),
          "write": ("warning:", "source:", "hash:"), "edit": ("warning:", "source:", "hash:"),
          "undo": ("hash:",), "plan": ("hash",), "send": ("hash",), "remember": ("file:", "hash:")}


@pytest.fixture
def box_of(tmp_path, request, hang_guard):  # noqa: F811
    """The lines of one kind's box. The flow runs its own event loop, so in a thread of its own:
    the test's loop is already running."""
    from concurrent.futures import ThreadPoolExecutor

    def make(kind: str):
        if kind == "remember":
            request.getfixturevalue("vault")
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(KINDS[kind], tmp_path / kind, request).result()
    return make


_DRAWING = re.compile(r"[\s─-▟|]")


def _flat(text: str) -> str:
    return _DRAWING.sub("", text)


async def _open(tui, pilot, header, content, details) -> ApprovalScreen:
    box = ApprovalScreen(header, content, "a" * 64, "Approve or Reject.", details)
    tui.app.push_screen(box)
    await tui.until(pilot, lambda: box.is_mounted and box.shown)
    await tui.until(pilot, lambda: not _button(tui, "reject").disabled)  # armed
    await pilot.pause(0.05)
    return box


async def _close(tui, pilot) -> None:
    tui.app.pop_screen()
    await tui.ready(pilot)
    await tui.send(pilot, "/exit")


def _area_rows(tui, area) -> list[str]:
    rows = tui.screen().split("\n")
    region = area.region
    return [row[region.x:region.right] for row in rows[region.y:region.bottom]]


# How many reads, 0.02 s apart, a scrolled region may take to settle before the reader gives up.
SETTLE_TRIES = 50


async def _settled(pilot, area, rows_of, key=lambda reading: reading) -> tuple[int, list[str]]:
    """The region's offset and rows once two reads in a row agree. The offset changes at
    once with a scroll, but the composed screen only at the next refresh: on a slow machine
    one read could take the rows of the old composition at the new offset, and the next
    read, at the next offset, never rewrote the row it shifted out (Windows runs 14 and 15,
    F; reproduced by the independent review of #80)."""
    previous = None
    for _ in range(SETTLE_TRIES):
        await pilot.pause(0.02)
        current = (area.scroll_offset.y, rows_of(area))
        if previous is not None and key(current) == key(previous):
            return current
        previous = current
    raise AssertionError(f"the region never showed the same rows twice in {SETTLE_TRIES} reads")


async def _read_row_by_row(tui, pilot, box, rows_of=None, key=lambda reading: reading) -> str:
    """Scroll the region one row at a time from its top, keeping each drawn row at its place
    in the region: the whole region as it is drawn, in order (its height may change as the
    line under it does). `rows_of` reads the region's rows (a test simulates a stale one);
    `key`, what two reads must share to count as settled (a test's control changes it)."""
    rows_of = rows_of or (lambda area: _area_rows(tui, area))
    area = box.query_one(ProposalArea)
    drawn: dict[int, str] = {}
    y = 0
    while True:
        area.scroll_to(y=y, animate=False)
        top, rows = await _settled(pilot, area, rows_of, key)
        for n, row in enumerate(rows):
            drawn[top + n] = row
        if top >= area.max_scroll_y:
            break
        y = top + 1
    await pilot.pause(0.15)  # the box looks every 0.1 s
    return "\n".join(drawn[n] for n in sorted(drawn))


class StaleOnce:
    """The rows of the region, except that the first read after the offset moves returns
    the rows composed before it moved: what a slow machine can read (review of #80)."""

    def __init__(self, tui) -> None:
        self.tui, self.offset, self.rows, self.stale = tui, None, None, 0

    def __call__(self, area) -> list[str]:
        rows = _area_rows(self.tui, area)
        offset = area.scroll_offset.y
        moved = self.offset is not None and offset != self.offset
        result = self.rows if moved and self.rows is not None else rows
        self.stale += moved
        self.offset, self.rows = offset, rows
        return result


class _Offset:
    def __init__(self) -> None:
        self.y = 0


class SyntheticRegion:
    """A scrolling region with no screen and no clock: `lines` seen through `height` rows.
    The offset moves at once with a scroll; what each read after a move returns is the
    `script`, decided here and not by timing: "old" is the rows composed at the offset before
    the move, "torn" those rows with only the bottom one redrawn (a refresh half done); once
    the script is spent, the rows of now. The reads are counted (`stale`, how many were not
    the rows of now)."""

    def __init__(self, lines: list[str], height: int, script: tuple[str, ...]) -> None:
        self.lines, self.height, self.script = lines, height, script
        self.scroll_offset, self.max_scroll_y = _Offset(), len(lines) - height
        self.before, self.reads, self.stale = 0, len(script), 0

    def _rows(self, top: int) -> list[str]:
        return self.lines[top:top + self.height]

    def scroll_to(self, *, y: int, animate: bool) -> None:
        y = max(0, min(y, self.max_scroll_y))
        if y != self.scroll_offset.y:
            self.before, self.reads = self.scroll_offset.y, 0
            self.scroll_offset.y = y

    def query_one(self, kind) -> SyntheticRegion:  # it stands for the box and its region
        return self

    def __call__(self, area) -> list[str]:  # one read of the rows
        now = self._rows(self.scroll_offset.y)
        if self.reads >= len(self.script):
            return now
        step, self.reads = self.script[self.reads], self.reads + 1
        self.stale += 1
        old = self._rows(self.before)
        return old if step == "old" else [*old[:-1], now[-1]]


class InstantPilot:
    """A pause that lets nothing happen: the region's script alone decides each read."""

    async def pause(self, delay: float | None = None) -> None:
        await asyncio.sleep(0)


SYNTHETIC = [f"line {n:02d} of the box" for n in range(30)]


async def _read_once(tui, pilot, box, rows_of) -> str:
    """The reader as it was before #80: one read per scroll (the control)."""
    area = box.query_one(ProposalArea)
    drawn: dict[int, str] = {}
    y = 0
    while True:
        area.scroll_to(y=y, animate=False)
        await pilot.pause(0.02)
        top = area.scroll_offset.y
        for n, row in enumerate(rows_of(area)):
            drawn[top + n] = row
        if top >= area.max_scroll_y:
            break
        y = top + 1
    return "\n".join(drawn[n] for n in sorted(drawn))


async def _synthetic(reader, script: tuple[str, ...], **options) -> tuple[list[str], int]:
    region = SyntheticRegion(SYNTHETIC, 10, script)
    read = await reader(None, InstantPilot(), region, rows_of=region, **options)
    return read.split("\n"), region.stale


async def test_the_row_reader_survives_a_read_of_the_old_composition():
    """Review of #80, F: a read that takes the rows composed before the scroll lost a line in
    the one-read reader (the Windows signature); the settling reader keeps every line. Which
    read is stale is scripted, not left to the machine's timing (the control was flaky when
    it depended on the real repaint)."""
    # With no stale read, both readers read the region exactly: the loss below is the stale read.
    assert (await _synthetic(_read_once, ()))[0] == SYNTHETIC
    assert (await _synthetic(_read_row_by_row, ()))[0] == SYNTHETIC
    # The first read after each scroll is of the old composition: the one-read reader puts each
    # row one place down and never holds the last line (the control fails); the settling one
    # reads every line in its place.
    lost, stale = await _synthetic(_read_once, ("old",))
    assert stale == SyntheticRegion(SYNTHETIC, 10, ()).max_scroll_y
    assert SYNTHETIC[-1] not in lost and lost != SYNTHETIC
    drawn, stale = await _synthetic(_read_row_by_row, ("old",))
    assert stale > 0 and drawn == SYNTHETIC
    # R14: two stale reads that differ, the offset already new. Settling on the offset alone
    # keeps the second (the control fails); comparing the rows waits them out.
    lost, stale = await _synthetic(_read_row_by_row, ("old", "torn"),
                                   key=lambda reading: reading[0])
    assert stale > 0 and SYNTHETIC[-2] not in lost and lost != SYNTHETIC
    drawn, stale = await _synthetic(_read_row_by_row, ("old", "torn"))
    assert stale > 0 and drawn == SYNTHETIC


async def test_the_row_reader_keeps_every_line_of_the_real_screen_through_a_stale_read(
        tmp_path, box_of):
    """End to end on the real screen: with the first read after each scroll taken from the
    composition before it, the settling reader still holds every line of the box."""
    header, content, details = box_of("run")
    tui = Tui(tmp_path / "tui", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(80, 24)) as pilot:
        box = await _open(tui, pilot, header, content, details)
        assert box.query_one(ProposalArea).max_scroll_y > 0  # it scrolls: reads can go stale
        stale = StaleOnce(tui)
        drawn = _flat(await _read_row_by_row(tui, pilot, box, rows_of=stale))
        assert stale.stale > 0
        for line in [*header, *details, content[0], content[-1]]:
            assert _flat(line) in drawn, line
        await _close(tui, pilot)


@pytest.mark.parametrize("size", SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_approve_waits_until_every_line_of_the_box_was_drawn(tmp_path, box_of, kind,
                                                                   size):
    header, content, details = box_of(kind)
    for field in FIELDS[kind]:
        assert any(field in line for line in header + details), (kind, field, header)
    tui = Tui(tmp_path / "tui", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=size) as pilot:
        box = await _open(tui, pilot, header, content, details)
        area = box.query_one(ProposalArea)
        assert area.scrollable_content_region.height >= 3 and box.drawn_in_full()
        view = area.scrollable_content_region.height
        # Disabled while some row was never drawn (once all were, at any width, it stays read).
        assert _button(tui, "approve").disabled == (not box.seen_end)
        if box.rows_left() > 0 and not box.seen_end:
            assert _button(tui, "approve").disabled  # not every row was drawn yet
            if area.virtual_size.height > 2 * view:
                # Jumping to the end leaves rows in between never drawn: still disabled.
                await pilot.press("end")
                await pilot.pause(0.2)
                assert _button(tui, "approve").disabled and box.rows_left() > 0
        drawn = _flat(await _read_row_by_row(tui, pilot, box))
        await tui.until(pilot, lambda: not _button(tui, "approve").disabled)
        assert box.rows_left() == 0
        for line in [*header, *details, content[0], content[-1]]:
            assert _flat(line) in drawn, (kind, size, line)
        await _close(tui, pilot)


@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_a_tiny_window_fails_closed_and_says_why(tmp_path, box_of, kind):
    header, content, details = box_of(kind)
    tui = Tui(tmp_path / "tui", arm_s=0.05, mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=TINY) as pilot:
        box = await _open(tui, pilot, header, content, details)
        area = box.query_one(ProposalArea)
        for y in range(int(area.max_scroll_y) + 1):
            area.scroll_to(y=y, animate=False)
            await pilot.pause(0.02)
        await pilot.press("end")
        await pilot.pause(0.3)
        assert not box.drawn_in_full()
        assert _button(tui, "approve").disabled
        assert NO_ROOM in _text(tui, "approval-more")
        await _close(tui, pilot)
