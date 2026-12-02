"""Reading what the full screen shows of an approval's outcome (outcome-always-visible).

The oracle is the composed screen (`Tui.screen`'s strips), cut to the conversation pane: the
side panel and the input are not part of it. A line wraps over several screen rows, so a line
is looked for with its whitespace removed on both sides. What the harness said is read from
the rows of every block (folded or not): the line a test then looks for on the screen.
"""

from __future__ import annotations

import asyncio
import threading
import time

from harness.providers.mock import MockProvider, _with_plan_nonce
from harness.shell.render import row_text
from tests.unit.test_shell_tui_buttons import _enabled
from tests.unit.test_workspace_shell import turn

SIZES = [(80, 24), (100, 30), (120, 40)]
SIZE_IDS = ["80x24", "100x30", "120x40"]
# The words of each state, as the screen writes them before the line (the test's own copy:
# with the code before the change, the screen fails here, not at an import).
WORDS = {"done": "done", "not_done": "not done", "uncertain": "uncertain"}
FINAL = "Respuesta final sintetica."


# The bar at the left of a block (a person's message, an outcome) is drawn with these
# characters, one at the start of each of its screen rows.
BARS = "█▌▐▎▍▊▋"


def squash(text: str) -> str:
    """The text without its whitespace and without the bars of the blocks it crosses."""
    return "".join(text.translate({ord(bar): None for bar in BARS}).split())


def _strips(tui):
    return tui.app.screen._compositor.render_strips()


def pane(tui) -> str:
    """The conversation pane as the terminal shows it now, row by row, without its
    scrollbar."""
    region = tui.app.query_one("#log").scrollable_content_region
    strips = _strips(tui)
    return "\n".join(strips[y].crop(region.x, region.right).text.rstrip()
                     for y in range(region.y, min(region.bottom, len(strips))))


def said(tui) -> list[str]:
    """Every row the harness or a foreign text put in a block, folded or not."""
    from harness.shell.tui import FoldBlock

    return [row_text(row) for block in tui.app.query(FoldBlock) for row in block.rows]


def last_said(tui, part: str) -> str | None:
    """The newest row of any block that contains `part`."""
    found = [row for row in said(tui) if part in row]
    return found[-1] if found else None


def first_of_block(tui, line: str) -> str:
    """The first row of the newest block that holds `line`: the row its state's words
    precede on the screen."""
    from harness.shell.tui import FoldBlock

    for block in reversed(list(tui.app.query(FoldBlock))):
        rows = [row_text(row) for row in block.rows]
        if line in rows:
            return rows[0]
    raise AssertionError(f"no block holds {line!r}")


def on_screen(tui, text: str) -> bool:
    return squash(text) in squash(pane(tui))


def badges(tui) -> list[tuple[str, str]]:
    """The words of a state drawn on the fill of a state (the theme's success, warning or
    error colour) in the pane: (words, which fill). Foreign text never has a fill."""
    variables = tui.app.theme_variables
    fills = {variables[name].lower(): name for name in ("success", "warning", "error")}
    region = tui.app.query_one("#log").scrollable_content_region
    strips = _strips(tui)
    found = []
    for y in range(region.y, min(region.bottom, len(strips))):
        for segment in strips[y].crop(region.x, region.right):
            style = segment.style
            if style is None or style.bgcolor is None or not segment.text.strip():
                continue
            fill = style.bgcolor.get_truecolor().hex.lower()
            if fill in fills:
                found.append((segment.text.strip(), fills[fill]))
    return found


FILL_OF = {"done": "success", "not_done": "warning", "uncertain": "error"}


async def refreshed(tui, pilot, times: int = 2) -> None:
    """Once the screen has refreshed `times` times after now: what was laid out or scrolled
    before is in the composed screen when it returns (bounded by `until`).

    Textual hands the callback to whichever screen is on top when it is handled; a screen
    that is closed before its next refresh drops it. So it is asked again every half second
    until one comes back, within the same bound: never a longer wait (review of #87)."""
    for _ in range(times):
        done = asyncio.Event()
        asked = [0.0]

        def came() -> bool:
            if done.is_set():
                return True
            if time.monotonic() - asked[0] >= 0.5:
                asked[0] = time.monotonic()
                tui.app.call_after_refresh(done.set)
            return False

        await tui.until(pilot, came)


async def decide(tui, pilot, choice: str) -> None:
    """Answer the open box as a person does: approve once every row was shown; reject and
    confirm; or Ctrl+C (undecided)."""
    box = await tui.approval_box(pilot)
    if choice == "approve":
        await tui.read_box(pilot)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
    elif choice == "reject":
        await _enabled(tui, pilot, "reject")
        await pilot.click("#reject")
        await tui.until(pilot, lambda: box.query_one("#approval-confirm").display)
        await pilot.click("#reject-yes")
    else:
        await pilot.press("ctrl+c")


async def outcome_shown(tui, pilot, part: str, state: str, *, waiting=None) -> str:
    """Wait until the harness said a line that contains `part` and the core waits again
    (for a line, or `waiting()`: a provider held on purpose), then for two refreshes; then
    the whole line is in the pane, and its block starts with the words of its state on that
    state's fill."""
    await tui.until(pilot, lambda: last_said(tui, part) is not None)
    if waiting is None:
        await tui.ready(pilot)
    else:
        await tui.until(pilot, waiting)
    await refreshed(tui, pilot)
    line = last_said(tui, part)
    assert line is not None
    screen = pane(tui)
    first = first_of_block(tui, line)
    assert squash(line) in squash(screen) and squash(WORDS[state] + first) in squash(screen), (
        f"the outcome is not on the screen after its state ({WORDS[state]}):\n{line}\n"
        f"--- the pane:\n{screen}")
    assert (WORDS[state], FILL_OF[state]) in badges(tui), (WORDS[state], badges(tui))
    return line


class Held(MockProvider):
    """The Mock for the agent's turns. A question's first turn picks the first key of `plans`
    it contains; turn k of that loop gets the k-th reply of its list (a plan); any turn past
    the list waits until the test opens the gate, then gets FINAL. While it waits
    (`waiting`), the screen shows what the loop said before that send: the outcome of the
    last step. Nothing is contacted."""

    def __init__(self, plans: dict[str, str | list[str]], *, synthetic: bool = True) -> None:
        super().__init__()
        self.plans = {key: [value] if isinstance(value, str) else list(value)
                      for key, value in plans.items()}
        self.synthetic_content = synthetic
        self.gate = threading.Event()
        self.held = threading.Event()
        self.current: list[str] = []
        self.prompts: list[str] = []

    def waiting(self) -> bool:
        return self.held.is_set()

    def release(self) -> None:
        self.held.clear()
        self.gate.set()

    async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
        self.prompts.append(request.prompt)
        on_sent()
        if turn(1) in request.prompt:
            key = next((key for key in sorted(self.plans) if key in request.prompt), None)
            self.current = self.plans.get(key, []) if key is not None else []
            number = 1
        else:
            number = next((k for k in range(2, 10) if turn(k) in request.prompt), 0)
        if 1 <= number <= len(self.current):
            return _with_plan_nonce(self.current[number - 1], request.prompt)
        self.held.set()
        await asyncio.to_thread(self.gate.wait, 30)
        self.gate.clear()
        return FINAL
