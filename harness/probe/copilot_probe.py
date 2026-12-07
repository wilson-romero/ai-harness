#!/usr/bin/env python3
"""Copilot Web probe: measure the real interface with fixed synthetic prompts, by hand.

Usage (see docs/runbook/copilot.md):

    uv run python scripts/copilot_probe.py login        # open the dedicated profile, sign in
    uv run python scripts/copilot_probe.py measure      # finds the controls if needed, then
                                                        # 12 timed sends, reopen, prompt sizes
    uv run python scripts/copilot_probe.py login-state  # what an expired login looks like
    uv run python scripts/copilot_probe.py discover     # only find the controls (2 sends)
    uv run python scripts/copilot_probe.py structure    # sanitised page structure, no sends
    uv run python scripts/copilot_probe.py code-language --session SESSION_ID
                                                        # a code block's label element, no sends
    uv run python scripts/copilot_probe.py response-mode
                                                        # the response-mode selector, no sends
    uv run python scripts/copilot_probe.py speed [--questions N] [--rounds 1|2] [--skip-headless]
                                                        # end signals (12 sends), then N questions
                                                        # off, on and on without a window (3N)
    uv run python scripts/copilot_probe.py speed --only 5,6
                                                        # only those end-signal prompts (2 sends),
                                                        # with why each one ended; writes nothing

The probe sends only the fixed prompts below and accepts no prompt of its own from arguments,
environment or standard input. It writes its measurements only under
`HARNESS_DATA_DIR/copilot/`, and refuses a destination that Git could version. It stores
locators, the shape of a conversation reference (never its value), login host names, counts,
times and booleans: never the URL, account names, titles or response text. It records no
screenshots, traces, HAR, video or storage state.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from playwright.async_api import BrowserContext, ElementHandle, Locator, Page  # noqa: E402
from playwright.async_api import Error as PlaywrightError  # noqa: E402

from harness import user_settings  # noqa: E402
from harness.browser.edge import EdgeLauncher, edge_version  # noqa: E402
from harness.browser.login import recorded_ready_path  # noqa: E402
from harness.browser.page_state import (  # noqa: E402
    guest_page_advice,
    host_of,
    ready_path,
    signed_out_hints,
)
from harness.browser.runner import run_browser  # noqa: E402
from harness.browser.structure import structure_dump  # noqa: E402
from harness.config import Settings  # noqa: E402
from harness.core.errors import HarnessError  # noqa: E402
from harness.probe.copilot_discovery import ASK, Timing, discover, js  # noqa: E402

from harness.providers.copilot_ui import (  # noqa: E402
    CANDIDATES_FILE,
    MEASUREMENT_DIR,
    MEASUREMENT_FILE,
    SCHEMA_VERSION,
    ConversationRef,
    EndSignal,
    Locators,
    LoginShape,
    MeasurementError,
    UiMeasurement,
)
from harness.providers.copilot_ui import load_measurement, measurement_path  # noqa: E402
from harness.providers.copilot_web import REPLY_MAX_CHARS, REPLY_TEXT_JS, read_reply  # noqa: E402
from harness.providers.copilot_web import REPLY_HANDLE_MS, holds_control  # noqa: E402
from harness.providers.copilot_web import reply_element, reply_turn  # noqa: E402
from harness.providers.copilot_web import CopilotWebProvider, TurnSpeed, _ModeSelector  # noqa: E402
from harness.providers.copilot_timings import PHASES  # noqa: E402
from harness.providers.copilot_ui import FastEnd  # noqa: E402
from harness.providers.base import ProviderError  # noqa: E402
from harness.core.contracts import LLMRequest  # noqa: E402
from harness.core.response_mode import ResponseMode  # noqa: E402
from harness.providers.copilot_web import (  # noqa: E402
    MODE_CONFIRM_S,
    STATE_POLL_S,
    _ModeSelector,
    _NotConfirmed,
)
from harness.providers.copilot_ui import (  # noqa: E402
    MODE_LABEL_MAX,
    LocatorSpec,
    ResponseModeControl,
)
from harness.text.safe_text import safe_line  # noqa: E402
from harness.storage import repositories as repo  # noqa: E402
from harness.storage.database import connect  # noqa: E402
from pydantic import ValidationError  # noqa: E402

DISCOVERED_FILE = "discovered.json"
CODE_WAIT_S = 20.0  # `code-language`: how long a reopened conversation may take to show its code
REQUIRED_LOCATORS = ("composer", "user_turn", "assistant_turn")

# -- what the probe sends: fixed, synthetic, nothing else ---------------------------------------

PROMPTS = (
    "Responde solo con la palabra OK y, al final, repite exactamente este marcador: ZQX-END-1",
    "Cuenta de 1 a 60 en una sola linea separando los numeros con comas y, al final, repite "
    "exactamente este marcador: ZQX-END-2",
    "Cuenta de 1 a 300 en una sola linea separando los numeros con comas y, al final, repite "
    "exactamente este marcador: ZQX-END-3",
    "Escribe una lista de tres frutas y un bloque de codigo Python que imprima hola y, al final, "
    "repite exactamente este marcador: ZQX-END-4",
)
# `speed` also sends these (review 2026-11-28, finding 1d): a long reply in several phases
# (paragraphs, a table, a code block) and one that a chat tends to ground with sources and
# citations, which often arrive after the text looks finished.
SPEED_PROMPTS = PROMPTS + (
    "Escribe tres parrafos sobre el ciclo del agua, despues una tabla de cuatro filas con las "
    "fases y su duracion aproximada, y despues un bloque de codigo Python que imprima las fases "
    "y, al final, repite exactamente este marcador: ZQX-END-5",
    "Busca en la web cual es la capital de Australia y su poblacion actual, cita las fuentes "
    "y, al final, repite exactamente este marcador: ZQX-END-6",
)
SIZE_PROMPT_HEAD = "Responde solo con LEN-OK. Relleno sintetico sin significado: "
SIZE_MARKER = "LEN-OK"
SIZES = (2000, 8000, 16000, 32000)
CONVERSATIONS = 3

SAMPLE_INTERVAL_S = 0.1
STABLE_WINDOWS_MS = (1000, 2000, 4000)
SETTLE_MS = 3000  # after the longest window, how long to wait for a late structural signal
SEND_DEADLINE_S = 300.0
# `speed` end sends (tasks 11): a send that cannot settle ends sooner than its deadline when
# the content up to the marker has not changed for DECORATION_GIVE_UP_S and only the text
# after it keeps changing, or when the read turn has no marker and nothing on the page has
# changed or grown for QUIET_GIVE_UP_S. The summary says which.
DECORATION_GIVE_UP_S = 20.0
QUIET_GIVE_UP_S = 30.0
DETAIL_WINDOW_MS = 10000  # how far back the summary counts changes and growth
RESUBMIT_AFTER_MS = 4000  # no turn added and the editor still full: the key press was lost
TURNS_SETTLE_S = 5.0
LOGIN_HOST_SETTLE_S = 3.0
STRUCTURAL = ("stop_hidden", "send_ready", "done_control", "aria_busy")
ID_LIKE = re.compile(r"(?=.*\d)[A-Za-z0-9_-]{8,}")

EXIT_OK, EXIT_ERROR, EXIT_INTERRUPTED = 0, 1, 130


def marker_of(index: int) -> str:
    return f"ZQX-END-{index + 1}"


def size_prompt(chars: int) -> str:
    filler = ("abcde " * (chars // 6 + 1))[: chars - len(SIZE_PROMPT_HEAD)]
    return SIZE_PROMPT_HEAD + filler


def all_prompts() -> tuple[str, ...]:
    return PROMPTS + tuple(size_prompt(n) for n in SIZES)


class ProbeFailure(HarnessError):
    pass


# -- output -------------------------------------------------------------------------------------


def setup_output() -> None:
    """Print UTF-8 whatever the console or the redirection is."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)  # absent on captured streams
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def sanitise_error(text: str) -> str:
    """The first line of a browser error without URLs, quoted strings or long tokens: those
    can carry page text, a tenant or a conversation id. What is left names the failed call."""
    first = text.splitlines()[0] if text else ""
    first = re.sub(r"[a-z][a-z0-9+.-]*://\S+", "<url>", first, flags=re.I)
    first = re.sub(r"\"[^\"]*\"|'[^']*'|`[^`]*`", "<quoted>", first)
    first = re.sub(r"\S{40,}", "<long>", first)
    return first[:160]


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def environment() -> dict[str, str]:
    return {
        "platform": f"{platform.platform(terse=True)} {platform.machine()}",
        "python": platform.python_version(),
    }


# -- where results may go (design D2) ------------------------------------------------------------


