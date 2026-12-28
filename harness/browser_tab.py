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

import re

from harness.browser.page_text import (
    ELEMENT_JS,
    FOCUS_JS,
    SNAPSHOT_JS,
    READ_PAGE_CHARS,
    Handles,
    compose,
    find,
    shown_url,
    snapshot_args,
)

ACTION_TIMEOUT_MS = 15_000
NAVIGATION_TIMEOUT_MS = 30_000
SETTLE_MS = 2_000  # after an action, how long to wait for a navigation it started
HANDLE_PATTERN = r"e[1-9][0-9]{0,5}"
LINE_BREAK = "\\n"  # the two characters the model writes for a line break in `text`
# Independent review of #107, M1: a selector of the model is plain CSS only. Playwright's own
# syntax (`>>` chains, `text=`, `xpath=`, `nth=`, `internal:`…) and a bare XPath are refused, so
# what is counted, described in the box and acted on is one and the same element.
_ENGINE = re.compile(
    r"^\s*(?:(?:css|xpath|text|id|nth|internal|role|visible|has|has-text|has-not|"
    r"has-not-text|data-testid|data-test-id|data-test|left-of|right-of|above|below|near|"
    r"layout|_react|_vue|control)\s*[=:]|/|\.\.|\(|[\"'])", re.IGNORECASE)
# Hosts of the chat providers the harness knows (S5): never opened, whatever the settings say.
KNOWN_CHAT_HOSTS = frozenset({"copilot.cloud.microsoft", "m365.cloud.microsoft",
                              "copilot.microsoft.com"})


def css_selector(given: str) -> str:
    """The model's selector as Playwright's `css=` selector, or a refusal."""
    if ">>" in given or _ENGINE.match(given):
        raise BrowserToolError("bad_selector", "only a plain CSS selector or a handle (e12) is "
                               "accepted; no >> chains and no engine prefixes")
    return "css=" + given


def host_of(url: str | None) -> str | None:
    if not url:
        return None
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return idna_host(host) if host else None


def idna_host(host: str) -> str:
    """A host as it goes on the wire (S4): lower case, IDNA (punycode) when not ASCII."""
    try:
        return host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return host.lower()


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
    selector: str  # always a `css=` selector of Playwright
    role: str
    name: str
    # Where a click goes (review of #107, M2): a link's full address, or the form it submits.
    href: str | None = None
    submits: tuple[str, str] | None = None  # (method, full action URL)
    direct: bool = False  # the element itself submits (a submit button), not by Enter
    tab: str | None = None  # the tab's address when it was described

    @property
    def shown(self) -> str:
        what = self.handle or f"selector {self.selector.removeprefix('css=')}"
        return f"{what} {self.role or '?'} \"{self.name}\""


def origin_of(url: str | None) -> str | None:
    """The host an address is on (kept under its old name): what the guards compare."""
    try:
        parts = urlsplit(url or "")
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return idna_host(parts.hostname)


