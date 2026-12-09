"""The harness's own browser tab for the `browser` tools (browser-tool).

One dedicated tab, opened by the tools in the harness's own Edge (the dedicated profile):
in the provider's browser context when the provider holds one (Copilot Web, whose sign-ins
this profile keeps), else in an Edge this tab launches on demand on the same profile and
closes at the end of the conversation (the Mock: tests and demos). Never the provider's chat
tab: the tab is always one this module opened with `new_page`, and an address on the
provider's own chat origin is refused.

Every method is a coroutine of the conversation's event loop (Playwright's async API belongs
to the loop that started it). A read runs in a worker thread of the plan's executor and comes
here through `call_soon` (`run_coroutine_threadsafe`).

Handles (`e12`) name the interactive elements of the last read and stay valid while the page
does not navigate; each keeps the selector that found it, its role and its name. An action on
a handle finds the element again by its selector and checks that it is still exactly one
element with the same role and name: otherwise `stale_handle`, and nothing is done.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from harness.browser.page_text import (
    DESCRIBE_JS,
    SNAPSHOT_JS,
    Handles,
    compose,
    shown_url,
    snapshot_args,
)

ACTION_TIMEOUT_MS = 15_000
NAVIGATION_TIMEOUT_MS = 30_000
SETTLE_MS = 2_000  # after an action, how long to wait for a navigation it started
HANDLE_PATTERN = r"e[1-9][0-9]{0,5}"
LINE_BREAK = "\\n"  # the two characters the model writes for a line break in `text`


class BrowserToolError(Exception):
    """A refusal or failure of a browser tool: a code of a closed list and the harness's
    words. Never raised for what a page says."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Target:
    """What an action acts on, as the box shows it."""

    handle: str | None  # None: a CSS selector given by the model
    selector: str
    role: str
    name: str

    @property
    def shown(self) -> str:
        what = self.handle or f"selector {self.selector}"
        return f"{what} {self.role or '?'} \"{self.name}\""