def ensure_unversionable(directory: Path) -> None:
    """Refuse a destination inside a Git work tree that is not ignored by it."""
    anchor = directory.resolve()
    while not anchor.exists():
        anchor = anchor.parent
    try:
        inside = subprocess.run(
            ["git", "-C", str(anchor), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return  # no Git on this machine: nothing can version the file
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return
    probe_file = directory.resolve().relative_to(anchor) / "probe-check.json"
    ignored = subprocess.run(
        ["git", "-C", str(anchor), "check-ignore", "-q", probe_file.as_posix()],
        capture_output=True,
    )
    if ignored.returncode != 0:
        raise ProbeFailure(
            f"{directory} is inside a Git work tree and not ignored: the measurement could be "
            "committed. Point HARNESS_DATA_DIR at an ignored or external directory"
        )


def write_json(directory: Path, name: str, data: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def latest(directory: Path, step: str) -> dict | None:
    files = sorted(directory.glob(f"probe-{step}-[0-9]*.json"))  # not login-state for login
    if not files:
        return None
    return json.loads(files[-1].read_text(encoding="utf-8"))


# -- page helpers -------------------------------------------------------------------------------


def first_page(context: BrowserContext) -> Page:
    pages = [p for p in context.pages if not p.is_closed()]
    if not pages:
        raise ProbeFailure("the Edge window was closed")
    return pages[-1]


async def wait_ready(page: Page, locators: Locators, probe: Probe) -> None:
    composer = locators.composer.resolve(page).first
    copilot_host = probe.copilot_host
    deadline = time.monotonic() + probe.settings.copilot_ready_timeout_s
    while time.monotonic() < deadline:
        try:
            if host_of(page.url) == copilot_host and await composer.is_visible() and (
                await composer.is_enabled()
            ):
                if await signed_out_hints(page):
                    raise ProbeFailure(probe.guest_advice())  # a guest prompt box is not the chat
                return
        except PlaywrightError:
            if page.is_closed():
                raise ProbeFailure("the Edge window was closed") from None
        await asyncio.sleep(0.25)
    raise ProbeFailure(
        "the Copilot page was not ready in time (composer not visible). Signed out? Run "
        "`probe login` first; check `composer` in candidates.json"
    )


async def open_new_conversation(page: Page, locators: Locators, url: str | None = None) -> bool:
    """Click the new-conversation control when it is known; without it, open the configured
    address, as a person would (a page variant may have no control discovery recognises)."""
    try:
        if locators.new_conversation is not None:
            await locators.new_conversation.resolve(page).first.click(timeout=5000)
        elif url is not None:
            await page.goto(url)
        else:
            return False
        return True
    except PlaywrightError:
        return False


LENGTH_JS = (
    "el => (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' ? el.value : el.textContent)"
    ".replace(/[\\u200B-\\u200D\\u2060\\uFEFF]/g, '').length"
)  # zero-width characters do not count: a rich editor may keep some as cursor anchors (seen
#    on the real page: U+200B and U+200C after the text)


DIFF_JS = r"""
(el, expected) => {
  const got = el.tagName === "TEXTAREA" || el.tagName === "INPUT" ? el.value : el.textContent;
  const out = [];
  let i = 0, j = 0;
  while ((i < got.length || j < expected.length) && out.length < 6) {
    if (got[i] === expected[j]) { i += 1; j += 1; continue; }
    if (got[i + 1] === expected[j]) { out.push(["extra", i, got.codePointAt(i)]); i += 1; continue; }
    if (got[i] === expected[j + 1]) { out.push(["missing", j, expected.codePointAt(j)]); j += 1; continue; }
    out.push(["changed", i, got.codePointAt(i) ?? -1]); i += 1; j += 1;
  }
  return out;
}
"""


async def read_length(composer: Locator) -> int:
    """Characters in the editor: a field's value, else the text content, which (unlike the
    rendered text) gains no line breaks from the paragraphs of a rich editor."""
    return int(await composer.evaluate(LENGTH_JS))


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# -- one timed send -----------------------------------------------------------------------------


@dataclass
class Sample:
    t_ms: float
    turn: bool
    digest: str | None
    content_digest: str | None
    has_text: bool
    has_marker: bool
    stop_visible: bool | None
    send_ready: bool
    done: bool | None
    busy: str | None
    new_path: bool = False  # the address changed since the prompt was sent (id assigned)
    # `speed`: the hash of the reply as the provider reads it (REPLY_TEXT_JS), read last
    reply_digest: str | None = None
    late_digest: str | None = None  # set on the last sample: the reply read LATE_READ_S later
    resubmitted: bool = False  # set on the last sample: the first key press was lost
    confirmed: bool = False  # set on the last sample: the prompt left the editor
    # `speed` end sends (tasks 11): counts, lengths and structure only, never text.
    turns: int = 0  # assistant turns on the page
    text_len: int = 0  # the read turn's text, its part up to the marker, the provider's read
    content_len: int = 0
    reply_len: int = 0
    changed: str | None = None  # path (tags and roles) of the element whose text changed last
    changed_control: bool = False  # ... inside a control (a button, a toolbar, a menu)
    changed_live: bool = False  # ... inside an aria-live region
    marker_elsewhere: int = 0  # other new assistant turns that hold the marker
    marker_variant: bool = False  # the read turn holds the marker only with other hyphens
    ended: str | None = None  # set on the last sample: settled, decoration, quiet or deadline
    turns_before: int = 0  # set on the last sample: assistant turns before sending
    # set on the last sample: the index of the read turn (the provider's: `reply_turn`) minus
    # `turns_before`, for information (not a check): -1 when the page removed an older turn
    # while it replied
    read_offset: int | None = None
    moved: int = 0  # set on the last sample: samples whose reply moved while it was taken
    # set on the last sample when no turn was read: what follows the user turn, as names and
    # counts only (STRUCTURE_JS, `safe_structure`)
    structure: dict | None = None


# `speed` end sends (tasks 11), every sample, over the assistant turns: how many new turns
# other than the read one (`read`, the provider's reply element, or null) hold the marker,
# counted after the new user turn (`user`) even when no turn was read; whether the read one
# holds it only with other hyphens or spaces; and the path (tag names, and roles of the ARIA
# list, `roles`) of the deepest element of the read turn whose text changed since the
# previous sample. The text is compared inside the page and never leaves it.
DETAIL_JS = r"""
(turns, [read, user, marker, serial, roles]) => {
  const CONTROLS = "button,[role=button],[role=toolbar],[role=menu],[role=menubar],[role=menuitem]";
  const ROLES = new Set(roles), TAG = /^[a-z][a-z0-9-]{0,40}$/;
  const norm = (s) => s.replace(/[\u2010-\u2015\u2212\u00AD\uFE58\uFE63\uFF0D]/g, "-")
    .replace(/[\u00A0\u2007\u202F]/g, " ").replace(/[\u200B-\u200D\u2060\uFEFF]/g, "");
  let others = 0;
  for (const t of turns) {
    const after = user && (user.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (t !== read && after && (t.innerText || "").includes(marker)) others += 1;
  }
  const out = { others, variant: false, path: null, control: false, live: false };
  if (!read) return out;
  const text = read.innerText || "";
  out.variant = !text.includes(marker) && norm(text).includes(marker);
  let state = window.__aiHarnessProbeDetail;
  if (!state || state.serial !== serial) {
    state = window.__aiHarnessProbeDetail = { serial, el: null, seen: null };
  }
  const primed = state.el === read;
  if (!primed) { state.el = read; state.seen = new WeakMap(); }
  const name = (e) => {
    const tag = e.tagName.toLowerCase(), role = e.getAttribute("role");
    return (TAG.test(tag) ? tag : "x") + (role && ROLES.has(role) ? "[" + role + "]" : "");
  };
  let deepest = null, deepestAt = -1, nodes = 0;
  const walk = (e, depth) => {
    if (++nodes > 5000 || depth > 64) return;
    const now = e.textContent, was = state.seen.get(e);
    state.seen.set(e, now);
    if (primed && was !== now && (was !== undefined || now.trim()) && depth > deepestAt) {
      deepest = e; deepestAt = depth;
    }
    for (const c of e.children) walk(c, depth + 1);
  };
  walk(read, 0);
  if (deepest) {
    const parts = [];
    for (let e = deepest; e && e !== read && parts.length < 8; e = e.parentElement) parts.unshift(name(e));
    out.path = parts.length ? parts.join("/") : "(the turn itself)";
    const control = deepest.closest(CONTROLS), live = deepest.closest("[aria-live]");
    out.control = !!control && read.contains(control);
    out.live = !!live && read.contains(live);
  }
  return out;
}
"""
TURN_ITSELF = "(the turn itself)"
PATH_PART = re.compile(r"(?:[a-z][a-z0-9-]{0,40}|x)(?:\[([a-z]{1,24})\])?")
# The roles a printed path may name: WAI-ARIA 1.2's (review of b69f6bf, finding 5). Any other
# `role` value is the page's own word and is left out. Tag names (custom elements too) and
# attribute NAMES are the page author's words and pass by design (D12): they say how the page
# is built, never what it shows.
ARIA_ROLES = frozenset("""
alert alertdialog application article banner blockquote button caption cell checkbox code
columnheader combobox complementary contentinfo definition deletion dialog directory document
emphasis feed figure form generic grid gridcell group heading img insertion link list listbox
listitem log main mark marquee math menu menubar menuitem menuitemcheckbox menuitemradio meter
navigation none note option paragraph presentation progressbar radio radiogroup region row
rowgroup rowheader scrollbar search searchbox separator slider spinbutton status strong
subscript superscript switch tab table tablist tabpanel term textbox time timer toolbar tooltip
tree treegrid treeitem
""".split())


def safe_part(part: object) -> bool:
    """One level of a path: a tag name (or `x`) and, if any, a role of ARIA_ROLES."""
    match = PATH_PART.fullmatch(part) if isinstance(part, str) else None
    return match is not None and (match.group(1) is None or match.group(1) in ARIA_ROLES)


# `speed` end sends that read no turn (bugfix/probe-long-prompts): what follows the user turn
# (the new one, else the last one) in the page, at its own level and at up to
# STRUCTURE_LEVELS - 1 ancestors' levels: each following sibling's tag and plain role, its
# attribute NAMES (never values), how many elements and characters it holds and how many
# assistant turns it is or holds. No text, no class, no value leaves the page; Python checks
# every part again (`safe_structure`).
STRUCTURE_LEVELS = 3
STRUCTURE_PER_LEVEL = 6
STRUCTURE_ENTRIES = 12
STRUCTURE_JS = r"""
(turns, [user, levels, perLevel, roles]) => {
  const ROLES = new Set(roles), TAG = /^[a-z][a-z0-9-]{0,40}$/;
  const name = (e) => {
    const tag = e.tagName.toLowerCase(), role = e.getAttribute("role");
    return (TAG.test(tag) ? tag : "x") + (role && ROLES.has(role) ? "[" + role + "]" : "");
  };
  const out = [];
  if (!user || !user.isConnected) return out;
  let node = user;
  for (let level = 0; node && node.parentElement && level < levels; level++) {
    let sibling = node.nextElementSibling;
    for (let n = 0; sibling && n < perLevel; n++, sibling = sibling.nextElementSibling) {
      out.push({
        level, name: name(sibling),
        attrs: sibling.getAttributeNames().slice(0, 12).map((a) => a.slice(0, 60)),
        elements: sibling.getElementsByTagName("*").length,
        chars: (sibling.textContent || "").length,
        assistant_turns: turns.filter((t) => sibling === t || sibling.contains(t)).length,
      });
    }
    node = node.parentElement;
  }
  return out;
}
"""
ATTR_NAME = re.compile(r"[a-z][a-z0-9-]{0,40}")
UNSAFE = "<unsafe>"


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def safe_entry(raw: object) -> dict | None:
    """One entry of STRUCTURE_JS only as a tag and plain role, attribute names and counts:
    a name that is not that becomes `<unsafe>`, and so does any unsafe attribute name (once);
    a count that is not a non-negative integer becomes None."""
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    attrs = raw.get("attrs")
    names = attrs if isinstance(attrs, list) else [None]
    ok = [isinstance(a, str) and ATTR_NAME.fullmatch(a) is not None for a in names]
    safe = sorted({a for a, good in zip(names, ok, strict=True) if good})[:12]
    if not all(ok):
        safe.append(UNSAFE)
    return {
        "level": _count(raw.get("level")),
        "name": name if safe_part(name) else UNSAFE,
        "attrs": safe,
        "elements": _count(raw.get("elements")),
        "chars": _count(raw.get("chars")),
        "assistant_turns": _count(raw.get("assistant_turns")),
    }


def safe_structure(raw: object) -> dict | None:
    """The structure of a send that read no turn, with only these keys, counts, a boolean and
    at most STRUCTURE_ENTRIES entries, each through `safe_entry`."""
    if not isinstance(raw, dict):
        return None
    found = raw.get("new_user_turn")
    entries = raw.get("after_user")
    kept = [e for e in (safe_entry(x) for x in entries) if e] if isinstance(entries, list) else []
    return {"user_turns": _count(raw.get("user_turns")),
            "assistant_turns": _count(raw.get("assistant_turns")),
            "new_user_turn": found if isinstance(found, bool) else None,
            "after_user": kept[:STRUCTURE_ENTRIES]}


def safe_path(raw: object) -> str | None:
    """A path from DETAIL_JS only if it is tag names and plain roles, at most 8 levels."""
    if raw is None:
        return None
    if raw == TURN_ITSELF:
        return TURN_ITSELF
    if not isinstance(raw, str) or len(raw) > 600:
        return "<unsafe>"
    parts = raw.split("/")
    if not 1 <= len(parts) <= 8 or not all(safe_part(p) for p in parts):
        return "<unsafe>"
    return raw


async def sample_send(
    page: Page, locators: Locators, prompt: str, marker: str, *, filled: bool = False,
    provider_text: bool = False, late_s: float = 0.0, detail: bool = False,
) -> list[Sample]:
    """Send one prompt and sample the page every SAMPLE_INTERVAL_S until it settles.

    Only hashes, lengths and booleans are kept; the text itself is never stored. With
    `provider_text` each sample also hashes the reply as the provider reads it, last. With
    `detail` (the end sends of `speed`) each sample also keeps counts and the structural path
    of what changed (DETAIL_JS), a send that cannot settle may end sooner (`gave_up`), and one
    that read no turn says what follows the user turn (STRUCTURE_JS).

    With `provider_text` (`speed`) the reply is the provider's: the first assistant turn after
    the new user turn, found by the provider's own `reply_turn` from the last user turn before
    sending, never by a count (bugfix/probe-long-prompts: a page that unmounts older turns
    while it replies keeps the count where it was, and the probe then read no turn at all).
    Without it (`measure`) the reply is the turn after the count before sending, as in P4.
    """
    code_label = locators.code_language.css_selector() if locators.code_language else None
    assistant = locators.assistant_turn.resolve(page)
    composer = locators.composer.resolve(page).first
    send = locators.send.resolve(page).first if locators.send else None
    stop = locators.stop.resolve(page).first if locators.stop else None
    region = locators.busy_region.resolve(page) if locators.busy_region else None
    users = locators.user_turn.resolve(page)
    before = await assistant.count()
    users_before = await users.count()
    serial = uuid.uuid4().hex
    last_user = await users.nth(users_before - 1).element_handle() if users_before else None
    path_before = urlsplit(page.url).path
    expected = len(prompt) if not filled else await read_length(composer)
    if not filled:
        await composer.fill(prompt)
        if await read_length(composer) != expected:  # the page reset the editor: once more
            await composer.fill(prompt)
    started = time.monotonic()
    await submit(composer, send, locators)
    samples: list[Sample] = []
    resubmitted = confirmed = False
    held = None  # the element handle of the last sample's reply
    moved = 0  # samples whose reply moved while it was being taken
    while True:
        t_ms = (time.monotonic() - started) * 1000
        if provider_text:
            new_user, answer = await reply_turn(users, assistant, last_user)
            left = new_user is not None
        else:
            # `measure` keeps its own count, the truth of P4 (a page that never shows the
            # user turn is still measured there; the provider could not use it, and says so).
            new_user = None
            answer = before if await assistant.count() > before else None
            left = await users.count() > users_before
        if not confirmed:
            confirmed = left or await read_length(composer) == 0
            if not confirmed and not resubmitted and t_ms >= RESUBMIT_AFTER_MS:
                # Nothing left the editor and no turn was added: the key press was lost (the
                # page was still rendering). Pressing again cannot send the prompt twice.
                if await read_length(composer) == expected:
                    resubmitted = True
                    started, samples = time.monotonic(), []
                    await submit(composer, send, locators)
                    continue
        # Signals first, text last. The reads follow one another, and the page keeps writing
        # in between. A reply only grows, so text read after a signal is at least as complete
        # as it was when the signal was read: a signal can never look early because the text
        # was read first and the page finished in between (seen once under load: `send_ready`
        # marked early in a full test run, 2026-11-25). A signal that is early by less than the
        # few milliseconds between the reads can pass unnoticed; the provider's stability
        # window covers that.
        turn = digest = content_digest = busy = done = reply_digest = None
        text = reply = ""
        stop_visible = await stop.is_visible() if stop else None
        send_ready = (send is None or await send.is_visible()) and await composer.is_editable()
        busy = await region_busy(region) if region is not None else None
        turns = await assistant.count()
        if answer is not None:
            # The reply element itself, never the turn now at its index (review of b69f6bf,
            # finding 2): the page may remove an older turn between finding and reading it.
            if held is not None:
                with contextlib.suppress(PlaywrightError):
                    await held.dispose()
            if provider_text:
                turn = held = await reply_element(assistant, new_user)
            else:
                turn = held = await element_at(assistant, answer)
            if turn is None:
                moved += 1  # gone while it was taken: found again on the next sample
        if turn is not None:
            try:
                if region is None:
                    busy = await turn.get_attribute("aria-busy")
                if locators.response_done_control:
                    done = await holds_control(locators.response_done_control, page, turn)
                text = await turn.inner_text()
                if provider_text:
                    reply, _ = await read_reply(turn, code_label)
            except PlaywrightError:
                if page.is_closed():
                    raise
                # The element left the page while it was read: this sample read no reply.
                turn, moved, text, reply = None, moved + 1, "", ""
                busy = await region_busy(region) if region is not None else None
                done = None
        if turn is not None:
            digest = text_hash(text)
            content_digest = text_hash(content_up_to(text, marker))
            if provider_text:
                reply_digest = text_hash(reply)
        info = (await assistant.evaluate_all(DETAIL_JS, [turn, new_user, marker, serial,
                                                          sorted(ARIA_ROLES)])
                if detail else {})
        samples.append(
            Sample(
                t_ms=t_ms,
                turn=turn is not None,
                digest=digest,
                content_digest=content_digest,
                has_text=bool(text.strip()),
                has_marker=marker in text,
                stop_visible=stop_visible,
                send_ready=send_ready,
                done=done,
                busy=busy,
                new_path=urlsplit(page.url).path != path_before,
                reply_digest=reply_digest,
                turns=turns,
                text_len=len(text),
                content_len=len(content_up_to(text, marker)),
                reply_len=len(reply),
                changed=safe_path(info.get("path")),
                changed_control=info.get("control") is True,
                changed_live=info.get("live") is True,
                marker_elsewhere=int(info.get("others") or 0),
                marker_variant=info.get("variant") is True,
            )
        )
        ended = None
        if settled(samples, locators):
            ended = "settled"
        elif detail and (reason := gave_up(samples, confirmed=confirmed)):
            ended = reason
        elif t_ms > SEND_DEADLINE_S * 1000:
            ended = "deadline"
        if ended is not None:
            if samples:
                samples[-1].resubmitted = resubmitted
                samples[-1].confirmed = confirmed
                samples[-1].ended = ended
                samples[-1].turns_before = before
                samples[-1].moved = moved
                if detail:
                    samples[-1].read_offset = None if answer is None else answer - before
                    if turn is None:
                        samples[-1].structure = await no_turn_structure(assistant, users, new_user)
                if provider_text and late_s and turn is not None:
                    # A second read, later (review 2026-11-28, 1d): a block that came after
                    # the page settled makes the fast end that fired before it early. The
                    # reply is found again as the provider finds it, by document order: the
                    # page may have removed an older turn in the meantime.
                    await asyncio.sleep(late_s)
                    again = await reply_element(assistant, new_user)
                    late, _ = await read_reply(again or turn, code_label)
                    samples[-1].late_digest = text_hash(late)
            return samples
        await asyncio.sleep(SAMPLE_INTERVAL_S)


async def element_at(assistant: Locator, index: int) -> ElementHandle | None:
    """`measure`: the element at `index` now, waited for at most REPLY_HANDLE_MS; None when
    the page moved it in between (it is found again on the next sample)."""
    try:
        return await assistant.nth(index).element_handle(timeout=REPLY_HANDLE_MS)
    except PlaywrightError:
        if assistant.page.is_closed():
            raise
        return None


async def no_turn_structure(assistant: Locator, users: Locator, new_user: object) -> dict | None:
    """What follows the new user turn (else the last one) of a send that read no turn, as
    names and counts only (STRUCTURE_JS through `safe_structure`); None if the page could not
    be read."""
    try:
        count = await users.count()
        user = new_user or (await users.last.element_handle() if count else None)
        entries = await assistant.evaluate_all(
            STRUCTURE_JS, [user, STRUCTURE_LEVELS, STRUCTURE_PER_LEVEL, sorted(ARIA_ROLES)])
        return safe_structure({"user_turns": count, "assistant_turns": await assistant.count(),
                               "new_user_turn": new_user is not None, "after_user": entries})
    except PlaywrightError:
        return None


async def submit(composer: Locator, send: Locator | None, locators: Locators) -> None:
    if locators.send_with == "enter":
        await composer.press("Enter")
    else:
        assert send is not None  # the schema requires it for button sends
        await send.click()


async def region_busy(region: Locator) -> str | None:
    if await region.count() == 0:
        return None
    return await region.last.get_attribute("aria-busy")


def content_up_to(text: str, marker: str) -> str:
    """The reply up to and including the requested marker. What follows the marker is page
    decoration (a copy button's label, for instance) that may appear with the end signal."""
    end = text.rfind(marker)
    return text if end < 0 else text[: end + len(marker)]


def stable_since(samples: list[Sample], key: str = "digest") -> float:
    last = samples[-1]
    since = last.t_ms
    for sample in reversed(samples):
        if getattr(sample, key) != getattr(last, key):
            break
        since = sample.t_ms
    return since


def settled(samples: list[Sample], locators: Locators) -> bool:
    last = samples[-1]
    if not last.has_marker:
        return False
    stable_for = last.t_ms - stable_since(samples)
    if stable_for < max(STABLE_WINDOWS_MS):
        return False
    fired = fire_times(samples, locators)
    pending = [name for name in STRUCTURAL if applicable(name, locators) and fired[name] is None]
    return not pending or stable_for >= max(STABLE_WINDOWS_MS) + SETTLE_MS


def applicable(signal: str, locators: Locators) -> bool:
    if signal == "stop_hidden":
        return locators.stop is not None
    if signal == "done_control":
        return locators.response_done_control is not None
    return True


def fire_times(samples: list[Sample], locators: Locators) -> dict[str, float | None]:
    """When each candidate end-of-response signal was first met."""
    fired: dict[str, float | None] = {}

    def after_seen(seen: Callable[[Sample], bool], met: Callable[[Sample], bool]) -> float | None:
        was_seen = False
        for s in samples:
            if seen(s):
                was_seen = True
            elif was_seen and met(s):
                return s.t_ms
        return None

    fired["stop_hidden"] = (
        after_seen(lambda s: bool(s.stop_visible), lambda s: s.stop_visible is False)
        if locators.stop
        else None
    )
    fired["send_ready"] = after_seen(lambda s: not s.send_ready, lambda s: s.send_ready)
    fired["done_control"] = next((s.t_ms for s in samples if s.done), None)
    fired["aria_busy"] = after_seen(lambda s: s.busy == "true", lambda s: s.turn and s.busy != "true")
    for window in STABLE_WINDOWS_MS:
        fired[f"text_stable_{window}"] = None
        run_start, previous = 0.0, object()
        for s in samples:
            if s.digest != previous:
                run_start, previous = s.t_ms, s.digest
            if s.has_text and s.t_ms - run_start >= window:
                fired[f"text_stable_{window}"] = s.t_ms
                break
    return fired


def analyse(samples: list[Sample], locators: Locators) -> dict:
    """Compare each signal with the truth: the reply holds its marker and, up to the marker,
    stops changing. A signal met before that instant is early."""
    last = samples[-1] if samples else None
    truth = stable_since(samples, "content_digest") if last and last.has_marker else None
    signals = {}
    for name, fired in fire_times(samples, locators).items():
        signals[name] = {
            "met": fired is not None and truth is not None,
            "early": fired is not None and truth is not None and fired < truth,
            "delay_ms": round(fired - truth) if fired is not None and truth is not None else None,
        }
    path_at = next((s.t_ms for s in samples if s.new_path), None)
    text_at = next((s.t_ms for s in samples if s.has_text), None)
    return {
        "truth_ms": round(truth) if truth is not None else None,
        "signals": signals,
        "id_in_url_ms": round(path_at) if path_at is not None else None,
        "resubmitted": bool(last and last.resubmitted),
        "sent_confirmed": bool(last and last.confirmed),
        "first_text_ms": round(text_at) if text_at is not None else None,
    }


def signal_names() -> list[str]:
    return [*STRUCTURAL, *(f"text_stable_{w}" for w in STABLE_WINDOWS_MS)]


def summarise_signals(sends: list[dict], planned: int) -> dict:
    summary = {}
    for name in signal_names():
        results = [send["signals"][name] for send in sends]
        delays = [r["delay_ms"] for r in results if r["met"] and not r["early"]]
        met = sum(r["met"] for r in results)
        early = sum(r["early"] for r in results)
        summary[name] = {
            "met": met,
            "early": early,
            "sends": len(results),
            "valid": len(results) == planned and met == planned and early == 0,
            "mean_delay_ms": round(statistics.fmean(delays)) if delays else None,
        }
    return summary


def choose_signal(summary: dict) -> tuple[EndSignal | None, int | None]:
    windows = [w for w in STABLE_WINDOWS_MS if summary[f"text_stable_{w}"]["valid"]]
    stability = min(windows) if windows else None
    structural = [n for n in STRUCTURAL if summary[n]["valid"]]
    if structural:
        best = min(structural, key=lambda n: summary[n]["mean_delay_ms"] or 0)
        return EndSignal(name=best), stability
    if stability is not None:
        return EndSignal(name="text_stable", window_ms=stability), stability
    return None, None


# -- conversation reference (design D6) ----------------------------------------------------------


PLAIN_WORD = re.compile(r"[a-z][a-z-]{0,30}")


def _segments(url: str) -> list[str]:
    return urlsplit(url).path.split("/")[1:]


def locate_reference(before: list[str], after: list[str]) -> ConversationRef | None:
    """Where the conversation identifier sits: a URL place that holds an id-like value after
    the first send, distinct across conversations, absent before. Never stores the values."""
    if not after:
        return None
    segment_counts = {len(_segments(url)) for url in after}
    for index in range(min(segment_counts)):
        values = [_segments(url)[index] for url in after]
        prior = {(_segments(url) + [None] * (index + 1))[index] for url in before}
        if all(ID_LIKE.fullmatch(v) for v in values) and len(set(values)) == len(values) and not (
            prior & set(values)
        ):
            return ConversationRef(kind="path_segment", index=index, prefix=fixed_prefix(after, index))
    params = set.intersection(*(set(dict(parse_qsl(urlsplit(u).query))) for u in after))
    for name in sorted(params):
        values = [dict(parse_qsl(urlsplit(u).query))[name] for u in after]
        prior = {dict(parse_qsl(urlsplit(u).query)).get(name) for u in before}
        if all(ID_LIKE.fullmatch(v) for v in values) and len(set(values)) == len(values) and not (
            prior & set(values)
        ):
            return ConversationRef(kind="query_param", param=name)
    return None


def fixed_prefix(urls: list[str], index: int) -> list[str] | None:
    """The path segments before the identifier when every URL shares them and they are plain
    words (`chat`, `conversation`); None otherwise. Never an identifier."""
    prefixes = {tuple(_segments(url)[:index]) for url in urls}
    if len(prefixes) != 1:
        return None
    prefix = list(prefixes.pop())
    return prefix if all(PLAIN_WORD.fullmatch(part) for part in prefix) else None


def extract_reference(url: str, ref: ConversationRef) -> str | None:
    return ref.identifier_in(url)


# -- steps --------------------------------------------------------------------------------------


@dataclass
class Probe:
    settings: Settings
    url: str
    out_dir: Path
    session: str | None = None  # `code-language`: the session whose conversation is opened
    questions: int = 5  # `speed`: questions per arm
    rounds: int = 2  # `speed`: rounds of the end-signal prompts (END_CONVERSATIONS each)
    skip_headless: bool = False  # `speed`: without the arm without a window
    only: tuple[int, ...] | None = None  # `speed --only`: these SPEED_PROMPTS indices only

    @property
    def copilot_host(self) -> str:
        return host_of(self.url)

    def launcher(self, profile: Path | None = None) -> EdgeLauncher:
        if profile is None:
            return EdgeLauncher.from_settings(self.settings, window=True)
        return EdgeLauncher(self.settings.data_dir, profile, headless=self.settings.browser_headless)

    def overrides(self) -> dict:
        """Locators written by hand in candidates.json: all of them, or only the ones that
        discovery could not find. They win over discovered ones."""
        path = self.out_dir / CANDIDATES_FILE
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ProbeFailure(f"{CANDIDATES_FILE} is not valid JSON (line {exc.lineno})") from None
        if not isinstance(data, dict):
            raise ProbeFailure(f"{CANDIDATES_FILE} must hold a JSON object")
        return data

    def discovered(self) -> dict:
        path = self.out_dir / DISCOVERED_FILE
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8")).get("locators", {})

    def guest_advice(self) -> str:
        """What to say when the configured address shows Copilot's guest page. The chat path
        comes from the probe's last login step, else from the last `copilot login`."""
        login = latest(self.out_dir, "login") or {}
        chat_path = login.get("ready_path") or recorded_ready_path(self.settings.data_dir)
        return (f"{ASK['signed_in']}. If this profile is already signed in: "
                + guest_page_advice(self.url, chat_path))

    def locators(self) -> tuple[Locators | None, list[str]]:
        """Discovered locators with the hand-written ones on top, and what is still missing."""
        return merge_locators(self.discovered(), self.overrides())


def merge_locators(discovered: dict, overrides: dict) -> tuple[Locators | None, list[str]]:
    data = {k: v for k, v in (discovered | overrides).items() if k != MODE_TRIGGER_OVERRIDE}
    missing = [name for name in REQUIRED_LOCATORS if name not in data]
    if data.get("send_with", "button") == "button" and "send" not in data:
        missing.append("send")
    if missing:
        return None, missing
    try:
        return Locators.model_validate(data), []
    except ValidationError as exc:
        names = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
        raise ProbeFailure(
            f"{CANDIDATES_FILE}: invalid locator(s): {', '.join(names) or 'unknown'}"
        ) from None


def ask_for(missing: list[str], out_dir: Path) -> str:
    """One line per missing control: what to record and where to put it."""
    lines = [f"discovery could not find: {', '.join(missing)}. For each, record it with codegen "
             f"and put only that entry in {out_dir / CANDIDATES_FILE} (runbook, appendix):"]
    lines += [f"  {name}: {ASK.get(name, name)}" for name in missing]
    return "\n".join(lines)


async def wait_for_person(context: BrowserContext) -> bool:
    """True when the person pressed Enter, False when every window was closed."""
    loop = asyncio.get_running_loop()
    pressed = loop.create_future()

    def read() -> None:
        sys.stdin.readline()  # the content is ignored: it is never a prompt
        loop.call_soon_threadsafe(lambda: pressed.done() or pressed.set_result(True))

    threading.Thread(target=read, daemon=True).start()
    while not pressed.done():
        pages = [p for p in context.pages if not p.is_closed()]
        if not pages:
            return False
        try:
            await pages[-1].locator("html").count()  # fails once the browser or driver is gone
        except PlaywrightError:
            return False
        await asyncio.sleep(0.25)
    return True


async def step_login(probe: Probe, result: dict) -> None:
    launcher = probe.launcher()
    result["controllable"] = None  # not measured until the page answered; Ctrl+C keeps it so
    started = time.monotonic()
    async with launcher.open() as context:
        result["edge_version"] = edge_version(context)
        result["launch_ms"] = round((time.monotonic() - started) * 1000)
        page = first_page(context)
        loaded = time.monotonic()
        try:
            await page.goto(probe.url, wait_until="load")
            result["first_load_ms"] = round((time.monotonic() - loaded) * 1000)
        except PlaywrightError:
            result["first_load_ms"] = None
        result["controllable"] = await _answers(page)
        say("Edge is open with the dedicated profile. Sign in by hand (password, MFA).")
        say("When you see Copilot ready to chat, come back here and press Enter.")
        result["confirmed_by_person"] = await wait_for_person(context)
        if result["confirmed_by_person"]:
            if result["controllable"] is not True:
                # The first look can land in the middle of the sign-in redirects of a new
                # profile; what counts is the page the person saw ready.
                pages = [p for p in context.pages if not p.is_closed()]
                result["controllable"] = bool(pages) and await _answers(pages[-1])
            await describe_ready_page(context, probe, result)


async def _answers(page: Page) -> bool:
    """Whether Edge answers for this page: it has one body. A page that is navigating (a
    sign-in redirect) can raise or show none for a moment, so it is asked a few times."""
    for _ in range(20):
        try:
            if await page.locator("body").count() == 1:
                return True
        except PlaywrightError:
            pass
        await asyncio.sleep(0.25)
    return False


async def describe_ready_page(context: BrowserContext, probe: Probe, result: dict) -> None:
    """Where the person saw Copilot ready: same host as the configured URL or not, how deep
    the path is and whether the page still offers to sign in. The host is kept only in the
    data directory; the summary says yes or no."""
    pages = [p for p in context.pages if not p.is_closed()]
    if not pages:
        return
    page = pages[-1]
    try:
        result["ready_host"] = host_of(page.url)
        result["ready_on_configured_host"] = result["ready_host"] == probe.copilot_host
        result["ready_path_segments"] = len([s for s in _segments(page.url) if s])
        result["ready_path"] = ready_path(page.url)  # `/chat`-like shape, or None: never an id
        result["ready_signed_out_hints"] = await signed_out_hints(page)
    except PlaywrightError:
        pass


async def step_discover(probe: Probe, result: dict) -> None:
    """Find the controls by behaviour with two fixed sends. Writes discovered.json."""
    started = time.monotonic()
    async with probe.launcher().open() as context:
        result.setdefault("edge_version", edge_version(context))
        page = first_page(context)
        await page.goto(probe.url)
        timeout = probe.settings.copilot_ready_timeout_s
        if not await settle_page(page, probe.copilot_host, timeout):
            result["discovery"] = {"stopped": "not on the Copilot host (sign-in page?)"}
            raise ProbeFailure("the Copilot page did not open (signed out?): run `probe login`")
        result["startup_ms"] = [round((time.monotonic() - started) * 1000)]
        timing = Timing(
            stable_ms=max(STABLE_WINDOWS_MS), settle_ms=SETTLE_MS, deadline_s=SEND_DEADLINE_S
        )
        found = await discover(
            page, (PROMPTS[0], PROMPTS[1]), (marker_of(0), marker_of(1)), timing, locate_reference
        )
    result["discovery"] = found.facts | {"missing": found.missing}
    if "signed_in" in found.missing:
        raise ProbeFailure(probe.guest_advice())  # nothing typed, nothing saved
    if found.structure:
        name = f"discovery-structure-{stamp()}.txt"
        probe.out_dir.mkdir(parents=True, exist_ok=True)
        (probe.out_dir / name).write_text("\n".join(found.structure) + "\n", encoding="utf-8")
        result["discovery"]["structure_file"] = name
    write_json(probe.out_dir, DISCOVERED_FILE, {
        "measured_at": now_iso(),
        "locators": found.locators,
        "facts": found.facts,
        "missing": found.missing,
    })


async def measure_locators(probe: Probe, result: dict) -> Locators:
    """The locators to measure with: hand-written and earlier discovered ones if they are
    complete. Discovery (two sends) runs first only when it never ran: after a discovery that
    left gaps, the probe asks for those items instead of sending again (`discover` reruns it)."""
    locators, missing = probe.locators()
    if locators is None and not (probe.out_dir / DISCOVERED_FILE).is_file():
        say("finding the Copilot controls (two fixed sends)")
        await step_discover(probe, result)
        locators, missing = probe.locators()
    if locators is None:
        result["missing_locators"] = missing
        raise ProbeFailure(ask_for(missing, probe.out_dir))
    return locators


async def step_measure(probe: Probe, result: dict) -> None:
    locators = await measure_locators(probe, result)
    timeout = probe.settings.copilot_ready_timeout_s
    result["locators"] = locators.model_dump(mode="json", exclude_none=True)
    result["startup_ms"] = []  # discovery's own start-up is not part of the measurement
    result["sends_planned"] = CONVERSATIONS * len(PROMPTS)
    result["turns_sent_per_conversation"] = len(PROMPTS)
    sends, startups, before, after = result["sends"], result["startup_ms"], [], []
    conversations: list[str] = []  # full URLs, in memory only: never written

    for number in range(CONVERSATIONS):
        say(f"conversation {number + 1}/{CONVERSATIONS}: opening Edge")
        started = time.monotonic()
        async with probe.launcher().open() as context:
            result.setdefault("edge_version", edge_version(context))
            page = first_page(context)
            await page.goto(probe.url)
            await wait_ready(page, locators, probe)
            startups.append(round((time.monotonic() - started) * 1000))
            if await open_new_conversation(page, locators, probe.url):
                await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s)
                await wait_ready(page, locators, probe)
            before.append(page.url)
            for index, prompt in enumerate(PROMPTS):
                say(f"  send {index + 1}/{len(PROMPTS)}")
                samples = await sample_send(page, locators, prompt, marker_of(index))
                sends.append({"conversation": number + 1, "prompt": index + 1}
                             | analyse(samples, locators))
            after.append(page.url)
            conversations.append(page.url)

    ref = locate_reference(before, after)
    result["conversation_ref"] = ref.model_dump(mode="json", exclude_none=True) if ref else None
    reopened, visible = [], result["turns_visible_after_reopen"]
    built = 0
    for number, url in enumerate(conversations):
        say(f"reopening conversation {number + 1}/{len(conversations)} in a new Edge")
        # Reopen as the provider will: configured scheme and host + measured fixed segments
        # + the identifier alone. Only when the shape cannot build an address, the URL itself.
        identifier = extract_reference(url, ref) if ref else None
        target = ref.url_for(probe.url, identifier) if ref and identifier else None
        built += target is not None
        started = time.monotonic()
        async with probe.launcher().open() as context:
            page = first_page(context)
            await page.goto(target or url)
            await wait_ready(page, locators, probe)
            startups.append(round((time.monotonic() - started) * 1000))
            visible.append(await settled_count(locators.user_turn.resolve(page), len(PROMPTS)))
            same = ref is not None and extract_reference(page.url, ref) == extract_reference(url, ref)
            reopened.append(same and visible[-1] > 0)
    result["identity_recoverable"] = bool(reopened) and all(reopened) and ref is not None
    result["reopened_from_identifier"] = built

    startups.append(await measure_sizes(probe, locators, result))


async def measure_sizes(probe: Probe, locators: Locators, result: dict) -> int:
    """P6 in a new conversation: the largest synthetic prompt the editor holds whole and the
    reply acknowledges. Stops at the first size that fails. Returns the start-up time."""
    say("prompt sizes: opening Edge")
    started = time.monotonic()
    async with probe.launcher().open() as context:
        result.setdefault("edge_version", edge_version(context))
        page = first_page(context)
        await page.goto(probe.url)
        await wait_ready(page, locators, probe)
        startup = round((time.monotonic() - started) * 1000)
        if await open_new_conversation(page, locators, probe.url):
            await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s)
            await wait_ready(page, locators, probe)
        composer = locators.composer.resolve(page).first
        for chars in SIZES:
            say(f"  size {chars}")
            await composer.fill(size_prompt(chars))
            in_editor = await read_length(composer)
            entry = {"chars": chars, "editor_chars": in_editor, "accepted": False}
            result["sizes"].append(entry)
            if in_editor != chars:
                # where the editor's copy of our own synthetic prompt differs: positions and
                # code points only, never text
                entry["differences"] = await composer.evaluate(DIFF_JS, size_prompt(chars))
                await composer.fill("")
                break
            samples = await sample_send(page, locators, "", SIZE_MARKER, filled=True)
            entry["accepted"] = samples[-1].has_marker
            if not entry["accepted"]:
                break
    return startup


def max_accepted(sizes: list[dict]) -> int | None:
    accepted = []
    for entry in sizes:
        if not entry["accepted"]:
            break
        accepted.append(entry["chars"])
    return max(accepted) if accepted else None


async def step_sizes(probe: Probe, result: dict) -> None:
    """Only P6, with the locators already measured: for when `measure` left it unmeasured,
    without repeating the 12 timed sends."""
    locators, missing = probe.locators()
    if locators is None:
        raise ProbeFailure(f"no locators for: {', '.join(missing)}; run `probe measure` first")
    result["sizes"] = []
    await measure_sizes(probe, locators, result)


async def settled_count(locator: Locator, expected: int) -> int:
    deadline = time.monotonic() + TURNS_SETTLE_S
    count = await locator.count()
    while count < expected and time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        count = await locator.count()
    return count


async def step_login_state(probe: Probe, result: dict) -> None:
    locators, missing = probe.locators()
    if locators is None:
        raise ProbeFailure(f"no locators for: {', '.join(missing)}; run `probe measure` first")
    hosts: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ai-harness-login-state-") as tmp:
        async with probe.launcher(Path(tmp) / "profile").open() as context:
            result["edge_version"] = edge_version(context)
            page = first_page(context)

            def navigated(frame) -> None:
                host = host_of(frame.url)
                if frame == page.main_frame and host and host not in hosts:
                    hosts.append(host)

            page.on("framenavigated", navigated)
            try:
                await page.goto(probe.url)
            except PlaywrightError:
                pass
            result["state"] = await classify_empty_profile(
                page, locators, probe.copilot_host, probe.settings.copilot_ready_timeout_s
            )
    result["login_hosts"] = [h for h in hosts if h != probe.copilot_host]
    result["indicator_seen"] = result["state"] == "login_indicator"


async def classify_empty_profile(
    page: Page, locators: Locators, copilot_host: str, timeout_s: float
) -> str:
    deadline = time.monotonic() + timeout_s
    composer = locators.composer.resolve(page).first
    indicator = locators.login_indicator.resolve(page).first if locators.login_indicator else None
    other_host_since: float | None = None
    while time.monotonic() < deadline:
        try:
            host = host_of(page.url)
            if host == copilot_host and await composer.is_visible():
                return "ready"
            if indicator is not None and await indicator.is_visible():
                return "login_indicator"
            if host and host != copilot_host:
                other_host_since = other_host_since or time.monotonic()
                if time.monotonic() - other_host_since >= LOGIN_HOST_SETTLE_S:
                    return "login_host"
            else:
                other_host_since = None
        except PlaywrightError:
            if page.is_closed():
                return "closed"
        await asyncio.sleep(0.25)
    return "unknown"


COUNT_JS = r"""
() => {
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none"; };
  const all = (sel) => [...document.querySelectorAll(sel)].filter(visible).length;
  let shadows = 0;
  for (const el of document.querySelectorAll("*")) if (el.shadowRoot) shadows += 1;
  return {
    editables: all('textarea, [contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only"], [role="textbox"]'),
    buttons: all('button, [role="button"]'),
    dialogs: all('dialog[open], [role="dialog"], [role="alertdialog"]'),
    iframes: all("iframe"),
    shadow_roots: shadows,
  };
}
"""


async def settle_page(page: Page, copilot_host: str, timeout_s: float) -> bool:
    """Wait until the page is on the Copilot host and its element count stops changing."""
    deadline = time.monotonic() + timeout_s
    last, same_since = -1, time.monotonic()
    while time.monotonic() < deadline:
        try:
            count = await page.locator("*").count()
        except PlaywrightError:
            count = -1
        if count != last:
            last, same_since = count, time.monotonic()
        elif host_of(page.url) == copilot_host and time.monotonic() - same_since >= 2.0:
            return True
        await asyncio.sleep(0.25)
    return host_of(page.url) == copilot_host


async def step_structure(probe: Probe, result: dict) -> None:
    """Sanitised structure of the Copilot page as it opens. Sends nothing."""
    started = time.monotonic()
    async with probe.launcher().open() as context:
        result["edge_version"] = edge_version(context)
        page = first_page(context)
        await page.goto(probe.url)
        on_copilot = await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s)
        result["startup_ms"] = round((time.monotonic() - started) * 1000)
        result["on_copilot_host"] = on_copilot
        if not on_copilot:
            result["stopped"] = "not on the Copilot host (sign-in page?)"
            return
        result["counts"] = await page.evaluate(COUNT_JS)
        result["signed_out_hints"] = await signed_out_hints(page)
        if result["signed_out_hints"]:
            say(probe.guest_advice())
        result["path_segments"] = len([p for p in _segments(page.url) if p])
        lines = await structure_dump(page)
    name = f"structure-{stamp()}.txt"
    probe.out_dir.mkdir(parents=True, exist_ok=True)
    (probe.out_dir / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    result["structure_file"] = name
    result["structure_lines"] = len(lines)


# Per code box (`role=textbox`) of a turn: does it have a header (the nearest enclosing element
# with visible text outside the box, controls and icons left out), does that text look like a
# language name, how long it is, and the `data-testid` of the header elements that hold exactly
# that text and not the box. Attribute values and counts only: the text itself never leaves.
CODE_LABEL_JS = r"""
(turn) => {
  const CONTROLS = "button,[role=button],[role=toolbar],[role=menu],[role=menubar],[role=menuitem]";
  const LANGUAGE = /^[A-Za-z0-9][A-Za-z0-9+#._-]{0,19}$/;
  const outside = (el, box) => {
    let s = "";
    const go = (n) => {
      if (n === box) return;
      if (n.nodeType === 3) { s += n.textContent; return; }
      if (n.nodeType !== 1 || n.matches(CONTROLS) || n.tagName.toLowerCase() === "svg") return;
      for (const c of n.childNodes) go(c);
    };
    go(el);
    return s.trim();
  };
  return [...turn.querySelectorAll("[role=textbox]")].map((box) => {
    let block = box.parentElement;
    while (block && block !== turn && !outside(block, box)) block = block.parentElement;
    if (!block || block === turn) return { header: false, label_is_language: false, test_ids: [] };
    const label = outside(block, box);
    const ids = [...block.querySelectorAll("[data-testid]")]
      .filter((e) => !e.contains(box) && outside(e, null) === label)
      .map((e) => e.getAttribute("data-testid"));
    return { header: true, label_is_language: LANGUAGE.test(label), label_length: label.length, test_ids: ids };
  });
}
"""


def fence_counts(text: str) -> tuple[int, int]:
    """Opening fences of a rebuilt reply: (with a language, without one). Counts only."""
    fences = [line.strip() for line in text.split("\n") if re.match(r"`{3,}", line.strip())]
    opening = fences[0::2]
    return (sum(1 for f in opening if re.fullmatch(r"`{3,}\S+", f)),
            sum(1 for f in opening if re.fullmatch(r"`{3,}", f)))


def choose_code_language(boxes: list[dict]) -> str | None:
    """The `data-testid` that every labelled code box's header shares, or None."""
    labelled = [b for b in boxes if b.get("header") and b.get("label_is_language")]
    if not labelled:
        return None
    common = set(labelled[0]["test_ids"])
    for box in labelled[1:]:
        common &= set(box["test_ids"])
    ordered = [i for i in labelled[0]["test_ids"] if i in common]
    return ordered[0] if ordered else None


async def step_code_language(probe: Probe, result: dict) -> None:
    """Measure, without sending, which element of a code block holds its language label
    (D8, review 2026-11-26), on the conversation of `--session` (one that already shows a
    code block), and add it to ui.json as `locators.code_language`."""
    if probe.session is None:
        raise ProbeFailure("code-language needs --session SESSION_ID (a session whose "
                           "conversation shows a code block)")
    from uuid import UUID

    try:
        session_id = UUID(probe.session)
    except ValueError:
        raise ProbeFailure("--session must be a full session id") from None
    measurement = load_measurement(probe.settings.data_dir)
    conn = connect(probe.settings.data_dir)
    try:
        session = repo.get_session(conn, session_id)
    finally:
        conn.close()
    if session is None or session.remote_ref is None:
        raise ProbeFailure("that session has no remote conversation")
    target = measurement.conversation_ref.url_for(probe.url, session.remote_ref)
    async with probe.launcher().open() as context:
        result["edge_version"] = edge_version(context)
        page = first_page(context)
        await page.goto(target)
        if not await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s):
            result["stopped"] = "not on the Copilot host (sign-in page?)"
            raise ProbeFailure("the Copilot page did not open (signed out?): run `probe login`")
        turns = measurement.locators.assistant_turn.resolve(page)
        boxes: list[dict] = []
        deadline = time.monotonic() + CODE_WAIT_S  # a reopened history can arrive late
        while not boxes and time.monotonic() < deadline:
            boxes = [b for i in range(await turns.count())
                     for b in await turns.nth(i).evaluate(CODE_LABEL_JS)]
            if not boxes:
                await asyncio.sleep(0.5)
        result["assistant_turns"] = await turns.count()
        result["page_textboxes"] = await page.locator("[role=textbox]").count()
        result["code_boxes"] = len(boxes)
        result["code_boxes_with_header"] = sum(1 for b in boxes if b["header"])
        result["code_boxes_with_language_label"] = sum(1 for b in boxes if b["label_is_language"])
        chosen = choose_code_language(boxes)
        if chosen is None:
            return
        locator = Locators.model_validate(
            measurement.locators.model_dump(mode="json", exclude_none=True)
            | {"code_language": {"test_id": chosen}}
        ).code_language
        assert locator is not None
        # Oracle: the reader gives a language to as many blocks as have a language label with
        # the locator, and to none without it (it never guesses).
        with_it, without = 0, 0
        for i in range(await turns.count()):
            for selector in (locator.css_selector(), None):
                _, text, _ = await turns.nth(i).evaluate(REPLY_TEXT_JS, [REPLY_MAX_CHARS, selector])
                counted = fence_counts(text)[0]  # only the count is kept; the text is dropped
                if selector is None:
                    without += counted
                else:
                    with_it += counted
    result["fences_with_language"] = with_it
    result["fences_with_language_without_locator"] = without
    result["checked"] = with_it == result["code_boxes_with_language_label"] and without == 0
    if result["checked"]:
        result["code_language"] = {"test_id": chosen}