def check_url(url: str, forbidden: tuple[str, ...]) -> str:
    """Only http and https, with a host and no user or password part, never on the
    provider's chat host nor on a chat host the harness knows."""
    try:
        parts = urlsplit(url)
        credentials = parts.username is not None or parts.password is not None
    except ValueError:
        raise BrowserToolError("bad_url", "that address cannot be read") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BrowserToolError("bad_url", "only an http or https address with a host opens")
    if credentials or "@" in parts.netloc:
        raise BrowserToolError("bad_url", "an address with a user or password part never opens")
    if origin_of(url) in set(forbidden) | KNOWN_CHAT_HOSTS:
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
        # The characters one read may return: the loop sets it from the provider's limit
        # before a plan with reads runs (`browser_server.size_reads`); None, READ_PAGE_CHARS.
        self.read_chars: int | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.popups_closed = 0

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
        # Review of #107, S5: a window the page opens is closed at once (never left for the
        # provider to adopt) and the next result says so.
        page.on("popup", self._popup)
        return page

    def _popup(self, popup) -> None:
        self.popups_closed += 1
        asyncio.ensure_future(_close_quietly(popup))

    def take_popups(self) -> int:
        count, self.popups_closed = self.popups_closed, 0
        return count

    async def aclose(self) -> None:
        page, self.page = self.page, None
        self.handles.reset()  # the kept text of the page goes with the tab
        if page is not None and not page.is_closed():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(page.close(run_before_unload=False), 5)
        if self._release is not None:
            with contextlib.suppress(Exception):
                await self._release()

    async def where(self) -> str:
        """`"title" — origin+path` of the tab now (the title is the page's: in quotes)."""
        page = await self._page(create=False)
        try:
            title = await page.title()
        except Exception:  # noqa: BLE001 - a page that is navigating has no title yet
            title = ""
        title = " ".join(title.split())[:200]
        return f"\"{title}\" — {shown_url(page.url)}" if title else \
            f"(no title) — {shown_url(page.url)}"

    def current_url(self) -> str | None:
        page = self.page
        return page.url if page is not None and not page.is_closed() else None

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

    def read_limit(self) -> int:
        return READ_PAGE_CHARS if self.read_chars is None else self.read_chars

    def find(self, text: str) -> str:
        """`browser.find`: in the whole text of the last read of this page, kept in memory
        until the page navigates or the tab closes; nothing is read from the page again."""
        return find(self.handles, text, limit=self.read_limit())

    async def read(self, selector: str | None = None, *, offset: int = 0,
                   mode: str = "text") -> str:
        page = await self._page(create=False)
        await self._check_landing(page)
        if selector is not None:
            css_selector(selector)  # the same rule as an action's selector
        snapshot = await page.evaluate(SNAPSHOT_JS, snapshot_args(selector))
        if "error" in snapshot:
            code = snapshot["error"]
            raise BrowserToolError(code, "no element matches that selector" if code == "no_match"
                                   else "that selector is not valid CSS")
        return compose(snapshot, self.handles, limit=self.read_limit(), offset=offset,
                       mode=mode)

    async def target(self, given: str) -> Target:
        """The element an action names (a handle of the last read, or a plain CSS selector),
        found now: exactly one element, described by the very locator that will act on it,
        and for a handle with the same role and name as when read (review of #107, M1)."""
        page = await self._page(create=False)
        if re.fullmatch(HANDLE_PATTERN, given):
            known = self.handles.targets.get(given)
            if known is None:
                raise BrowserToolError("stale_handle", "call browser.read again (the page "
                                       "changed or this handle was never listed)")
            selector = "css=" + known["selector"]
        else:
            known, selector = None, css_selector(given)
        locator = page.locator(selector)
        try:
            count = await locator.count()
        except Exception:  # noqa: BLE001 - an invalid selector
            raise BrowserToolError("bad_selector", "that selector is not valid CSS") from None
        if count != 1:
            if known is not None:
                raise BrowserToolError("stale_handle", "call browser.read again")
            raise BrowserToolError("no_match" if count == 0 else "ambiguous_selector",
                                   f"the selector finds {count} elements; it must find one")
        try:
            now = await locator.evaluate(ELEMENT_JS, snapshot_args())
        except Exception:  # noqa: BLE001 - gone or detached between the count and here
            now = None
        if not isinstance(now, dict) or not now.get("role"):
            raise BrowserToolError("undescribed", "the element cannot be described (no role); "
                                   "nothing is done to it")
        if known is not None and (now.get("role"), now.get("name")) != (known["role"],
                                                                         known["name"]):
            raise BrowserToolError("stale_handle", "call browser.read again")
        return _target(given if known is not None else None, selector, now)

    async def focus(self) -> Target | None:
        """The element that has the focus now (review of #107, M3), None for the page."""
        page = await self._page(create=False)
        now = await page.evaluate(FOCUS_JS, snapshot_args())
        return _target("focus", "", now) if isinstance(now, dict) else None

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

    async def press(self, key: str, focus: Target | None) -> str:
        page = await self._page(create=False)
        now = await self.focus()
        if _focus_key(now) != _focus_key(focus):
            raise BrowserToolError("focus_changed", "the focus moved since the box; call "
                                   "browser.read again")
        await self._settled(page, page.keyboard.press(key))
        await self._check_landing(page)
        return await self.where()

    # -- helpers ------------------------------------------------------------------------------

    async def _recheck(self, target: Target) -> None:
        """Right before acting: the element is still the one the box showed, going where the
        box said."""
        again = await self.target(target.handle or target.selector.removeprefix("css="))
        if (again.role, again.name, again.href, again.submits) != (
                target.role, target.name, target.href, target.submits):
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
        """A click or a redirect that lands on a chat host: leave it at once."""
        if origin_of(page.url) in set(self._forbidden()) | KNOWN_CHAT_HOSTS:
            with contextlib.suppress(Exception):
                await page.goto("about:blank")
            self.handles.reset()
            raise BrowserToolError("provider_origin", "the tab reached the provider's own "
                                   "chat; it was left at once and nothing was read there")


def _target(handle: str | None, selector: str, now: dict) -> Target:
    submits = now.get("submits")
    return Target(handle, selector, str(now.get("role") or ""), str(now.get("name") or ""),
                  href=now.get("href") or None,
                  submits=(str(submits.get("method") or "GET"), str(submits.get("action") or ""))
                  if isinstance(submits, dict) else None,
                  direct=bool(isinstance(submits, dict) and submits.get("direct")),
                  tab=now.get("tab") or None)


def _focus_key(target: Target | None):
    return None if target is None else (target.role, target.name, target.submits)


async def _close_quietly(page) -> None:
    with contextlib.suppress(Exception):
        await asyncio.wait_for(page.close(run_before_unload=False), 5)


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
