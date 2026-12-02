"""Drive the full-screen conversation with Textual's Pilot (shell-tui).

The conversation core runs in its own thread, exactly as `main.py chat` runs it: its database
connection is opened in that thread. The test waits on what the screen shows, never on a clock
alone: `until` polls a condition with a deadline.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path

from textual.widgets import Static

from harness.shell.clipboard import Clipboard, Search
from harness.shell.tui import ApprovalScreen, HarnessApp, TuiTerminal
from harness.storage.database import open_database
from tests.shell_support import CountingProvider, make_conversation

SIZE = (110, 32)


class FakeClipboard:
    """The system's clipboard tools, faked: no test runs `pbcopy`, `clip` or `xclip`.
    `tools`: the names found, each with the exit code its run returns. `before_run`: called
    in the run (a test can block it there, or raise)."""

    def __init__(self, tools: dict[str, int] | None = None) -> None:
        self.tools = dict(tools or {})
        self.taken: list[tuple[str, bytes]] = []
        self.threads: list[str] = []  # the thread each run ran in
        self.refused: list[tuple[Path, ...]] = []  # the folders each run was told to refuse
        self.before_run = None

    def run(self, tool, data: bytes, search: Search, refused: tuple[Path, ...]) -> int | None:
        """The whole runner, faked: it gets a table entry and the text, never a program."""
        if tool.name not in self.tools:
            return None
        self.threads.append(threading.current_thread().name)
        self.refused.append(refused)
        if self.before_run is not None:
            self.before_run()
        self.taken.append((tool.name, data))
        return self.tools[tool.name]

    def board(self) -> Clipboard:
        return Clipboard(search=Search(), run=self.run)


class RealClipboard:
    """The real runner over a search the test froze (a folder of its own on the PATH): for
    the tests that plant a program and check that it is or is not started."""

    def __init__(self, search: Search) -> None:
        self.search = search
        self.taken: list = []

    def board(self) -> Clipboard:
        return Clipboard(search=self.search)


class Tui:
    """One full-screen conversation over a temporary data directory."""

    def __init__(self, data_dir: Path, provider=None, *, arm_s: float = 0.0,
                 session: str | None = None, clipboard: FakeClipboard | None = None,
                 **options) -> None:
        self.data_dir = data_dir
        self.clipboard = clipboard if clipboard is not None else FakeClipboard()
        self.provider = provider if provider is not None else CountingProvider()
        self.terminal = TuiTerminal()
        self.conversation = None
        self.service = None

        def body() -> int:
            conn = open_database(data_dir)
            try:
                conversation, service, _ = make_conversation(
                    conn, data_dir, self.terminal, self.provider, **options)
                conversation._deps.columns = self.terminal.pane_columns
                conversation._deps.layout = self.terminal.layout_columns  # as app.py wires it
                self.conversation, self.service = conversation, service
                self.terminal.attach(conversation)
                return asyncio.run(conversation.run(session))
            finally:
                conn.close()

        self.app = HarnessApp(self.terminal, body, arm_s=arm_s,
                              clipboard=self.clipboard.board())

    # -- reading the screen -------------------------------------------------------------------

    def blocks(self, kind: str) -> list[str]:
        """The text of every block of one kind (you, harness, foreign), in order."""
        return [str(widget.render()) for widget in self.app.query(f"#log .{kind}")
                if isinstance(widget, Static)]

    def text(self) -> str:
        return "\n".join(str(widget.render()) for widget in self.app.query("#log Static"))

    def screen(self) -> str:
        """What the terminal would show now, as text: the composed screen, row by row."""
        strips = self.app.screen._compositor.render_strips()
        return "\n".join(strip.text.rstrip() for strip in strips)

    def side(self) -> str:
        return str(self.app.query_one("#side", Static).render())

    async def until(self, pilot, condition: Callable[[], bool], timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError(f"timed out; the screen shows:\n{self.text()}")
            if self.app.is_running and not self.app._exit_renderables and \
                    self.app.return_code is None:
                await pilot.pause(0.02)
            else:  # the app is leaving: Pilot cannot pause it any more
                await asyncio.sleep(0.02)

    async def refreshed(self, pilot, times: int = 1) -> None:
        """Once the screen has refreshed `times` times after now: what was laid out, folded or
        scrolled before this call is in the composed screen (its regions, its strips) when it
        returns. A fixed pause read the screen before that on a loaded machine (Windows run
        15, CI on windows-latest)."""
        for _ in range(times):
            done = asyncio.Event()
            self.app.call_after_refresh(done.set)
            await self.until(pilot, done.is_set)

    async def leave(self, pilot) -> None:
        """`/exit`, then wait until the screen was asked to close with its result: leaving the
        test's `run_test` before that closes the app without one (`return_value` None, CI on
        windows-latest)."""
        await self.send(pilot, "/exit")
        await self.until(pilot, lambda: self.app.return_value is not None)

    async def approval_box(self, pilot, timeout: float = 10.0) -> ApprovalScreen:
        """The approval box, once it has been painted (`shown`): its widgets are mounted.

        The screen is the box as soon as it is pushed, before its children are composed; a
        query on it then raises NoMatches (seen on a loaded Windows machine, 2026-11-27)."""
        def shown() -> bool:
            screen = self.app.screen
            return isinstance(screen, ApprovalScreen) and screen.shown

        await self.until(pilot, shown, timeout)
        return self.app.screen  # type: ignore[return-value]

    async def read_box(self, pilot, limit: int = 400) -> None:
        """Read the open box as a person does: Page Down until every row of it has been drawn
        (independent review of #63, BLOQUEA-1: End alone skips the rows in between)."""
        box = self.app.screen
        assert isinstance(box, ApprovalScreen)
        if not box.seen_end:
            await pilot.press("home")
        for _ in range(limit):
            await pilot.pause(0.03)
            if box.seen_end or box.rows_left() == 0:
                return
            await pilot.press("pagedown")
        raise AssertionError(f"the box was never read to its end:\n{self.screen()}")

    async def ready(self, pilot) -> None:
        """The core waits for a line and the screen has handled what it posted before that.

        The core posts the side panel, then waits, then posts `set_ready`: the screen's own
        `ready` is set only once everything posted before it is handled. The core's flag
        alone can be up while the panel is still queued (a loaded machine, 2026-11-28)."""
        await self.until(pilot, lambda: self.terminal.waiting_for_line() and self.app.ready)

    async def send(self, pilot, line: str) -> None:
        """Type a line at the conversation input and press Enter, once the core waits."""
        await self.ready(pilot)
        prompt = self.app.query_one("#prompt")
        prompt.value = line
        prompt.cursor_position = len(line)
        await pilot.press("enter")
        await self.until(pilot, lambda: not self.terminal.waiting_for_line()
                         or prompt.value == "")