def add_code_language(out_dir: Path, data_dir: Path, locator: dict) -> str:
    """Put the measured locator into the current ui.json (the old one is kept, dated)."""
    target = measurement_path(data_dir)
    if not target.is_file():
        return "no ui.json yet: it gets the locator when measure writes it"
    data = json.loads(target.read_text(encoding="utf-8"))
    data["locators"] = data["locators"] | {"code_language": locator}
    final = UiMeasurement.model_validate(data)
    dated = datetime.fromtimestamp(target.stat().st_mtime, UTC).strftime("%Y%m%dT%H%M%SZ")
    target.replace(out_dir / f"ui-{dated}.json")
    write_json(out_dir, MEASUREMENT_FILE, final.model_dump(mode="json"))
    return "written"


# -- the response-mode selector (change response-mode, design D7) ---------------------------------

MODE_TRIGGER_OVERRIDE = "response_mode_trigger"  # candidates.json: a trigger written by hand
MODES = ("auto", "quick", "deep")
# The open selector, by structure: the one visible element with aria-expanded=true and the one
# visible list of modes, with the role, accessible name (cut) and checked state of each option,
# and, of the opener, its role, data-testid, aria-label and name. Labels of the control only.
OPEN_SELECTOR_JS = r"""
(max) => {
  const visible = (e) => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  };
  const nameOf = (e) => (e.getAttribute("aria-label") || e.innerText || e.textContent || "")
    .replace(/\s+/g, " ").trim().slice(0, max);
  const roleOf = (e) => e.getAttribute("role") || (e.tagName === "BUTTON" ? "button" : null);
  const lists = [...document.querySelectorAll("[role=menu],[role=listbox]")].filter(visible);
  const openers = [...document.querySelectorAll("[aria-expanded=true]")].filter(visible);
  const found = { lists: lists.length, openers: openers.length, options: [] };
  if (lists.length !== 1 || openers.length !== 1) return found;
  const OPTION = "[role=menuitemradio],[role=menuitemcheckbox],[role=menuitem],[role=option],[role=radio]";
  found.list_role = lists[0].getAttribute("role");
  found.options = [...lists[0].querySelectorAll(OPTION)].filter(visible).map((o) => ({
    role: o.getAttribute("role"),
    name: nameOf(o),
    checked: ["aria-checked", "aria-selected", "aria-current"].some((a) => o.getAttribute(a) === "true"),
  }));
  const t = openers[0];
  found.opener = { role: roleOf(t), test_id: t.getAttribute("data-testid"),
                   aria_label: (t.getAttribute("aria-label") || "").slice(0, max) || null,
                   name: nameOf(t) };
  return found;
}
"""