def origin_of(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def check_url(url: str, forbidden: tuple[str, ...]) -> str:
    """Only http and https, with a host, never on the provider's chat origin."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BrowserToolError("bad_url", "only an http or https address with a host opens")
    if origin_of(url) in forbidden:
        raise BrowserToolError("provider_origin", "that address is the provider's own chat; "
                               "the browser tools never open it")
    return url


def typed_text(text: str) -> str:
    """The text as typed: each two-character escape \\n is a line break."""
    return text.replace(LINE_BREAK, "\n")


class BrowserTab:
    """The tab of one conversation. `acquire` gives the browser context to open it in."""

    def __init__(self, acquire: Callable[[], Awaitable[Any]],
                 forbidden: Callable[[], tuple[str, ...]] = lambda: (),
                 release: Callable[[], Awaitable[None]] | None = None) -> None:
        self._acquire = acquire
        self._release = release
        self._forbidden = forbidden
        self.page = None
        self.handles = Handles()
        self.loop: asyncio.AbstractEventLoop | None = None

    # -- the tab ------------------------------------------------------------------------------

    async def _page(self, *, create: bool):
        self.loop = asyncio.get_running_loop()
        if self.page is not None and not self.page.is_closed():
            return self.page
        if not create:
            raise BrowserToolError("no_tab", "no page is open in the browser tab: call "
                                   "browser.open first")
        context = await self._acquire()
        self.page = await context.new_page()
        self.page.set_default_timeout(ACTION_TIMEOUT_MS)
        self.page.set_default_navigation_timeout(NAVIGATION_TIMEOUT_MS)
        self.handles.reset()
        page = self.page
        page.on("framenavigated",
                lambda frame: self.handles.reset() if frame == page.main_frame else None)
        return page

    async def aclose(self) -> None:
        page, self.page = self.page, None
        if page is not None and not page.is_closed():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(page.close(run_before_unload=False), 5)
        if self._release is not None:
            with contextlib.suppress(Exception):
                await self._release()

    async def where(self) -> str:
        """`title — origin+path` of the tab now (foreign text: the title is the page's)."""
        page = await self._page(create=False)
        try:
            title = await page.title()
        except Exception:  # noqa: BLE001 - a page that is navigating has no title yet
            title = ""
        return f"{' '.join(title.split())[:200] or '(no title)'} — {shown_url(page.url)}"

    # -- the tools ----------------------------------------------------------------------------

    async def open(self, url: str) -> str:
        check_url(url, self._forbidden())
        page = await self._page(create=True)
        try:
            await page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001 - Playwright's own errors name the address
            raise BrowserToolError("navigation_failed",
                                   f"the page did not open ({type(exc).__name__})") from None
        await self._check_landing(page)
        return await self.where()

    async def read(self, selector: str | None = None) -> str:
        page = await self._page(create=False)
        await self._check_landing(page)
        snapshot = await page.evaluate(SNAPSHOT_JS, snapshot_args(selector))
        if "error" in snapshot:
            code = snapshot["error"]
            raise BrowserToolError(code, "no element matches that selector" if code == "no_match"
                                   else "that selector is not valid CSS")
        return compose(snapshot, self.handles)

    async def target(self, given: str) -> Target:
        """The element an action names (a handle of the last read, or a CSS selector), found
        now: exactly one element, and for a handle the same role and name as when read."""
        import re

        page = await self._page(create=False)
        if re.fullmatch(HANDLE_PATTERN, given):
            known = self.handles.targets.get(given)
            if known is None:
                raise BrowserToolError("stale_handle", "call browser.read again (the page "
                                       "changed or this handle was never listed)")
            selector = known["selector"]
        else:
            known, selector = None, given
        try:
            count = await page.locator(selector).count()
        except Exception:  # noqa: BLE001 - an invalid selector
            raise BrowserToolError("bad_selector", "that selector is not valid CSS") from None
        if count != 1:
            if known is not None:
                raise BrowserToolError("stale_handle", "call browser.read again")
            raise BrowserToolError("no_match" if count == 0 else "ambiguous_selector",
                                   f"the selector finds {count} elements; it must find one")
        now = await page.evaluate(DESCRIBE_JS, snapshot_args(selector, describe=True))
        if known is not None and (now.get("role"), now.get("name")) != (known["role"],
                                                                         known["name"]):
            raise BrowserToolError("stale_handle", "call browser.read again")
        return Target(given if known is not None else None, selector, now.get("role") or "",
                      now.get("name") or "")

    async def click(self, target: Target) -> str:
        page = await self._page(create=False)
        await self._recheck(target)
        await self._settled(page, page.locator(target.selector).click())
        await self._check_landing(page)
        return await self.where()

    async def type(self, target: Target, text: str) -> str:
        page = await self._page(create=False)
        await self._recheck(target)
        try:
            await page.locator(target.selector).fill(typed_text(text))
        except Exception as exc:  # noqa: BLE001
            raise BrowserToolError("action_failed", f"the field could not be filled "
                                   f"({type(exc).__name__})") from None
        return await self.where()

    async def press(self, key: str) -> str:
        page = await self._page(create=False)
        await self._settled(page, page.keyboard.press(key))
        await self._check_landing(page)
        return await self.where()

    # -- helpers ------------------------------------------------------------------------------

    async def _recheck(self, target: Target) -> None:
        """Right before acting: the element is still the one the box showed."""
        again = await self.target(target.handle or target.selector)
        if (again.role, again.name) != (target.role, target.name):
            raise BrowserToolError("stale_handle", "the element changed since the box; call "
                                   "browser.read again")

    async def _settled(self, page, action: Awaitable[Any]) -> None:
        try:
            await action
        except BrowserToolError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BrowserToolError("action_failed",
                                   f"the browser could not do it ({type(exc).__name__})") from None
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("domcontentloaded", timeout=SETTLE_MS)

    async def _check_landing(self, page) -> None:
        """A click or a redirect that lands on the provider's chat origin: leave it at once."""
        if origin_of(page.url) in self._forbidden():
            with contextlib.suppress(Exception):
                await page.goto("about:blank")
            self.handles.reset()
            raise BrowserToolError("provider_origin", "the tab reached the provider's own "
                                   "chat; it was left at once and nothing was read there")


def call_soon(tab: BrowserTab, work: Callable[[BrowserTab], Awaitable[Any]],
              timeout_s: float) -> Any:
    """From a worker thread: run `work(tab)` on the conversation's loop and wait for it."""
    loop = tab.loop
    if loop is None or loop.is_closed():
        raise BrowserToolError("no_tab", "no page is open in the browser tab: call "
                               "browser.open first")
    future = asyncio.run_coroutine_threadsafe(work(tab), loop)
    try:
        return future.result(timeout_s)
    except TimeoutError:
        future.cancel()
        raise