def choose_modes(options: list[dict]) -> dict[str, int]:
    """Ask the person which option is which mode. Only digits are read, and never sent."""
    say("Options of the selector:")
    for number, option in enumerate(options, start=1):
        say(f"  {number}. {option['name']} ({option['role']})")
    chosen: dict[str, int] = {}
    for mode in MODES:
        while True:
            say(f"number of the option for {mode} (Enter if there is none): ")
            answer = sys.stdin.readline().strip()
            if not answer:
                break
            if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(options) and (
                int(answer) - 1 not in chosen.values()
            ):
                chosen[mode] = int(answer) - 1
                break
            say(f"  a number from 1 to {len(options)}, not used for another mode")
    return chosen


def mode_trigger_candidates(opener: dict, override: dict | None) -> list[dict]:
    """Locators of the opener to try, most stable first; never a guess beyond what was read."""
    found: list[dict] = [override] if override else []
    if opener.get("test_id"):
        found.append({"test_id": opener["test_id"]})
    if opener.get("role") and opener.get("aria_label"):
        found.append({"role": opener["role"], "name": opener["aria_label"], "exact": True})
    if opener.get("role") and opener.get("name"):
        found.append({"role": opener["role"], "name": opener["name"], "exact": True})
    unique: list[dict] = []
    for candidate in found:
        if candidate not in unique:
            unique.append(candidate)
    return unique


async def _read_both(selectors: dict) -> dict:
    seen = {}
    for name, selector in selectors.items():
        try:
            seen[name] = await selector.read()
        except (_NotConfirmed, PlaywrightError):
            seen[name] = None
    return seen


async def confirm_modes(page: Page, trigger: dict, options: dict, labels: dict,
                        order: list[str], others: tuple = ()) -> dict[str, list[str]]:
    """Choose each mode with this opener and read it back both ways. Returns, per readback,
    the modes it confirmed. A reading confirms a mode only if it read something else just
    before the mode was chosen (review 2026-11-27, finding 3): a reading that never changes
    tells no mode apart."""
    spec = LocatorSpec.model_validate(trigger)
    opts = {m: LocatorSpec.model_validate(o) for m, o in options.items()}
    checked = _ModeSelector(page, ResponseModeControl(
        trigger=spec, options=opts, readback="checked_option"), others)
    selectors = {"checked_option": checked}
    if len(set(labels.values())) == len(labels):
        selectors["trigger_label"] = _ModeSelector(page, ResponseModeControl(
            trigger=spec, options=opts, labels=labels, readback="trigger_label"), others)
    confirmed: dict[str, list[str]] = {"checked_option": [], "trigger_label": []}
    for mode in order:
        before = await _read_both(selectors)
        try:
            await checked.choose(mode)
        except (_NotConfirmed, PlaywrightError):
            await checked.close()
            continue
        until = time.monotonic() + MODE_CONFIRM_S
        while True:
            seen = await _read_both(selectors)
            if any(value == mode for value in seen.values()) or time.monotonic() >= until:
                break
            await asyncio.sleep(STATE_POLL_S)
        for name, value in seen.items():
            if value == mode and before.get(name) != mode:
                confirmed[name].append(mode)
        await checked.close()
    return confirmed


async def step_response_mode(probe: Probe, result: dict) -> None:
    """Measure the response-mode selector with the person, sending nothing (D7): how it opens,
    its options, which is which mode (the person says), and how the current mode is read
    back; each mode is chosen and read back, and the page is left in the mode it was in."""
    measured = None
    with contextlib.suppress(MeasurementError, OSError):
        measured = load_measurement(probe.settings.data_dir).locators
    if measured is None:
        # Without the measured user turns, whether choosing a mode changes the conversation
        # cannot be checked (review 2026-11-27, finding 8).
        result["mode_status"] = ("no ui.json yet: measure first, then measure the selector "
                                 "(the turns of the conversation are checked with it)")
        return
    user_turn = measured.user_turn
    others = tuple(spec for spec in (measured.composer, measured.send, measured.stop,
                                     measured.new_conversation) if spec is not None)
    async with probe.launcher().open() as context:
        result["edge_version"] = edge_version(context)
        page = first_page(context)
        await page.goto(probe.url)
        if not await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s):
            result["stopped"] = "not on the Copilot host (sign-in page?)"
            raise ProbeFailure("the Copilot page did not open (signed out?): run `probe login`")
        if await signed_out_hints(page):
            raise ProbeFailure(probe.guest_advice())
        say("In the Edge window, open the response-mode selector (where the automatic, quick and "
            "deep modes are chosen) WITHOUT choosing anything, then press Enter here.")
        if not await wait_for_person(context):
            raise ProbeFailure("the Edge window was closed")
        page = first_page(context)
        found = await page.evaluate(OPEN_SELECTOR_JS, MODE_LABEL_MAX)
        options = [{"role": o["role"], "name": safe_line(o["name"]).text, "checked": o["checked"]}
                   for o in found.get("options") or [] if o.get("role") and o.get("name")]
        result["selector"] = {"lists": found["lists"], "openers": found["openers"],
                              "list_role": found.get("list_role"), "options": options}
        if not options or not found.get("opener"):
            result["mode_status"] = "no open selector found"
            return
        opener = {k: (safe_line(v).text if isinstance(v, str) else v)
                  for k, v in found["opener"].items()}
        result["selector"]["opener"] = {"role": opener.get("role"),
                                        "has_test_id": bool(opener.get("test_id")),
                                        "has_aria_label": bool(opener.get("aria_label"))}
        mapping = await asyncio.to_thread(choose_modes, options)
        mapping = {m: i for m, i in mapping.items() if m in MODES and 0 <= i < len(options)}
        result["mapped"] = sorted(mapping)
        if not mapping:
            result["mode_status"] = "no option was mapped to a mode"
            return
        specs = {m: {"role": options[i]["role"], "name": options[i]["name"], "exact": True}
                 for m, i in mapping.items()}
        labels = {m: options[i]["name"] for m, i in mapping.items()}
        start = next((m for m, i in mapping.items() if options[i]["checked"]), None)
        result["mode_at_start"] = start
        await page.keyboard.press("Escape")  # the list the person opened
        if start is None:
            # Nothing is chosen: the page could not be put back in the mode it was in.
            result["mode_status"] = ("the starting mode is not among the mapped ones, so the "
                                     "page could not be left as found: not measured")
            return
        order = sorted(mapping, key=lambda m: m == start)  # the starting mode last: restored
        url_before = page.url
        turns_before = await user_turn.resolve(page).count()
        override = probe.overrides().get(MODE_TRIGGER_OVERRIDE)
        tried = []
        chosen = None
        candidates = mode_trigger_candidates(opener, override)
        for candidate in candidates:
            try:
                confirmed = await confirm_modes(page, candidate, specs, labels, order, others)
            except ValueError:  # not a valid locator or control
                continue
            kind = next(iter(k for k in candidate if k != "exact" and k != "name"))
            tried.append({"kind": kind, "confirmed": {k: sorted(v) for k, v in confirmed.items()}})
            for readback in ("trigger_label", "checked_option"):
                if set(confirmed[readback]) == set(mapping):
                    chosen = (candidate, readback)
                    break
            if chosen:
                break
        result["triggers_tried"] = tried
        result["url_changed_on_select"] = page.url != url_before
        result["turns_changed_on_select"] = await user_turn.resolve(page).count() != turns_before
        # Leave the page in the mode it was in, with the confirmed reading or, when none was
        # confirmed, with the marked option and each opener tried (finding 8).
        restore_with = [chosen] if chosen else [(c, "checked_option") for c in candidates]
        result["restored"] = False
        for trigger, readback in restore_with:
            with contextlib.suppress(ValueError, _NotConfirmed, PlaywrightError):
                control = ResponseModeControl.model_validate({
                    "trigger": trigger, "options": specs, "readback": readback, "labels": labels})
                back = await _ModeSelector(page, control, others).select(ResponseMode(start))
                if back == start:
                    result["restored"] = True
                    break
        if result["url_changed_on_select"] or result["turns_changed_on_select"]:
            result["mode_status"] = "choosing a mode changed the conversation: not written"
            return
        if chosen is None:
            result["mode_status"] = "not confirmed with any locator of the opener"
            return
        if not result["restored"]:
            result["mode_status"] = "the page was not left in the mode it was in: not written"
            return
        trigger, readback = chosen
        control = ResponseModeControl.model_validate({
            "trigger": trigger, "options": specs, "readback": readback, "labels": labels})
        result["response_mode"] = control.model_dump(mode="json", exclude_none=True)
        result["mode_status"] = "confirmed " + ", ".join(m for m in MODES if m in mapping)


def add_response_mode(out_dir: Path, data_dir: Path, control: dict) -> str:
    """Put the measured selector into the current ui.json (the old one is kept, dated)."""
    target = measurement_path(data_dir)
    if not target.is_file():
        return "no ui.json yet: it gets the selector when measure writes it"
    data = json.loads(target.read_text(encoding="utf-8"))
    data["response_mode"] = control
    final = UiMeasurement.model_validate(data)
    dated = datetime.fromtimestamp(target.stat().st_mtime, UTC).strftime("%Y%m%dT%H%M%SZ")
    target.replace(out_dir / f"ui-{dated}.json")
    write_json(out_dir, MEASUREMENT_FILE, final.model_dump(mode="json"))
    return "written"


def response_mode_of(out_dir: Path) -> dict:
    """The selector of the latest complete `response-mode` step, as a ui.json entry."""
    found = latest(out_dir, "response-mode")
    if found and found.get("complete") and found.get("response_mode"):
        return {"response_mode": found["response_mode"]}
    return {}


# -- speed: end signals, then the two paths compared (change copilot-turn-speed) ---------------

SPEED_CONVERSATIONS = 2  # end-signal sends: rounds of the fixed prompts
# Each round of end-signal sends, as indices of SPEED_PROMPTS: prompts 1-4 in one new
# conversation, the long one and the search one (5, 6) in a short conversation of their own
# (bugfix/probe-long-prompts: as the 5th and 6th turns of one conversation, run C of
# 2026-11-29 read no turn for them; in a conversation of their own, run B read both). Every
# prompt is still sent once per round, so the number of sends does not change.
END_CONVERSATIONS = ((0, 1, 2, 3), (4, 5))
SPEED_QUESTIONS = 5  # questions per arm (optimisations off, then on), at most
DEEP_PROMPTS = (0, 4)  # SPEED_PROMPTS sent once more in `deep`, when the selector is measured
LATE_READ_S = 5.0  # each end-signal send: the reply read again this much after it settled
CONFIRM_WINDOWS_MS = (500, 1000)  # short confirmation windows tried for a fast end


# The arms of `speed`, in order: the optimisations off and on with a window, then on without
# one (`headless`, which never writes anything to ui.json).
ARMS = ("off", "on", "headless")


def speed_sends(questions: int, *, rounds: int = SPEED_CONVERSATIONS, headless: bool = True,
                deep: bool = False) -> int:
    """Every send of one `speed` run, at most: the end signals (the fixed prompts in `rounds`
    rounds of END_CONVERSATIONS, and DEEP_PROMPTS in `deep` when that mode is measured), then
    the arms
    (`headless` False: without the arm without a window)."""
    ends = rounds * len(SPEED_PROMPTS) + (len(DEEP_PROMPTS) if deep else 0)
    return ends + (len(ARMS) if headless else len(ARMS) - 1) * questions


def deep_measured(measurement: UiMeasurement) -> bool:
    control = measurement.response_mode
    return control is not None and "deep" in control.options


def fast_state(sample: Sample, signal: str) -> bool | None:
    """A structural signal in one sample: True done, False busy, None cannot tell."""
    if signal == "stop_hidden":
        return None if sample.stop_visible is None else not sample.stop_visible
    if signal == "send_ready":
        return sample.send_ready
    if not sample.turn:
        return None
    if signal == "done_control":
        return None if sample.done is None else sample.done
    return sample.busy != "true"  # aria_busy


def fast_fire(samples: list[Sample], signal: str, confirm_ms: int) -> float | None:
    """When the provider's fast end would fire (copilot_web, `await_reply`): the signal seen
    busy, then done without interruption for `confirm_ms`, with the reply as the provider
    reads it unchanged for `confirm_ms` too."""
    seen_busy, done_since, text_since, previous = False, None, 0.0, object()
    for s in samples:
        state = fast_state(s, signal)
        if state is False and s.turn:  # busy before the reply exists is not the reply's
            seen_busy, done_since = True, None
        elif state is False:
            done_since = None
        elif state is True and seen_busy and done_since is None:
            done_since = s.t_ms
        if s.reply_digest != previous:
            previous, text_since = s.reply_digest, s.t_ms
        if (s.reply_digest is not None and s.has_text and done_since is not None
                and s.t_ms - max(done_since, text_since) >= confirm_ms):
            return s.t_ms
    return None


def analyse_fast(samples: list[Sample], locators: Locators, *, late_digest: str | None = None,
                 mode: str = "auto") -> dict:
    """Each fast-end rule against the truth of this change: the marker is in the reply and the
    reply, as the provider reads it, never changes again (anything appended later counts,
    unlike the truth of `measure`).

    A rule is early (review 2026-11-28, 1c and 1d) when it fired before that truth, when its
    signal went busy again at any time after it fired, or when the reply it would have
    returned differs from the reply read LATE_READ_S later (`late_digest`)."""
    last = samples[-1] if samples else None
    truth = stable_since(samples, "reply_digest") if last and last.has_marker else None
    late_changed = late_digest is not None and last is not None and late_digest != last.reply_digest
    rules = {}
    for signal in STRUCTURAL:
        if not applicable(signal, locators):
            continue
        for confirm in CONFIRM_WINDOWS_MS:
            fired = fast_fire(samples, signal, confirm)
            met = fired is not None and truth is not None
            early = met and (
                fired < truth
                or any(fast_state(s, signal) is False for s in samples if s.t_ms > fired)
                or (late_digest is not None
                    and next(s.reply_digest for s in samples if s.t_ms == fired) != late_digest))
            rules[f"{signal}+{confirm}"] = {
                # `fired` without `met`: it fired on a send whose end cannot be judged (no
                # marker in the read turn), so nobody can say it was not early there.
                "met": met, "early": early, "fired": fired is not None,
                "delay_ms": round(fired - truth) if met else None,
            }
    return {"truth_ms": round(truth) if truth is not None else None, "rules": rules,
            "resubmitted": bool(last and last.resubmitted), "late_changed": late_changed,
            "mode": mode}


def gave_up(samples: list[Sample], *, confirmed: bool) -> str | None:
    """Why a `speed` end send that has not settled may end before its deadline (tasks 11):
    `decoration` when the reply up to the marker has not changed for DECORATION_GIVE_UP_S and
    the text after the marker changed since; `quiet` when the read turn has no marker, the
    prompt left the editor, and for QUIET_GIVE_UP_S nothing sampled changed (turn counts,
    signals), nothing grew and nothing shows busy. Neither changes what the samples say about
    the rules: they are analysed as they are, and a send without its marker has no truth, so
    no rule is ever met on it."""
    last = samples[-1]
    if last.has_marker:
        content_since = stable_since(samples, "content_digest")
        if (last.t_ms - content_since >= DECORATION_GIVE_UP_S * 1000
                and stable_since(samples, "digest") > content_since):
            return "decoration"
        return None
    if not confirmed or last.t_ms < QUIET_GIVE_UP_S * 1000:
        return None
    window = [x for x in samples if x.t_ms >= last.t_ms - QUIET_GIVE_UP_S * 1000]

    def state(x: Sample) -> tuple:
        return (x.turns, x.turn, x.has_text, x.stop_visible, x.send_ready, x.done, x.busy)

    first = window[0]
    if (all(state(x) == state(first) for x in window) and last.stop_visible is not True
            and last.busy != "true" and max(x.text_len for x in window) <= first.text_len):
        return "quiet"
    return None


def last_change(samples: list[Sample], key: str) -> float | None:
    """When `key` last changed from one sample to the next; None if it never did."""
    at = None
    for previous, sample in zip(samples, samples[1:]):
        if getattr(sample, key) != getattr(previous, key):
            at = sample.t_ms
    return at


def fast_why(samples: list[Sample], signal: str, confirm_ms: int, truth: float | None) -> str:
    """Why a fast-end rule was not met on one send, in fixed words; `met` when it was."""
    states = [(x, fast_state(x, signal)) for x in samples]
    if all(state is None for _, state in states):
        return "never readable"
    busy = next((x.t_ms for x, state in states if state is False and x.turn), None)
    if busy is None:
        return "never busy with the reply on the page"
    if not any(state is True for x, state in states if x.t_ms > busy):
        return "busy, never done after"
    if fast_fire(samples, signal, confirm_ms) is None:
        return "done, but the provider's text never held still"
    if truth is None:
        return "fired, but no marker in the read turn at the end"
    return "met"


def early_why(samples: list[Sample], signal: str, confirm_ms: int, truth: float | None,
              late_digest: str | None) -> str:
    """Why a met rule was early (analyse_fast), in fixed words."""
    fired = fast_fire(samples, signal, confirm_ms)
    if fired is not None and truth is not None and fired < truth:
        return "fired before the reply held still"
    if fired is not None and any(fast_state(x, signal) is False for x in samples if x.t_ms > fired):
        return "busy again after it fired"
    return f"the read {LATE_READ_S:g} s later differs"


def end_detail(samples: list[Sample], locators: Locators, *, prompt: int, mode: str,
               before: int) -> dict:
    """What one end send says (tasks 11), in times, counts, lengths, booleans, fixed words and
    the structural path of DETAIL_JS: how it ended, when the read turn's text, its part up to
    the marker and the provider's read last changed, where the last change was, the final
    state of each signal and when it last changed, the assistant turns, the marker, and why
    each rule was or was not met. Never text."""
    last = samples[-1]
    text_at = last_change(samples, "digest")
    content_at = last_change(samples, "content_digest")
    recent = [x for x in samples if x.t_ms >= last.t_ms - DETAIL_WINDOW_MS]
    span_s = (last.t_ms - recent[0].t_ms) / 1000
    if not last.has_marker:
        where = "no marker in the read turn"
    elif text_at is None:
        where = "nothing changed"
    elif content_at is not None and content_at >= text_at:
        where = "up to the marker"
    else:
        where = "after the marker"
    changed = next((x for x in reversed(samples) if x.changed), None)
    truth = stable_since(samples, "reply_digest") if last.has_marker else None
    analysis = analyse_fast(samples, locators, late_digest=last.late_digest)
    rules = {}
    for signal in STRUCTURAL:
        if not applicable(signal, locators):
            continue
        for confirm in CONFIRM_WINDOWS_MS:
            why = fast_why(samples, signal, confirm, truth)
            if why == "met":
                if analysis["rules"][f"{signal}+{confirm}"]["early"]:
                    why = "early: " + early_why(samples, signal, confirm, truth, last.late_digest)
            rules[f"{signal}+{confirm}"] = why

    def rounded(value: float | None) -> int | None:
        return None if value is None else round(value)

    detail = {
        "prompt": prompt, "mode": mode, "end": last.ended or "deadline", "end_ms": round(last.t_ms),
        "text_last_change_ms": rounded(text_at), "content_last_change_ms": rounded(content_at),
        "reply_last_change_ms": rounded(last_change(samples, "reply_digest")),
        "where": where,
        "growth_cps": round((last.text_len - recent[0].text_len) / span_s, 1) if span_s else None,
        "changes_last_10s": sum(1 for a, b in zip(recent, recent[1:]) if a.digest != b.digest),
        "lengths": {"turn": last.text_len, "up_to_marker": last.content_len,
                    "provider": last.reply_len},
        "changed": ({"path": changed.changed, "control": changed.changed_control,
                     "live": changed.changed_live, "at_ms": round(changed.t_ms)}
                    if changed else None),
        "signals": {key: {"final": getattr(last, key), "last_change_ms": rounded(last_change(samples, key))}
                    for key in ("stop_visible", "send_ready", "done", "busy")},
        "turns": {"before": before, "end": last.turns, "min": min(x.turns for x in samples),
                  "max": max(x.turns for x in samples)},
        "read_turn": last.turn,
        "read_offset": last.read_offset,
        "moved": last.moved,
        "marker": {"read_turn": last.has_marker, "other_turns": last.marker_elsewhere,
                   "other_hyphens": last.marker_variant},
        "rules": rules,
    }
    if last.structure is not None:
        detail["structure"] = last.structure
    return detail


CHECK_PROMPTS = (5, 6)  # 1-based numbers in SPEED_PROMPTS: the long prompt and the search one
NOT_FIRED = {"met": False, "early": False, "fired": False, "delay_ms": None}


def judge_fast(rows: list[tuple[str, int | None, dict]], planned: int) -> tuple[list[str], list[str]]:
    """The modes a fast-end rule is valid in when present, and why it is not, in fixed words
    (D11 and the review of 99d55e7). `rows` are (mode, prompt, result) of every end send.

    On the whole run: every planned send made, never early, never fired where the end could
    not be judged (no marker in the read turn); otherwise no mode. Then in each mode: met on
    at least half of that mode's sends, and met (judged, not early) on each of the prompts
    5 and 6 the mode sent, at least one of them. Where the signal does not show, the
    provider ends by the stability window, as without the rule."""
    reasons = []
    if len(rows) != planned or planned <= 0:
        reasons.append("not every planned send was made")
    early = sum(r["early"] for _, _, r in rows)
    unjudged = sum(bool(r.get("fired", r["met"])) and not r["met"] for _, _, r in rows)
    if early:
        reasons.append("early")
    if unjudged:
        reasons.append(f"fired {unjudged} time(s) where the end could not be judged")
    whole_run = list(reasons)  # a reason of the whole run refuses the rule in every mode
    modes = []
    for mode in sorted({m for m, _, _ in rows}):
        mine = [(prompt, r) for m, prompt, r in rows if m == mode]
        met = sum(r["met"] for _, r in mine)
        why = []
        if met == 0 or 2 * met < len(mine):
            why.append("met on fewer than half")
        checked = [n for n in CHECK_PROMPTS if any(prompt == n for prompt, _ in mine)]
        if not checked:
            why.append("neither prompt 5 nor 6 sent")
        for n in checked:
            if not any(prompt == n and r["met"] and not r["early"] for prompt, r in mine):
                why.append(f"prompt {n} never met")
        if why:
            reasons += [f"{mode}: {w}" for w in why]
        else:
            modes.append(mode)
    return ([] if whole_run else modes), reasons


def summarise_fast(sends: list[dict], planned: int) -> dict:
    names = sorted({name for send in sends for name in send["rules"]})
    summary = {}
    for name in names:
        rows = [(send.get("mode", "auto"), (send.get("detail") or {}).get("prompt"),
                 send["rules"].get(name, NOT_FIRED)) for send in sends]
        results = [r for _, _, r in rows]
        delays = [r["delay_ms"] for r in results if r["met"] and not r["early"]]
        met, early = sum(r["met"] for r in results), sum(r["early"] for r in results)
        unjudged = sum(bool(r.get("fired", r["met"])) and not r["met"] for r in results)
        modes, reasons = judge_fast(rows, planned)
        summary[name] = {"met": met, "early": early, "unjudged": unjudged, "sends": len(results),
                         "planned": planned, "valid": bool(modes), "modes": modes,
                         "reasons": reasons,
                         "mean_delay_ms": round(statistics.fmean(delays)) if delays else None}
    return summary


def choose_fast(summary: dict, preferred: str | None = None) -> dict | None:
    """The valid rule that ends soonest after the truth; on a tie the one met on more sends,
    then the shorter window, then the signal `measure` already chose (`preferred`)."""
    valid = [name for name, s in summary.items() if s["valid"]]
    if not valid:
        return None
    best = min(valid, key=lambda n: (summary[n]["mean_delay_ms"] or 0, -summary[n]["met"],
                                     int(n.split("+")[1]), n.split("+")[0] != preferred))
    signal, confirm = best.split("+")
    return {"signal": signal, "confirm_ms": int(confirm)}


def fast_verdict(s: dict, *, only: bool = False) -> str:
    """One rule of the summary, in fixed words: the reasons are those of `judge_fast`. An
    `--only` run judges nothing, and says so."""
    counts = (f"met {s['met']}/{s['sends']}, early {s['early']}, mean delay "
              f"{s['mean_delay_ms']} ms")
    if only:
        return f"{counts} (--only: not judged)"
    reasons = s.get("reasons") or []
    if s["valid"]:
        return (f"valid when present ({counts}) in {', '.join(s['modes'])}"
                + (f"; not in {'; '.join(reasons)}" if reasons else ""))
    return f"not valid ({counts}" + (f"; {', '.join(reasons)}" if reasons else "") + ")"


class _ArmEvents:
    """What the provider reports during one arm question: counts and the identifier only."""

    def __init__(self) -> None:
        self.bound_id: str | None = None
        self.warnings = 0
        self.cut = False

    def bound(self, remote_ref: str) -> None:
        self.bound_id = remote_ref

    def warn(self, text: str) -> None:
        self.warnings += 1

    def truncated(self) -> None:
        self.cut = True


async def run_arm(probe: Probe, speed: TurnSpeed, questions: int, *,
                  headless: bool = False) -> list[dict]:
    """`questions` fixed prompts in one new conversation through the provider, held as a
    conversation does, with a window or without one. The reply is checked for its marker in
    memory and dropped: only the phases, the path, the end and counts are kept. Stops at the
    first question that is not answered whole: nothing is ever sent again."""
    profile = probe.settings.edge_profile or probe.settings.data_dir / "edge-profile"
    launcher = EdgeLauncher(probe.settings.data_dir, profile,
                            headless=headless or probe.settings.browser_headless)
    provider = CopilotWebProvider(probe.settings, launcher, speed=speed)
    rows: list[dict] = []
    session_id, remote, completed = uuid.uuid4(), None, 0
    await provider.open_resources()
    try:
        for number in range(questions):
            index = number % len(PROMPTS)
            events, sent = _ArmEvents(), []
            request = LLMRequest(request_id=uuid.uuid4(), session_id=session_id,
                                 prompt=PROMPTS[index], timeout_s=probe.settings.request_timeout_s,
                                 remote_ref=remote, completed_turns=completed)
            say(f"  question {number + 1}/{questions}")
            error, whole = None, False
            try:
                async with asyncio.timeout(request.timeout_s + 10):
                    text = await provider.ask(request, lambda: sent.append(True), events=events)
                whole = marker_of(index) in text and not events.cut
                del text  # never kept
            except (HarnessError, ProviderError, PlaywrightError, TimeoutError) as exc:
                error = type(exc).__name__
            timings = provider.last_timings
            rows.append({
                "question": number + 1, "prompt": index + 1, "error": error, "whole": whole,
                "outcome": timings.outcome if timings else "failed",
                "path": timings.path if timings else None,
                "declined": timings.declined if timings else None,
                "end": timings.end if timings else None,
                "phases_ms": dict(timings.phases_ms) if timings else {},
                "total_ms": timings.total_ms if timings else None,
                "sends": len(sent), "warnings": events.warnings,
                "early_endings": timings.early_endings if timings else 0,
                "same_conversation": remote is None or events.bound_id in (None, remote),
            })
            if error is not None or not whole:
                break
            remote = remote or events.bound_id
            completed += 1
    finally:
        await provider.close_resources()
    return rows


async def confirm_sends(planned: int) -> bool:
    """Ask the person before anything is sent (review 2026-11-28, 1d): True on Enter, False
    when the input is closed. Nothing is read but the key press."""
    say(f"speed will send at most {planned} fixed prompts to Copilot. Press Enter to start, "
        "or Ctrl+C to stop without sending anything.")
    line = await asyncio.to_thread(sys.stdin.readline)
    return line != ""


async def end_sends(page: Page, probe: Probe, locators: Locators, prompts: tuple[int, ...],
                    result: dict, *, label: str, mode: str = "auto",
                    measurement: UiMeasurement | None = None) -> bool:
    """The fixed prompts `prompts` (indices of SPEED_PROMPTS) in one new conversation, each
    sampled and read again LATE_READ_S later. In `deep` the measured selector chooses that mode
    first; False when it cannot be confirmed (nothing is sent then)."""
    say(f"end signals, {label}")
    await page.goto(probe.url)
    await wait_ready(page, locators, probe)
    await settle_page(page, probe.copilot_host, probe.settings.copilot_ready_timeout_s)
    await wait_ready(page, locators, probe)
    if await locators.user_turn.resolve(page).count():
        raise ProbeFailure("the new-chat address showed an existing conversation; "
                           "nothing was sent in it")
    if mode == "deep":
        assert measurement is not None and measurement.response_mode is not None
        others = tuple(s for s in (locators.composer, locators.send, locators.stop,
                                   locators.new_conversation) if s is not None)
        selector = _ModeSelector(page, measurement.response_mode, others)
        try:
            shown = await selector.select(ResponseMode.DEEP)
        except HarnessError:
            shown = None
        if shown is not ResponseMode.DEEP:
            say("  deep could not be confirmed: nothing is sent in deep")
            return False
    for number, index in enumerate(prompts):
        say(f"  send {number + 1}/{len(prompts)}")
        samples = await sample_send(page, locators, SPEED_PROMPTS[index], marker_of(index),
                                    provider_text=True, late_s=LATE_READ_S, detail=True)
        analysis = analyse_fast(samples, locators, mode=mode, late_digest=samples[-1].late_digest)
        analysis["detail"] = end_detail(samples, locators, prompt=index + 1, mode=mode,
                                        before=samples[-1].turns_before)
        say(f"    ended: {analysis['detail']['end']} at {samples[-1].t_ms / 1000:.1f} s")
        result["end_sends"].append(analysis)
    return True


def only_sends(only: tuple[int, ...], *, rounds: int) -> int:
    """Every send of `speed --only`: the chosen prompts in `rounds` new conversations."""
    return rounds * len(only)


async def step_speed_only(probe: Probe, result: dict, measurement: UiMeasurement) -> None:
    """`speed --only` (tasks 11): the chosen fixed end-signal prompts, in auto, sampled and
    explained like those of a full run, without deep and without the variants. A diagnostic
    run: it never proposes a rule and never writes to ui.json."""
    locators = measurement.locators
    only = probe.only or ()
    result["only"] = [index + 1 for index in only]
    planned = only_sends(only, rounds=probe.rounds)
    result["sends_planned"] = result["end_sends_planned"] = planned
    say(f"speed --only: {planned} fixed sends: prompt(s) {', '.join(map(str, result['only']))} "
        f"in {probe.rounds} new conversation(s); no deep, no variants, nothing written to ui.json")
    if not await confirm_sends(planned):
        raise ProbeFailure("not confirmed: nothing was sent")
    async with probe.launcher().open() as context:
        result.setdefault("edge_version", edge_version(context))
        page = first_page(context)
        for number in range(probe.rounds):
            await end_sends(page, probe, locators, only, result,
                            label=f"conversation {number + 1}/{probe.rounds}")
    result["fast_rules"] = summarise_fast(result["end_sends"], planned)


async def step_speed(probe: Probe, result: dict) -> None:
    """End signals with the fixed prompts, then `questions` fixed prompts with the
    optimisations off and as many with them on, through the provider (D5 of the change).
    The number of sends is said, and the person presses Enter, before anything is sent."""
    measurement = load_measurement(probe.settings.data_dir)  # complete, or it says what is missing
    locators = measurement.locators
    result["locators"] = locators.model_dump(mode="json", exclude_none=True)
    result["rounds"] = probe.rounds
    if probe.only:
        await step_speed_only(probe, result, measurement)
        return
    questions = probe.questions
    deep = deep_measured(measurement)
    result["questions"] = questions
    result["skip_headless"] = probe.skip_headless
    result["sends_planned"] = speed_sends(questions, rounds=probe.rounds,
                                          headless=not probe.skip_headless, deep=deep)
    result["end_sends_planned"] = probe.rounds * len(SPEED_PROMPTS) + (len(DEEP_PROMPTS) if deep else 0)
    say(f"speed: {result['sends_planned']} fixed sends in all: {result['end_sends_planned']} for "
        f"the end signals ({probe.rounds} x {len(SPEED_PROMPTS)}"
        + (f" + {len(DEEP_PROMPTS)} in deep" if deep else "") + "; each round in two new "
        f"conversations, prompts 1-4 and prompts 5-6), {questions} per variant")
    if not await confirm_sends(result["sends_planned"]):
        raise ProbeFailure("not confirmed: nothing was sent")
    async with probe.launcher().open() as context:
        result.setdefault("edge_version", edge_version(context))
        page = first_page(context)
        for number in range(probe.rounds):
            for prompts in END_CONVERSATIONS:
                await end_sends(page, probe, locators, prompts, result,
                                label=f"round {number + 1}/{probe.rounds}, prompts "
                                      f"{prompts[0] + 1}-{prompts[-1] + 1}")
        if deep and not await end_sends(page, probe, locators, DEEP_PROMPTS, result,
                                        label="in deep", mode="deep", measurement=measurement):
            result["end_sends_planned"] -= len(DEEP_PROMPTS)
            result["deep"] = "not confirmed"
    summary = summarise_fast(result["end_sends"], result["end_sends_planned"])
    result["fast_rules"] = summary
    chosen = choose_fast(summary, measurement.end_signal.name if measurement.end_signal else None)
    fast = None
    if chosen is not None:
        # Only the modes where the rule passed (review of 99d55e7): never one it was not met in.
        chosen["modes"] = summary[f"{chosen['signal']}+{chosen['confirm_ms']}"]["modes"]
        fast = FastEnd(**chosen, sends=len(result["end_sends"]), measured_at=now_iso())
    result["fast_end_candidate"] = chosen
    on = TurnSpeed(reuse_tab=True, fast_end=fast)
    arms = [arm for arm in ARMS if not (arm == "headless" and probe.skip_headless)]
    for arm, speed in zip(arms, (TurnSpeed(), on, on), strict=False):
        say(f"questions: {arm}" + (" (optimisations on, without a window)" if arm == "headless" else ""))
        result["arms"][arm] = await run_arm(probe, speed, questions, headless=arm == "headless")
        if not whole_arm(result["arms"][arm], questions):
            break  # the page misbehaves: no further arm is run


def whole_arm(rows: list[dict], questions: int) -> bool:
    return len(rows) == questions and all(
        r["error"] is None and r["whole"] and r["outcome"] == "answered" and r["sends"] == 1
        and r["same_conversation"] for r in rows)


def finish_speed(result: dict) -> None:
    """What the run measured, and what of it goes into ui.json: a fast end only if its rule
    was never early and every answer of both arms came whole; tab reuse only if every
    follow-up question of the second arm took it and came whole."""
    if result.get("only"):
        # A diagnostic run (tasks 11): fewer sends than a rule needs, no variants. It never
        # writes, so it never removes what a full run wrote either.
        ends = len(result.get("end_sends") or [])
        result["sends_used"] = ends
        result["write"] = {}
        result["missing"] = [] if ends == result.get("end_sends_planned") else ["end_sends"]
        result["complete"] = not result["missing"]
        return
    questions = result.get("questions") or SPEED_QUESTIONS
    arms = result.get("arms") or {}
    off, on = arms.get("off") or [], arms.get("on") or []
    both = whole_arm(off, questions) and whole_arm(on, questions)
    ends = len(result.get("end_sends") or [])
    headless = arms.get("headless") or []
    result["sends_used"] = ends + sum(r["sends"] for r in off + on + headless)
    # Without a window: a time only when every question came whole, as with one. Otherwise
    # the page behaved differently (a sign-in or verification page, never ready, another
    # structure): the provider refused, and the run says so instead of a time.
    if result.get("skip_headless"):
        result["headless"] = "skipped (--skip-headless)"
    elif not both:
        result["headless"] = "not run"
    elif whole_arm(headless, questions):
        result["headless"] = "usable"
    else:
        reasons = sorted({r["error"] or r["outcome"] for r in headless if not r["whole"]})
        result["headless"] = "not usable (" + (", ".join(reasons) or "not run") + ")"
    write: dict = {}
    # A fast end the provider itself found early in a question of the arms is not written
    # either (review 2026-11-28, 1c).
    early = sum(r.get("early_endings", 0) for r in on + headless)
    result["early_endings"] = early
    if both and early == 0 and result.get("fast_end_candidate") \
            and ends == result.get("end_sends_planned"):
        write["fast_end"] = result["fast_end_candidate"] | {"sends": ends, "measured_at": result["measured_at"]}
    if both and questions >= 2 and all(r["path"] == "reuse" for r in on[1:]):
        write["tab_reuse"] = {"questions": questions - 1, "measured_at": result["measured_at"]}
    result["write"] = write
    missing = []
    if ends < (result.get("end_sends_planned") or 0):
        missing.append("end_sends")
    if not both:
        missing.append("questions")
    result["missing"] = missing
    result["complete"] = not missing


def add_turn_speed(out_dir: Path, data_dir: Path, result: dict) -> str:
    """Write what `speed` measured into ui.json, the old one kept dated. A rule or a reuse the
    run did not confirm is removed: the provider then takes the old path."""
    target = measurement_path(data_dir)
    if not target.is_file():
        return "no ui.json yet: measure first"
    data = json.loads(target.read_text(encoding="utf-8"))
    current = UiMeasurement.model_validate(data).locators.model_dump(mode="json", exclude_none=True)
    if current != result.get("locators"):
        return "not written: ui.json changed its locators during the run"
    write = result.get("write") or {}
    data["fast_end"] = write.get("fast_end")
    data["tab_reuse"] = write.get("tab_reuse")
    final = UiMeasurement.model_validate(data)
    dated = datetime.fromtimestamp(target.stat().st_mtime, UTC).strftime("%Y%m%dT%H%M%SZ")
    target.replace(out_dir / f"ui-{dated}.json")
    write_json(out_dir, MEASUREMENT_FILE, final.model_dump(mode="json"))
    names = [name for name in ("fast_end", "tab_reuse") if write.get(name)]
    return "written (" + (", ".join(names) or "neither optimisation confirmed") + ")"


def turn_speed_of(out_dir: Path, locators: dict) -> dict:
    """The entries of the latest complete `speed` step, if it measured these very locators."""
    found = latest(out_dir, "speed")
    if not found or not found.get("complete") or found.get("locators") != locators:
        return {}
    write = found.get("write") or {}
    return {name: write[name] for name in ("fast_end", "tab_reuse") if write.get(name)}


def median_or_none(values: list[int]) -> int | None:
    return round(statistics.median(values)) if values else None


def _secs(ms: float | None) -> str:
    return "never changed" if ms is None else f"{ms / 1000:.1f} s"


def _yes(value: object) -> str:
    return "-" if value is None else ("yes" if value is True else "no" if value is False else str(value))


def structure_lines(structure: dict) -> list[str]:
    """What follows the user turn of a send that read no turn: names and counts only."""
    lines = [f"  no new turn: user turns {_yes(structure['user_turns'])} (new one found: "
             f"{_yes(structure['new_user_turn'])}), assistant turns "
             f"{_yes(structure['assistant_turns'])}; what follows the user turn (tags, roles, "
             "attribute names, counts):"]
    for e in structure["after_user"]:
        lines.append(f"    after the user turn, level {_yes(e['level'])}: {e['name']} "
                     f"{{{', '.join(e['attrs'])}}}: {_yes(e['elements'])} elements, "
                     f"{_yes(e['chars'])} chars, assistant turns in it {_yes(e['assistant_turns'])}")
    if not structure["after_user"]:
        lines.append("    after the user turn: nothing")
    return lines


def send_detail_lines(number: int, d: dict, locators: dict | None = None) -> list[str]:
    """The summary lines of one end send (tasks 11): one line always; when it did not settle
    or a rule was not met, what kept changing, the signals and why each rule failed."""
    m, turns = d["marker"], d["turns"]
    offset = "no reply" if d.get("read_offset") is None else f"{d['read_offset']:+d}"
    lines = [
        f"end send {number} (prompt {d['prompt']}, {d['mode']}): {d['end']} at "
        f"{d['end_ms'] / 1000:.1f} s; marker in the read turn: {_yes(m['read_turn'])} (other new "
        f"turns with it: {m['other_turns']}, other hyphens: {_yes(m['other_hyphens'])}); turns "
        f"{turns['before']} -> {turns['end']} (min {turns['min']}, max {turns['max']}); "
        + ("" if d.get("read_turn", True) else "no new turn was read; ")
        + f"reply index vs turns before: {offset}"
        + (f"; reply moved while read: {d['moved']}" if d.get("moved") else "")]
    if (structure := d.get("structure")) is not None:
        lines += structure_lines(structure)
    failed = {name: why for name, why in d["rules"].items() if why != "met"}
    if d["end"] == "settled" and not failed:
        return lines
    lengths = d["lengths"]
    lines.append(
        f"  text of the read turn: last change {_secs(d['text_last_change_ms'])}, {d['where']}; "
        f"{d['growth_cps']} chars/s and {d['changes_last_10s']} changes in the last "
        f"{DETAIL_WINDOW_MS // 1000} s; up to the marker: last change "
        f"{_secs(d['content_last_change_ms'])}; provider's read: last change "
        f"{_secs(d['reply_last_change_ms'])}; lengths: turn {lengths['turn']}, up to the marker "
        f"{lengths['up_to_marker']}, provider {lengths['provider']}")
    changed = d.get("changed")
    lines.append("  last change in: " + (
        f"{changed['path']} (control {_yes(changed['control'])}, live region "
        f"{_yes(changed['live'])}) at {_secs(changed['at_ms'])}" if changed else "-"))
    sig = d["signals"]
    busy_of = "busy region" if (locators or {}).get("busy_region") else "turn"
    lines.append(
        "  signals at the end: "
        + ", ".join(f"{label} {_yes(sig[key]['final'])} (last change {_secs(sig[key]['last_change_ms'])})"
                    for label, key in (("stop visible", "stop_visible"), ("send ready", "send_ready"),
                                       ("done control", "done"), (f"aria-busy ({busy_of})", "busy"))))
    if failed:
        grouped: dict[str, list[tuple[str, str]]] = {}
        for name, why in d["rules"].items():
            grouped.setdefault(name.split("+")[0], []).append((name, why))
        parts = []
        for signal, entries in grouped.items():
            whys = {why for _, why in entries}
            if whys == {"met"}:
                continue
            if len(whys) == 1:
                parts.append(f"{signal}: {whys.pop()}")
            else:
                parts += [f"{name}: {why}" for name, why in entries]
        lines.append("  rules: " + "; ".join(parts))
    return lines


def speed_lines(result: dict) -> list[str]:
    """The phase table of both arms (medians of the follow-up questions) and the counts; for
    every end send, its line (tasks 11)."""
    only = result.get("only")
    lines = [f"sends: {result.get('sends_used')} used of {result.get('sends_planned')} planned "
             + (f"(--only: prompt(s) {', '.join(map(str, only))}; no variants)" if only else
                f"({result.get('end_sends_planned')} for the end signals, {result.get('questions')} "
                "questions per arm)")]
    if not only:
        lines.append(f"early endings in the questions (fast end found early, reply kept whole): "
                     f"{result.get('early_endings', 0)}")
    lines.append("end-signal sends whose reply changed after it settled (read again "
                 f"{LATE_READ_S:.0f} s later): "
                 f"{sum(bool(s.get('late_changed')) for s in result.get('end_sends') or [])}")
    for name, s in (result.get("fast_rules") or {}).items():
        lines.append(f"  fast end {name} ms: {fast_verdict(s, only=bool(only))}")
    chosen = result.get("fast_end_candidate")
    if only:
        lines.append("fast end chosen: none (--only never proposes one)")
    else:
        lines.append("fast end chosen: " + (f"{chosen['signal']} + {chosen['confirm_ms']} ms" if chosen
                                            else "none (the stability window stays)"))
    for number, send in enumerate(result.get("end_sends") or [], start=1):
        if send.get("detail"):
            lines += send_detail_lines(number, send["detail"], result.get("locators"))
    if only:
        lines.append("to ui.json: nothing (--only)")
        return lines
    arms = result.get("arms") or {}
    follow = {arm: rows[1:] for arm, rows in arms.items()}
    usable = result.get("headless") == "usable"
    lines.append(f"{'phase (ms, median of questions 2..N)':<40}{'off':>8}{'on':>8}{'headless':>10}")
    for phase in (*PHASES, "total"):
        cells = []
        for arm in ARMS:
            if arm == "headless" and not usable:
                cells.append("n/a")
                continue
            rows = follow.get(arm) or []
            values = [r["total_ms"] if phase == "total" else r["phases_ms"][phase]
                      for r in rows if r.get("total_ms") is not None
                      and (phase == "total" or phase in r["phases_ms"])]
            value = median_or_none(values)
            cells.append("-" if value is None else str(value))
        if cells[:2] != ["-", "-"] or phase == "total":
            lines.append(f"  {phase:<38}{cells[0]:>8}{cells[1]:>8}{cells[2]:>10}")
    lines.append(f"headless: {result.get('headless')}")
    for arm in ARMS:
        rows = arms.get(arm) or []
        if arm == "headless" and not usable:
            continue  # no time for a variant that did not work: the line above says why
        firsts = rows[0]["total_ms"] if rows else None
        lines.append(
            f"{arm}: answered whole {sum(1 for r in rows if r['whole'])}/{result.get('questions')}"
            f"  first question {firsts} ms  paths {[r['path'] for r in rows]}"
            f"  ends {[r['end'] for r in rows]}  declined {[r['declined'] for r in rows]}")
    write = result.get("write") or {}
    lines.append("to ui.json: " + (", ".join(sorted(write)) or "nothing"))
    return lines


# -- results ------------------------------------------------------------------------------------


def finish_measure(result: dict) -> None:
    planned = result.get("sends_planned") or CONVERSATIONS * len(PROMPTS)
    summary = summarise_signals(result["sends"], planned)
    result["signals"] = summary
    signal, stability = choose_signal(summary)
    result["end_signal"] = signal.model_dump(mode="json", exclude_none=True) if signal else None
    result["stability_window_ms"] = stability
    truths = [s["truth_ms"] for s in result["sends"] if s["truth_ms"] is not None]
    result["longest_response_ms"] = max(truths) if truths else None
    result["max_prompt_chars"] = max_accepted(result["sizes"])
    if result["startup_ms"] and result["longest_response_ms"]:
        seconds = max(result["startup_ms"]) / 1000 + 2 * result["longest_response_ms"] / 1000
        result["recommended_timeout_s"] = math.ceil(seconds)
    else:
        result["recommended_timeout_s"] = None
    missing = []
    if len(result["sends"]) < planned:
        missing.append("sends")
    if signal is None:
        missing.append("end_signal")
    if stability is None:
        missing.append("stability_window_ms")
    if result.get("conversation_ref") is None:
        missing.append("conversation_ref")
    if result.get("identity_recoverable") is None or len(result["turns_visible_after_reopen"]) < CONVERSATIONS:
        missing.append("identity_recoverable")
    if result["max_prompt_chars"] is None:
        missing.append("max_prompt_chars")
    result["missing"] = missing
    result["complete"] = not missing


def finish_login_state(result: dict) -> None:
    measured = result.get("state") in ("login_host", "login_indicator") and (
        result.get("login_hosts") or result.get("indicator_seen")
    )
    result["missing"] = [] if measured else ["login"]
    result["complete"] = bool(measured)


def code_language_of(out_dir: Path) -> dict:
    """The locator of the latest complete `code-language` step, as a locators entry."""
    found = latest(out_dir, "code-language")
    if found and found.get("complete") and found.get("code_language"):
        return {"code_language": found["code_language"]}
    return {}


def assemble(out_dir: Path) -> tuple[UiMeasurement | None, str]:
    """Build `ui.json` from the latest measure and login-state results; write it if complete."""
    measure, login_state = latest(out_dir, "measure"), latest(out_dir, "login-state")
    if measure is None or "locators" not in measure:
        return None, "no measure result yet"
    sizes = latest(out_dir, "sizes")
    max_chars = measure.get("max_prompt_chars")
    if max_chars is None and sizes and sizes.get("complete"):
        max_chars = sizes.get("max_prompt_chars")  # measured alone, with the same locators
    login = None
    if login_state and login_state.get("complete"):
        login = LoginShape(
            hosts=tuple(login_state.get("login_hosts") or ()),
            indicator_seen=bool(login_state.get("indicator_seen")),
        )
    data = {
        "schema_version": SCHEMA_VERSION,
        "complete": False,
        "missing": [p for p in measure.get("missing", []) if p == "sends"],
        "measured_at": measure["measured_at"],
        "edge_version": measure.get("edge_version"),
        "platform": measure.get("platform"),
        "locators": measure["locators"] | code_language_of(out_dir),
        "conversation_ref": measure.get("conversation_ref"),
        "identity_recoverable": measure.get("identity_recoverable"),
        "turns_visible_after_reopen": measure.get("turns_visible_after_reopen", []),
        "turns_sent_per_conversation": measure.get("turns_sent_per_conversation"),
        "end_signal": measure.get("end_signal"),
        "stability_window_ms": measure.get("stability_window_ms"),
        "max_prompt_chars": max_chars,
        "startup_ms": measure.get("startup_ms", []),
        "longest_response_ms": measure.get("longest_response_ms"),
        "recommended_timeout_s": measure.get("recommended_timeout_s"),
        "login": login.model_dump(mode="json") if login else None,
    } | response_mode_of(out_dir) | turn_speed_of(out_dir, measure["locators"])
    draft = UiMeasurement.model_validate(data)
    missing = draft.missing_parts()
    if missing:
        return draft, f"not written: missing {', '.join(missing)}"
    final = UiMeasurement.model_validate(data | {"complete": True, "missing": []})
    target = out_dir / MEASUREMENT_FILE
    if target.exists():
        dated = datetime.fromtimestamp(target.stat().st_mtime, UTC).strftime("%Y%m%dT%H%M%SZ")
        target.replace(out_dir / f"ui-{dated}.json")
    write_json(out_dir, MEASUREMENT_FILE, final.model_dump(mode="json"))
    return final, "written"


# -- summary: the only thing to paste back -------------------------------------------------------


def discovery_lines(d: dict) -> list[str]:
    """Discovery facts: methods, booleans, counts and kinds of locator, never a selector."""
    if "stopped" in d:
        return [f"discovery: stopped ({d['stopped']})"]
    ref = d.get("conversation_ref")
    shape = f"{ref['kind']} {ref.get('index', ref.get('param'))}" if ref else "none"
    kinds = d.get("locator_kinds") or {}
    return [
        f"discovery: sends {d.get('sends')}  send_with: {d.get('send_with')}  "
        f"send button: {yes_no(d.get('send_button_found'))}  "
        f"editor: {d.get('editor_kind')}{' with paragraph' if d.get('editor_has_paragraph') else ''}"
        f" (visible editors {d.get('editors_visible')})",
        f"  user echo: {yes_no(d.get('user_echo_found'))}  user turn level: "
        f"{d.get('user_turn_level')}  assistant turn level: {d.get('assistant_turn_level')}  "
        f"echo_ms: {d.get('echo_ms')}  answer_seen_ms: {d.get('answer_seen_ms')}",
        f"  end candidates: stop {yes_no(d.get('stop_found'))}, done control "
        f"{yes_no(d.get('done_control_found'))}, aria-busy {yes_no(d.get('busy_found'))}  "
        f"controls appeared: {d.get('controls_appeared')}",
        f"  new conversation: candidates {d.get('new_chat_candidates')}, verified "
        f"{yes_no(d.get('new_chat_verified'))}  conversation ref: {shape}",
        "  locator kinds: " + (", ".join(f"{k} {v}" for k, v in kinds.items()) or "none"),
        f"  user hits per send: {d.get('user_hits')}  user levels: {d.get('user_levels')}  "
        f"matches per level after send two: {d.get('user_level_counts')}",
        f"  new conversation tried: {d.get('new_chat_tried')}",
        f"  conversation id in URL after send: {d.get('id_in_url_after_send_ms')} ms  "
        f"reply start (stop shown): {d.get('reply_start_after_send_ms')} ms  "
        f"reply end: {d.get('reply_end_after_send_ms')} ms",
        f"  missing: {', '.join(d.get('missing') or []) or 'nothing'}",
    ]


def size_line(result: dict) -> str:
    def one(entry: dict) -> str:
        if entry["accepted"]:
            return f"{entry['chars']}:ok"
        if entry["editor_chars"] != entry["chars"]:
            return f"{entry['chars']}:editor {entry['editor_chars']}"
        return f"{entry['chars']}:no reply"

    sizes = ", ".join(one(entry) for entry in result.get("sizes", []))
    return f"P6 prompt sizes: {sizes or 'none'}  max accepted: {result.get('max_prompt_chars')}"


def yes_no(value: bool | None) -> str:
    return "not measured" if value is None else ("yes" if value else "no")


def print_summary(step: str, result: dict, ui_status: str | None) -> None:
    lines = [
        "",
        "---- copilot probe summary (paste only this) ----",
        f"step: {step}  complete: {'yes' if result.get('complete') else 'no'}"
        + (f"  missing: {', '.join(result['missing'])}" if result.get("missing") else "")
        + ("  INTERRUPTED" if result.get("interrupted") else "")
        + (f"  error: {result['error']}" if result.get("error") else ""),
        f"edge: {result.get('edge_version') or '?'}  platform: {result['platform']}  "
        f"python: {result['python']}",
    ]
    if step == "code-language":
        lines.append(
            f"assistant turns: {result.get('assistant_turns')}  textboxes on the page: "
            f"{result.get('page_textboxes')}  code boxes: {result.get('code_boxes')}  with header: "
            f"{result.get('code_boxes_with_header')}  with a language label: "
            f"{result.get('code_boxes_with_language_label')}"
        )
        lines.append(
            f"locator: {'test_id' if result.get('code_language') else 'none'}  fences with a "
            f"language: {result.get('fences_with_language')} (without the locator: "
            f"{result.get('fences_with_language_without_locator')})  checked: "
            f"{yes_no(result.get('checked'))}"
        )
    if step == "response-mode":
        selector = result.get("selector") or {}
        lines.append(
            f"response mode: {result.get('mode_status') or 'not measured'}  lists open: "
            f"{selector.get('lists')}  openers: {selector.get('openers')}  options: "
            f"{len(selector.get('options') or [])}  mapped: {', '.join(result.get('mapped') or []) or '-'}"
        )
        lines.append(
            f"  readback: {(result.get('response_mode') or {}).get('readback') or '-'}  "
            f"locators of the opener tried: {len(result.get('triggers_tried') or [])}  "
            f"URL changed: {yes_no(result.get('url_changed_on_select'))}  turns changed: "
            f"{yes_no(result.get('turns_changed_on_select'))}  left as found: "
            f"{yes_no(result.get('restored'))}"
        )
    if step == "login":
        lines.append(
            f"P1 controllable: {yes_no(result.get('controllable'))}  "
            f"launch_ms: {result.get('launch_ms')}  first_load_ms: {result.get('first_load_ms')}  "
            f"confirmed_by_person: {result.get('confirmed_by_person')}"
        )
        if "ready_on_configured_host" in result:
            lines.append(
                f"ready page: on configured host {yes_no(result['ready_on_configured_host'])}  "
                f"path segments {result.get('ready_path_segments')}  "
                f"ready path {result.get('ready_path') or 'not a plain word'}  "
                f"signed-out hints {result.get('ready_signed_out_hints')}"
            )
    if result.get("discovery"):
        lines += discovery_lines(result["discovery"])
    if result.get("missing_locators"):
        lines.append(f"locators missing: {', '.join(result['missing_locators'])}")
    if step == "measure":
        lines.append(f"sends measured: {len(result['sends'])}/{result.get('sends_planned')}  "
                     f"key press lost and repeated: {sum(1 for s in result['sends'] if s.get('resubmitted'))}  "
                     f"never left the editor: {sum(1 for s in result['sends'] if not s.get('sent_confirmed', True))}")
        for name, s in (result.get("signals") or {}).items():
            lines.append(
                f"  {name}: {'VALID' if s['valid'] else 'not valid'} "
                f"(met {s['met']}/{s['sends']}, early {s['early']}, mean delay {s['mean_delay_ms']} ms)"
            )
        lines.append(f"P4 chosen end signal: {result.get('end_signal')}  "
                     f"stability window: {result.get('stability_window_ms')} ms")
        ref = result.get("conversation_ref")
        lines.append(f"P2 reference in URL: {'yes (' + ref['kind'] + ')' if ref else 'no'}  "
                     f"identity recoverable: {result.get('identity_recoverable')}  "
                     f"reopened from the id alone: {result.get('reopened_from_identifier')}"
                     f"/{len(result.get('turns_visible_after_reopen') or [])}")
        firsts = [s for s in result["sends"] if s.get("prompt") == 1]
        lines.append(
            "P2 id in URL after first send (ms): "
            f"{[s.get('id_in_url_ms') for s in firsts]}  first reply text (ms): "
            f"{[s.get('first_text_ms') for s in firsts]}"
        )
        lines.append(f"P3 user turns visible after reopen: {result.get('turns_visible_after_reopen')} "
                     f"of {result.get('turns_sent_per_conversation')} sent")
        startups = result.get("startup_ms") or []
        if startups:
            lines.append(f"P7 start-up to composer ready: median {round(statistics.median(startups))} ms, "
                         f"max {max(startups)} ms (n={len(startups)})")
        lines.append(f"longest response: {result.get('longest_response_ms')} ms  "
                     f"recommended HARNESS_REQUEST_TIMEOUT_S: {result.get('recommended_timeout_s')}")
        lines.append(size_line(result))
    if step == "sizes":
        lines.append(size_line(result))
    if step == "login-state":
        lines.append(f"P5 empty profile ends as: {result.get('state')}  "
                     f"login hosts seen: {len(result.get('login_hosts') or [])}  "
                     f"indicator seen: {result.get('indicator_seen')}")
    if step == "structure":
        lines.append(f"signed-out hints: {result.get('signed_out_hints')}  "
                     f"on Copilot host: {yes_no(result.get('on_copilot_host'))}  "
                     f"startup_ms: {result.get('startup_ms')}  "
                     f"path segments: {result.get('path_segments')}  "
                     f"structure lines: {result.get('structure_lines')}")
        counts = result.get("counts") or {}
        lines.append("visible: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    if step == "speed":
        lines += speed_lines(result)
    if ui_status is not None:
        lines.append(f"ui.json: {ui_status}")
    lines.append("---- end of summary ----")
    print("\n".join(lines), flush=True)


# -- entry point --------------------------------------------------------------------------------

STEPS: dict[str, Callable] = {
    "login": step_login,
    "measure": step_measure,
    "login-state": step_login_state,
    "structure": step_structure,
    "discover": step_discover,
    "sizes": step_sizes,
    "code-language": step_code_language,
    "response-mode": step_response_mode,
    "speed": step_speed,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="copilot_probe.py",
        description="Measure Copilot Web with fixed synthetic prompts. Accepts no prompt.",
    )
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("login", help="open the dedicated profile and sign in by hand")
    steps.add_parser("measure", help="timed sends, reopening and prompt sizes")
    steps.add_parser("login-state", help="what an expired login looks like (empty profile)")
    steps.add_parser("structure", help="sanitised page structure, no text; sends nothing")
    steps.add_parser("discover", help="find the controls by behaviour (two fixed sends)")
    steps.add_parser("sizes", help="only the prompt sizes (P6), with the measured locators")
    code = steps.add_parser(
        "code-language", help="which element of a code block holds its language; sends nothing")
    code.add_argument("--session", required=True,
                      help="a session whose conversation already shows a code block")
    steps.add_parser(
        "response-mode",
        help="the response-mode selector, with the person; chooses modes, sends nothing")
    speed_help = (
        "end signals, then the questions with the optimisations off and on, with and without "
        f"a window ({speed_sends(SPEED_QUESTIONS)} fixed sends by default, "
        f"{speed_sends(SPEED_QUESTIONS, deep=True)} with deep measured; the smallest run that "
        "still writes the rules: --rounds 1 --questions 2 --skip-headless, "
        f"{speed_sends(2, rounds=1, headless=False)} sends, "
        f"{speed_sends(2, rounds=1, headless=False, deep=True)} with deep). The number of sends "
        "is said, and Enter awaited, before anything is sent")
    speed = steps.add_parser("speed", help=speed_help, description=speed_help)
    speed.add_argument("--questions", type=questions_arg, default=SPEED_QUESTIONS,
                       help=f"questions per variant, 2 to {SPEED_QUESTIONS} (default {SPEED_QUESTIONS})")
    speed.add_argument("--rounds", type=int, choices=(1, 2), default=None,
                       help=f"rounds of the {len(SPEED_PROMPTS)} fixed end-signal prompts, "
                            "each in two new conversations (prompts 1-4, then 5 and 6) "
                            f"(default {SPEED_CONVERSATIONS}; with --only, new conversations "
                            "with the chosen prompts, default 1)")
    speed.add_argument("--only", type=only_arg, default=None, metavar="N[,N...]",
                       help=f"only these fixed end-signal prompts, by number (1 to "
                            f"{len(SPEED_PROMPTS)}, e.g. 5,6), once in each of --rounds new "
                            "conversations, in auto: no deep, no variants. Prints why each "
                            "send ended; writes nothing to ui.json. The number of sends is said, "
                            "and Enter awaited, before anything is sent")
    speed.add_argument("--skip-headless", action="store_true",
                       help="leave out the variant without a window (it never writes to ui.json)")
    return parser


def only_arg(raw: str) -> tuple[int, ...]:
    """`--only 5,6`: numbers of SPEED_PROMPTS, each once, in the order given (0-based)."""
    chosen: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part.isdigit() or not 1 <= int(part) <= len(SPEED_PROMPTS):
            raise argparse.ArgumentTypeError(
                f"prompt numbers from 1 to {len(SPEED_PROMPTS)}, separated by commas")
        if int(part) - 1 not in chosen:
            chosen.append(int(part) - 1)
    return tuple(chosen)


def questions_arg(raw: str) -> int:
    if not raw.isdigit() or not 2 <= int(raw) <= SPEED_QUESTIONS:
        raise argparse.ArgumentTypeError(f"a whole number from 2 to {SPEED_QUESTIONS}")
    return int(raw)


def new_result(step: str) -> dict:
    result = {"step": step, "schema_version": SCHEMA_VERSION, "measured_at": now_iso()}
    result |= environment()
    if step == "measure":
        result |= {"sends": [], "startup_ms": [], "turns_visible_after_reopen": [], "sizes": []}
    if step == "speed":
        result |= {"end_sends": [], "arms": {}}
    return result


def current_settings() -> Settings:
    """The settings `ai-harness` uses: the same data folder and settings file."""
    return Settings.from_env(user_settings.effective_environ(
        os.environ, user_settings.home_folder()))


def main(argv: list[str] | None = None) -> int:
    setup_output()
    args = build_parser().parse_args(argv)  # anything extra is refused here, before a browser
    result = new_result(args.step)
    try:
        # change installable-command: the data folder and the address of the settings file,
        # as `ai-harness` uses them, so the probe and the command share one data folder.
        settings = current_settings()
        probe = Probe(settings, settings.require_copilot_url(), settings.data_dir / MEASUREMENT_DIR,
                      session=getattr(args, "session", None),
                      questions=getattr(args, "questions", SPEED_QUESTIONS),
                      rounds=getattr(args, "rounds", None)
                      or (1 if getattr(args, "only", None) else SPEED_CONVERSATIONS),
                      skip_headless=getattr(args, "skip_headless", False),
                      only=getattr(args, "only", None))
        ensure_unversionable(probe.out_dir)
    except HarnessError as exc:
        say(f"probe: error: {exc}")
        return EXIT_ERROR

    code = EXIT_OK
    try:
        run_browser(STEPS[args.step](probe, result))
    except KeyboardInterrupt:
        result["interrupted"] = True
        code = EXIT_INTERRUPTED
    except (HarnessError, MeasurementError) as exc:
        result["error"] = type(exc).__name__
        say(f"probe: error: {exc}")
        code = EXIT_ERROR
    except PlaywrightError as exc:
        result["error"] = type(exc).__name__
        say(f"probe: browser error: {sanitise_error(str(exc))}")
        code = EXIT_ERROR

    if args.step == "measure":
        finish_measure(result)
    elif args.step == "login-state":
        finish_login_state(result)
    elif args.step == "discover":
        missing = (result.get("discovery") or {}).get("missing")
        result["missing"] = list(missing) if missing is not None else ["discovery"]
        result["complete"] = not result["missing"]
        if result["missing"] and missing is not None and code == EXIT_OK:
            say(ask_for(result["missing"], probe.out_dir))
    elif args.step == "sizes":
        result["max_prompt_chars"] = max_accepted(result.get("sizes") or [])
        result["complete"] = result["max_prompt_chars"] is not None
        result["missing"] = [] if result["complete"] else ["max_prompt_chars"]
    elif args.step == "structure":
        result["complete"] = bool(result.get("structure_file"))
        result["missing"] = [] if result["complete"] else ["structure"]
    elif args.step == "code-language":
        result["complete"] = bool(result.get("code_language"))
        result["missing"] = [] if result["complete"] else ["code_language"]
    elif args.step == "response-mode":
        result["complete"] = bool(result.get("response_mode"))
        result["missing"] = [] if result["complete"] else ["response_mode"]
    elif args.step == "speed":
        finish_speed(result)
    else:
        result["complete"] = result.get("controllable") is True and bool(result.get("confirmed_by_person"))
        result["missing"] = [] if result["complete"] else ["login"]
    # A `speed --only` run is filed apart, so that nothing reads it as a full `speed` run.
    name = "speed-only" if result.get("only") else args.step
    write_json(probe.out_dir, f"probe-{name}-{stamp()}.json", result)
    ui_status = None
    if args.step in ("measure", "login-state", "sizes"):
        _, ui_status = assemble(probe.out_dir)
    elif args.step == "code-language" and result["complete"]:
        ui_status = add_code_language(probe.out_dir, probe.settings.data_dir, result["code_language"])
    elif args.step == "response-mode" and result["complete"]:
        ui_status = add_response_mode(probe.out_dir, probe.settings.data_dir, result["response_mode"])
    elif args.step == "speed" and result.get("only"):
        ui_status = "not written (--only runs only the chosen end-signal prompts)"
    elif args.step == "speed" and code == EXIT_OK:
        ui_status = add_turn_speed(probe.out_dir, probe.settings.data_dir, result)
    print_summary(args.step, result, ui_status)
    if code == EXIT_OK and not result["complete"]:
        code = EXIT_ERROR
    return code


if __name__ == "__main__":
    sys.exit(main())
