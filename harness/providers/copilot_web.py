"""Microsoft Copilot Web through the dedicated Edge profile (design D5 to D12).

Everything about the real page comes from the probe's measurement (`ui.json` in the data
directory): the locators, where the conversation identifier sits in the URL, the end-of-reply
signal, the stability window, the size limit and the login hosts. Nothing here names a real
selector or address.

Rules this module keeps:

- It types only into the measured editor, only when the page is `ready` on the configured host,
  and checks that again right before the key press. It never fills, types or clicks anything
  else, and never touches a sign-in page.
- `on_sent` is called just before the key press. From then on every failure is `uncertain` and
  nothing is sent again, with one exception proved on the real page: if after a few seconds no
  user turn was added and the editor still holds exactly the prompt, the key press was lost and
  is repeated once (the prompt cannot leave twice when it never left). If that one is lost too,
  the prompt is reported not sent at once, never `uncertain` after the whole deadline; an
  editor that emptied without a question on the page is in doubt and stays `uncertain`, and
  that doubt is reported within USER_TURN_WAIT_S (change copilot-turn-speed, D13).
- Right before the key press the editor still holds exactly the prompt and, sending with the
  button, the send control is shown and enabled; until then nothing is sent (D13).
- The remote identifier is learned from the URL when the platform assigns it, reported at once
  with `events.bound`, and checked in the URL before anything is typed when reopening.
- A response mode is set with the measured selector before anything is typed and read back
  from the page; one that cannot be confirmed fails before typing (change response-mode, D3).
  Setting it must leave the page in the same conversation with the same turns.
- Page text is untrusted: the reply is read with a size cap, cleaned of control, escape and
  invisible characters, and only returned. No message of this module carries page text, a URL
  of the page or an exception's text: they are fixed sentences with counts.
- Speed (change copilot-turn-speed), only where the probe measured it and the switch is on:
  a held tab that still shows this session's conversation exactly as it was left after the
  last answer is asked again without reloading (D2), and a reply ends on a measured positive
  signal confirmed by a short quiet window (D3). Every other case takes the old path. Each
  question's phases are timed, durations only (D1).
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass

from playwright.async_api import BrowserContext, ElementHandle, Locator, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from harness.browser.edge import SHUTDOWN_S, EdgeLauncher
from harness.browser.login import recorded_ready_path
from harness.browser.page_state import (
    PageState,
    address,
    classify,
    guest_page_advice,
    host_of,
    is_target_gone,
)
from harness.config import Settings
from harness.core.contracts import LLMRequest
from harness.core.response_mode import ResponseMode
from harness.core.errors import HarnessError, InvalidInput
from harness.text.safe_text import safe_foreign_text
from harness.providers.base import (
    AuthenticationRequired,
    ModeUnavailable,
    ProviderError,
    ProviderEvents,
    ProviderTimeout,
    PromptNotSent,
    PromptTooLong,
    ProviderUncertain,
    RemoteConversationLost,
)
from harness.providers.copilot_defaults import (
    UNLEARNED,
    UNLEARNED_REF,
    Learned,
    buttons_near,
    send_button,
    is_question,
    question_shown,
    shows_action_row,
    text_amount,
    write_diagnosis,
    default_measurement,
    learn_composer,
    learn_reference,
    learn_turns,
    load_learned,
    save_learned,
)
from harness.providers.copilot_timings import TurnTimings, record as record_timings
from harness.providers.copilot_ui import (
    ConversationRef,
    FastEnd,
    Locators,
    LocatorSpec,
    MeasurementError,
    ResponseModeControl,
    UiMeasurement,
    load_measurement,
    measurement_path,
)

PROVIDER_NAME = "copilot_web"
REPLY_MAX_CHARS = 200_000  # read at most this much of a reply from the page
REPLY_MAX_NODES = 20_000  # and walk at most this many elements of it
REPLY_MAX_DEPTH = 64  # and this many levels
POLL_S = 0.1
# How long the element at a found index may take to be handed over: the page may remove an
# older turn between finding the reply and taking it (bugfix/probe-long-prompts, review of
# b69f6bf); then the reply is looked for again, never waited for at an index that moved.
REPLY_HANDLE_MS = 1000
STATE_POLL_S = 0.25
NOT_READY_READ_S = 1.0  # at most, for what the page showed when it was not ready in time
STATE_PERSIST_S = 3.0  # a sign-in or guest page must stay that long (redirects pass through)
SETTLE_S = 2.0  # the page's element count unchanged that long before typing
RESUBMIT_AFTER_S = 4.0  # nothing left the editor and no turn was added: the key press was lost
DUMP_S = 5.0  # at most this long for the structure dump after a step before sending timed out
# D13: right before the key press, how long the page may take to be ready to send (the editor
# holding the prompt, the send control shown and enabled); and after it, how long a question
# may take to show on the page once the editor no longer holds the prompt as typed (a slow
# machine) before the request is reported `uncertain` instead of waiting the whole deadline.
SEND_READY_S = 5.0
USER_TURN_WAIT_S = 30.0
ID_WAIT_AFTER_END_S = 10.0  # the identifier arrives about 2 s after the reply ends (D6)
CLOSE_RESERVE_S = SHUTDOWN_S  # of the request deadline, kept for putting the browser away
# With the browser held for a conversation a question closes nothing on its way out; the
# reserve only covers handing the answer back.
HELD_RESERVE_S = 2.0
PAGE_CLOSE_S = 5.0  # bound on closing a tab that is no longer trusted
HISTORY_WAIT_S = 15.0  # a reopened conversation shows none of its turns that long: it is gone
RETRY_MIN_S = 10.0  # a lost tab is tried again only with at least this much of the deadline left
MODE_CONFIRM_S = 5.0  # after choosing a mode, how long the page may take to show it
MODE_OPEN_S = 3.0  # after clicking the selector, how long its list may take to appear
MODE_CLOSE_S = 1.0  # after Escape, how long the list may take to go away
MODE_REREAD_S = 5.0  # bound on reading the mode again after the answer
# A held tab is asked again without reloading only within this time of its last answer
# (change copilot-turn-speed, D2): the back-and-forth of a conversation. After a longer pause a
# reload costs little next to the pause, and the page may have changed in ways it does not show.
REUSE_MAX_IDLE_S = 120.0
# Without a measurement, a reply that shows its action row (copy, ratings) ends after its text
# has not changed this long, instead of the whole built-in window.
ACTION_ROW_WINDOW_S = 3.0
# The page was still on a sign-in host (a redirect right after signing in) when the wait ran
# out: the sign-in had not finished.
SIGN_IN_FINISHING = (". The Edge window was still finishing the sign-in (on a sign-in page); "
                     "wait until Copilot shows its chat and ask again")
# Without a measurement, the page never showed a message box in time: what a person can do.
NO_EDITOR_ADVICE = (". Copilot's message box was not found on the page. Ask again; if it keeps "
                    "happening, run `ai-harness login`, check in the Edge window that Copilot "
                    "shows its message box, and ask again. To report it, attach the file that "
                    "`ai-harness copilot structure` writes (no text of the "
                    "page, structure only)")

# Characters in the editor: a field's value, else the text content. Zero-width characters do
# not count (a rich editor keeps some as cursor anchors) and neither do line breaks, which a
# rich editor turns into paragraphs.
EDITOR_LENGTH_JS = (
    "el => (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' ? el.value : el.textContent)"
    ".replace(/[\\u200B-\\u200D\\u2060\\uFEFF\\r\\n]/g, '').length"
)
# Whether an editor element holds exactly the given text, counted as EDITOR_LENGTH_JS counts
# (`editor_text`): a no-break space is the space it was (a rich editor without `pre-wrap`
# stores leading, trailing and repeated spaces so). Compared in the page: nothing of what it
# holds crosses to Python (D13).
EDITOR_HOLDS_JS = (
    "(el, expected) => (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT' ? el.value"
    " : el.textContent).replace(/[\\u200B-\\u200D\\u2060\\uFEFF\\r\\n]/g, '')"
    ".replace(/\\u00A0/g, ' ') === expected"
)
# Whether `typed` is still in the page and is the editor the composer locator finds first.
SAME_EDITOR_JS = "(editors, typed) => typed.isConnected && editors[0] === typed"
# Why the send control cannot be clicked now: 0 it can, 1 not on the page, 2 hidden, 3 disabled.
SEND_STATE_JS = """(controls) => {
  const c = controls[0];
  if (!c) return 1;
  if (c.hidden || c.getClientRects().length === 0) return 2;
  if (c.disabled || c.closest('[aria-disabled="true"]')) return 3;
  return 0;
}"""
SEND_STATES = {1: "the send control is not on the page", 2: "the send control is hidden",
               3: "the send control is disabled"}
EDITOR_LOST = "the editor no longer holds the prompt"
# The reply rebuilt as Markdown from the structure of the page, capped in the page: what
# crosses to Python is never larger than the cap. Read only; nothing is changed in the page.
# The page renders the Markdown the model wrote (measured on the real page on 2026-11-26, by
# structure only): headings are H1-H6, lists UL/OL with LI, tables TABLE, inline marks STRONG,
# EM and CODE, and a code block is an editor widget: a short label with the language and
# buttons, then the code inside one `role=textbox`. `innerText` drops what the Skills check
# (`## ` headings, a ```json block), so the reply is rebuilt instead:
#   H1-H6 -> "#" x level; UL/OL -> "- " / "N. " (nested lists indented); TABLE -> "| a | b |"
#   rows with a separator after the first; STRONG/B -> **x**, EM/I -> *x* around inline text
#   only (each line on its own; an empty one gives nothing; one holding blocks is a plain
#   container, as on the real page on 2026-11-26), CODE -> `x`;
#   PRE, a role=textbox, or an element holding one role=textbox whose only other text is
#   the measured language label (`code_language` in ui.json) -> a fenced block. The language
#   is taken only from that label element (or the language-* class of a PRE) and only if it
#   matches LANGUAGE (review 2026-11-26: a prose word next to a code box is not a language;
#   it stays as prose, before the block). Without a measured label (or where it is not found),
#   an element holding one role=textbox or one PRE whose only other text is one LANGUAGE
#   word before the code, in one element that also holds a control (a widget header: "JSON"
#   and a copy button), outside any paragraph, heading, list, quote or table, is a block in
#   that language; a plain word next to the code stays prose. The language is written in
#   lowercase. BR -> line break; HR -> ---.
# Meaning is kept (review 2026-11-26): a fence is longer than the longest run of backticks in
# the code, and so is an inline code span; a line of plain text that would read as a
# heading, list item, quote, rule or fence (`# x`, `- x`, `1. x`, `> x`, `---`, ```) gets a
# backslash before its marker.
# Anything else gives its text. Left out: visually hidden elements (a box of at most 1 px or
# clipped away, as the screen-reader heading before every real reply) and controls (buttons,
# toolbars, menus: the follow-up suggestions under a real reply, a code block's copy button).
# Bounded: at most 20 000 elements and 64 levels are walked.
REPLY_TEXT_JS = r"""
(root, [max, labelSelector]) => {
  const CONTROLS = "button,[role=button],[role=toolbar],[role=menu],[role=menubar],[role=menuitem]";
  const BLOCKS = new Set(["ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "CAPTION", "DD",
    "DETAILS", "DIV", "DL", "DT", "FIELDSET", "SUMMARY", "FIGCAPTION", "FIGURE", "FOOTER", "FORM", "HEADER", "LI", "MAIN", "NAV", "P",
    "SECTION", "TBODY", "THEAD", "TR"]);
  const MARKS = { STRONG: "**", B: "**", EM: "*", I: "*" };
  const BLOCK_SELECTOR = "address,article,aside,blockquote,dd,details,div,dl,dt,fieldset,figure," +
    "footer,form,h1,h2,h3,h4,h5,h6,header,hr,li,main,nav,ol,p,pre,section,table,ul,[role=textbox]";
  const MAX_NODES = 20000, MAX_DEPTH = 64;
  let nodes = 0, cut = false;
  const hidden = (e) => {
    if (!e.textContent.trim()) return false;
    const s = getComputedStyle(e);
    if (s.display === "contents") return false;
    if (s.display === "none" || s.visibility === "hidden") return true;
    const r = e.getBoundingClientRect();
    return r.width <= 1 || r.height <= 1 || s.clipPath === "inset(50%)" || s.clip.startsWith("rect(0");
  };
  const skip = (e) => e.matches(CONTROLS) || e.tagName.toLowerCase() === "svg" || hidden(e);
  const textOf = (n) => {
    const ws = n.parentElement ? getComputedStyle(n.parentElement).whiteSpace : "normal";
    if (ws === "pre" || ws === "pre-wrap" || ws === "break-spaces") return n.textContent;
    if (ws === "pre-line") return n.textContent.replace(/[ \t]+/g, " ");
    return n.textContent.replace(/\s+/g, " ");
  };
  // Text of `e` outside `except` and `also`, controls and hidden elements.
  const labelOf = (e, except, also) => {
    let s = "";
    const go = (n) => {
      if (n === except || n === also) return;
      if (n.nodeType === 3) { s += n.textContent; return; }
      if (n.nodeType !== 1 || skip(n)) return;
      for (const c of n.childNodes) go(c);
    };
    go(e);
    return s.trim();
  };
  const LANGUAGE = /^[A-Za-z0-9][A-Za-z0-9+#._-]{0,19}$/;
  const longestRun = (s) => Math.max(0, ...(s.match(/`+/g) || []).map((r) => r.length));
  const fence = (lang, code) => {
    const body = code.replace(/^\n+|\s+$/g, "");
    const ticks = "`".repeat(Math.max(3, longestRun(body) + 1));
    return ticks + (LANGUAGE.test(lang) ? lang.toLowerCase() : "") + "\n" + body + "\n" + ticks;
  };
  const inlineCode = (s) => {
    const ticks = "`".repeat(longestRun(s) + 1);
    const pad = /^[` ]|[` ]$/.test(s) ? " " : "";
    return ticks + pad + s + pad + ticks;
  };
  // A line of plain text that Markdown would read as a block marker gets a backslash.
  const escapeLine = (l) => {
    const n = l.match(/^(\s*)(\d{1,9})([.)])(\s|$)/);
    if (n) return n[1] + n[2] + "\\" + l.slice(n[1].length + n[2].length);
    if (/^\s*(#{1,6}(\s|$)|>|[-+*](\s|$)|=+\s*$|-+\s*$|(\*\s*){3,}$|(_\s*){3,}$|`{3,}[^`]*$|~{3,})/.test(l))
      return l.replace(/^(\s*)/, "$1\\");
    return l;
  };
  // The exact text of a code block (review 2026-12-09: `innerText` drew a run of spaces as
  // one where the viewer does not keep white space, and a no-break space is not JSON's):
  // every text node as it is, a line break only where the DOM has one (a BR, or between
  // block elements, as the measured viewer's one element per line), no-break spaces as
  // spaces; controls and hidden elements left out. A raw copy the widget carries
  // (RAW_CODE) is preferred when it holds the same characters but for white space.
  const RAW_CODE = ["data-code", "data-clipboard-text", "data-copy-text"];
  const codeText = (el, widget) => {
    let s = "";
    const go = (n) => {
      if (n.nodeType === 3) { s += n.textContent; return; }
      if (n.nodeType !== 1 || skip(n)) return;
      if (n.tagName === "BR") { s += "\n"; return; }
      const d = getComputedStyle(n).display;
      const block = d !== "contents" && !d.startsWith("inline");
      if (block && s && !s.endsWith("\n")) s += "\n";
      for (const c of n.childNodes) go(c);
      if (block && s && !s.endsWith("\n")) s += "\n";
    };
    for (const c of el.childNodes) go(c);
    s = s.replace(/\u00a0/g, " ");
    const bare = (t) => t.replace(/[\s\u00a0]+/g, "");
    for (const holder of [el, ...(widget || el).querySelectorAll(RAW_CODE.map((a) => `[${a}]`).join(","))]) {
      for (const a of RAW_CODE) {
        const raw = holder.getAttribute(a);
        if (raw && bare(raw) === bare(s)) return raw.replace(/\u00a0/g, " ").replace(/\r\n?/g, "\n");
      }
    }
    return s;
  };
  const codeBlock = (e) => {
    if (e.tagName === "PRE") {
      const code = e.querySelector("code") || e;
      const cls = [...code.classList, ...e.classList].find((c) => /^lang(uage)?-/.test(c)) || "";
      return fence(cls.replace(/^lang(uage)?-/, ""), code.textContent.replace(/\u00a0/g, " "));
    }
    if (e.matches("[role=textbox]")) return fence("", codeText(e, null));
    const boxes = e.querySelectorAll("[role=textbox]");
    const pres = boxes.length ? [] : e.querySelectorAll("pre");
    if (boxes.length + pres.length !== 1) return null;
    const box = boxes[0] || pres[0];
    const code = () => boxes.length ? codeText(box, e)
      : (box.querySelector("code") || box).textContent.replace(/\u00a0/g, " ");
    let label = null;
    if (labelSelector) {
      for (const l of e.querySelectorAll(labelSelector)) {
        if (!box.contains(l) && !l.contains(box)) { label = l; break; }
      }
    }
    // Only the measured label (or nothing) around the code: any other text is prose that
    // holds the block, and is walked instead, so no text is lost and no word becomes a
    // language.
    const rest = labelOf(e, box, label);
    if (!rest) return boxes.length || label ? fence(label ? labelOf(label, null, null) : "", code()) : null;
    // No measured label found: a widget header that shows the language gives it; else as before.
    return !label && LANGUAGE.test(rest) && headerOnly(e, box, rest) ? fence(rest, code()) : null;
  };
  const PROSE = "p,h1,h2,h3,h4,h5,h6,ul,ol,li,blockquote,table,dl";
  // The word is a widget header's (review 2026-11-26: a plain word next to the code is not a
  // language): all of it sits in one element that also holds a control (a copy button) and
  // not the code, it comes before the code, and nothing around is prose.
  const headerOnly = (e, box, rest) => {
    if ([...e.querySelectorAll(PROSE)].some((p) => !box.contains(p) && !skip(p))) return false;
    const header = [...e.querySelectorAll(CONTROLS)].some((c) => {
      if (box.contains(c)) return false;
      for (let h = c.parentElement; h && h !== e && !h.contains(box); h = h.parentElement)
        if (labelOf(h, null, null) === rest) return true;
      return false;
    });
    if (!header) return false;
    const texts = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    for (let t = texts.nextNode(); t; t = texts.nextNode()) {
      if (!t.textContent.trim() || box.contains(t)) continue;
      let up = t.parentElement;
      while (up && up !== e && !skip(up)) up = up.parentElement;
      if (up !== e) continue;  // inside a control or a hidden element
      if (box.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING) return false;
    }
    return true;
  };
  const line = (s) => s.replace(/\s*\n\s*/g, " ").trim();
  // Markdown of the children of `e`: blocks separated by `sep`.
  const render = (e, depth, sep) => {
    const out = [];
    let para = "";
    const flush = () => {
      const t = para.trim();
      if (t) out.push(t.split("\n").map(escapeLine).join("\n"));
      para = "";
    };
    const walk = (n, d) => {
      if (++nodes > MAX_NODES || d > MAX_DEPTH) { cut = true; return; }
      if (n.nodeType === 3) { para += textOf(n); return; }
      if (n.nodeType !== 1 || skip(n)) return;
      const tag = n.tagName;
      const code = codeBlock(n);
      if (code !== null) { flush(); out.push(code); return; }
      if (/^H[1-6]$/.test(tag)) {
        flush();
        const text = line(render(n, d + 1, " "));
        if (text) out.push("#".repeat(Number(tag[1])) + " " + text);
        return;
      }
      if (tag === "BR") { para += "\n"; return; }
      if (tag === "HR") { flush(); out.push("---"); return; }
      if (tag === "UL" || tag === "OL") {
        flush();
        let number = Number(n.getAttribute("start") || 1);
        const items = [];
        for (const li of n.children) {
          if (li.tagName !== "LI" || skip(li)) continue;
          const marker = tag === "OL" ? (number++) + ". " : "- ";
          const body = render(li, d + 1, "\n").split("\n");
          items.push(marker + body[0] + body.slice(1).map((l) => "\n" + " ".repeat(marker.length) + l).join(""));
        }
        if (items.length) out.push(items.join("\n"));
        return;
      }
      if (tag === "TABLE") {
        flush();
        const rows = [];
        for (const tr of n.querySelectorAll("tr")) {
          if (tr.closest("table") !== n) continue;
          const cells = [...tr.children].filter((c) => c.tagName === "TD" || c.tagName === "TH")
            .map((c) => line(render(c, d + 1, " ")).replace(/\|/g, "\\|"));
          rows.push("| " + cells.join(" | ") + " |");
          if (rows.length === 1) rows.push("|" + cells.map(() => " --- |").join(""));
        }
        if (rows.length) out.push(rows.join("\n"));
        return;
      }
      const mark = MARKS[tag];
      if (mark !== undefined) {
        // Emphasis wraps inline text only. Around blocks (seen on the real page: a STRONG
        // holding a heading and a list) it is a plain container; empty, it gives nothing.
        if (n.querySelector(BLOCK_SELECTOR)) {
          flush();
          for (const c of n.childNodes) walk(c, d + 1);
          flush();
          return;
        }
        const lines = render(n, d + 1, "\n").split("\n").map((l) => l.trim());
        if (!lines.some((l) => l)) return;
        if (/^\s/.test(n.textContent) && para && !/\s$/.test(para)) para += " ";
        para += lines.map((l) => (l ? mark + l + mark : "")).join("\n");
        if (/\s$/.test(n.textContent)) para += " ";
        return;
      }
      if (tag === "CODE") { if (n.textContent) para += inlineCode(n.textContent); return; }
      if (tag === "BLOCKQUOTE") {
        flush();
        out.push(render(n, d + 1, "\n\n").split("\n").map((l) => (l ? "> " + l : ">")).join("\n"));
        return;
      }
      const block = BLOCKS.has(tag);
      if (block) flush();
      for (const c of n.childNodes) walk(c, d + 1);
      if (block) flush();
    };
    for (const c of e.childNodes) walk(c, depth);
    flush();
    return out.join(sep);
  };
  const text = render(root, 0, "\n\n").replace(/\n{3,}/g, "\n\n").trim();
  return [text.length, text.length > max ? text.slice(0, max) : text, cut];
}
"""


async def read_reply(turn: Locator | ElementHandle, code_label: str) -> tuple[str, bool]:
    """The text of one assistant turn as the page renders it, and whether it was cut.

    The cap is applied again here (security review 2026-11-27, F-05): REPLY_TEXT_JS runs in
    the page, and a hostile page could return more than it was asked for, or under-report its
    length. What Python keeps is at most REPLY_MAX_CHARS characters, and a reply cut here is
    reported as cut, like one the page cut.
    """
    length, text, walk_cut = await turn.evaluate(REPLY_TEXT_JS, [REPLY_MAX_CHARS, code_label])
    text = text if isinstance(text, str) else ""
    cut_here = len(text) > REPLY_MAX_CHARS
    return text[:REPLY_MAX_CHARS], cut_here or int(length) > REPLY_MAX_CHARS or bool(walk_cut)


def editor_length(text: str) -> int:
    """`EDITOR_LENGTH_JS` for a Python string."""
    return sum(1 for c in text if c not in "​‌‍⁠﻿\r\n")


def editor_text(text: str) -> str:
    """The text `EDITOR_HOLDS_JS` compares: the characters `editor_length` counts, with a
    no-break space as a space."""
    kept = "".join(c for c in text if c not in "​‌‍⁠﻿\r\n")
    return kept.replace(" ", " ")


def clean_reply(text: str) -> str:
    """Untrusted page text made safe to print: whole terminal escape sequences, control,
    bidirectional and invisible characters removed (line breaks kept), credentials of known
    formats redacted, no surrounding blank space."""
    return safe_foreign_text(text).text.strip()


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class _TabGone(ProviderError):
    """The question's tab or window was gone before anything was typed."""


class ModeNotConfirmed(ProviderError):
    """The response mode could not be confirmed on the page. Nothing was typed or sent."""


class _NotConfirmed(Exception):
    """Inside the mode selector: why the mode could not be read or set (fixed text)."""


# Whether an option is marked as the current one.
OPTION_CHECKED_JS = (
    "e => ['aria-checked', 'aria-selected', 'aria-current']"
    ".some((a) => e.getAttribute(a) === 'true')"
)
# The label of the control that opens the list: its aria-label and its visible text.
TRIGGER_LABEL_JS = (
    "e => (e.getAttribute('aria-label') || '') + ' ' + (e.innerText || e.textContent || '')"
)


# Whether the element is one of `others`, or holds one, or is inside one.
SAME_OR_NESTED_JS = "(e, others) => others.some((o) => o === e || o.contains(e) || e.contains(o))"
# Whether a user turn came after `previous` (the last one before the mode was chosen): turns
# inserted above it are a history that arrived late, not a new question (review 2026-11-27,
# finding 1). A `previous` the page removed (a virtualised list) tells nothing: false, and the
# guard before typing still checks the conversation.
NEW_TURN_SINCE_JS = """(turns, previous) => {
  if (previous === null) return turns.length > 0;
  if (!previous.isConnected) return false;
  const last = turns[turns.length - 1];
  return !!last && last !== previous
    && !!(previous.compareDocumentPosition(last) & Node.DOCUMENT_POSITION_FOLLOWING);
}"""


class _ModeSelector:
    """The measured response-mode selector of one page (response-mode D3). Every click is on
    exactly one visible element found with a measured locator, and never on one of the
    `others` (the editor, send, stop or new-chat control) however the locator was written;
    nothing is typed. Every method that opens the list closes it again, also when it fails
    (review 2026-11-27, finding 2): whoever types after it checks that it is closed."""

    def __init__(self, page: Page, control: ResponseModeControl,
                 others: tuple[LocatorSpec, ...] = ()) -> None:
        self.page = page
        self.control = control
        self.others = others

    def _visible(self, spec: LocatorSpec) -> Locator:
        return spec.resolve(self.page).filter(visible=True)

    async def _one(self, spec: LocatorSpec, what: str) -> Locator:
        found = self._visible(spec)
        count = await found.count()
        if count != 1:
            raise _NotConfirmed(f"{count} visible elements match {what}, not one")
        return found.first

    async def _is_other(self, element: Locator) -> bool:
        for spec in self.others:
            handles = await spec.resolve(self.page).element_handles()
            if handles and await element.evaluate(SAME_OR_NESTED_JS, handles):
                return True
        return False

    async def _click(self, element: Locator, what: str) -> None:
        """Click `element` unless it is, holds or sits inside another measured control
        (review 2026-11-27, finding 4: a loose locator can pass the schema's literal check)."""
        if await self._is_other(element):
            raise _NotConfirmed(f"{what} resolves to another control of the page (the "
                                "editor, send, stop or new chat), so it was not clicked")
        await element.click(timeout=_ms(MODE_OPEN_S))

    async def unusable(self) -> str | None:
        """Why this measured selector must not be used on this page, before any click: a
        visible element of its opener or options that is another control. None if none is."""
        parts = [("the control that opens the modes", self.control.trigger),
                 *((f"the option of {mode}", spec) for mode, spec in self.control.options.items())]
        for what, spec in parts:
            found = self._visible(spec)
            for index in range(await found.count()):
                if await self._is_other(found.nth(index)):
                    return (f"{what} resolves to another control of the page (the editor, send, "
                            "stop or new chat)")
        return None

    async def _list_open(self) -> bool:
        for spec in self.control.options.values():
            if await self._visible(spec).count():
                return True
        return False

    async def is_open(self) -> bool:
        """Whether the list of modes shows now."""
        return await self._list_open()

    async def open(self) -> None:
        if await self._list_open():
            return
        what = "the control that opens the modes"
        await self._click(await self._one(self.control.trigger, what), what)
        until = time.monotonic() + MODE_OPEN_S
        while not await self._list_open():
            if time.monotonic() >= until:
                raise _NotConfirmed("the list of modes did not open")
            await asyncio.sleep(POLL_S)

    async def close(self) -> bool:
        """Close the list with Escape; whether it is closed now. Never raises for the page:
        it runs in `finally`, and the caller checks the list before typing."""
        try:
            if not await self._list_open():
                return True
            await self.page.keyboard.press("Escape")
            until = time.monotonic() + MODE_CLOSE_S
            while await self._list_open():
                if time.monotonic() >= until:
                    return False
                await asyncio.sleep(POLL_S)
            return True
        except PlaywrightError:
            return False

    async def choose(self, target: ResponseMode | str) -> None:
        """Open the list and click the option of `target` (no read-back, no close)."""
        await self.open()
        what = f"the option of {target}"
        await self._click(await self._one(self.control.options[str(target)], what), what)

    async def read(self) -> ResponseMode | None:
        """The mode the page shows now, by the measured readback; None when it is not one of
        the measured modes or cannot be told."""
        if self.control.readback == "trigger_label":
            trigger = await self._one(self.control.trigger, "the control that opens the modes")
            text = str(await trigger.evaluate(TRIGGER_LABEL_JS))
            hits = sorted(((len(label), mode) for mode, label in self.control.labels.items()
                           if label in text), reverse=True)
            if not hits or (len(hits) > 1 and hits[0][0] == hits[1][0]):
                return None
            return ResponseMode(hits[0][1])
        was_open = await self._list_open()
        checked = []
        try:
            await self.open()
            for mode, spec in self.control.options.items():
                option = self._visible(spec)
                if await option.count() == 1 and await option.first.evaluate(OPTION_CHECKED_JS):
                    checked.append(mode)
        finally:
            if not was_open:
                await self.close()
        return ResponseMode(checked[0]) if len(checked) == 1 else None

    async def select(self, target: ResponseMode) -> ResponseMode | None:
        """Choose `target` unless the page already shows it, then read it back until it shows
        or MODE_CONFIRM_S passes. Returns the mode read last."""
        try:
            current = await self.read()
            if current is target:
                return current
            await self.choose(target)
            until = time.monotonic() + MODE_CONFIRM_S
            while True:
                current = await self.read()
                if current is target or time.monotonic() >= until:
                    break
                await asyncio.sleep(STATE_POLL_S)
            return current
        finally:
            await self.close()


class _NoEvents:
    def bound(self, remote_ref: str) -> None:
        pass

    def warn(self, text: str) -> None:
        pass

    def truncated(self) -> None:
        pass


@dataclass(frozen=True)
class _Plan:
    url: str
    measurement: UiMeasurement
    ref: ConversationRef
    limit: int
    # No measurement: built-in values, and controls learned on the page (copilot_defaults).
    learning: bool = False


@dataclass(frozen=True)
class TurnSpeed:
    """Which optimisations of change copilot-turn-speed a question may use. Off, a question
    takes exactly the old path."""

    reuse_tab: bool = False
    fast_end: FastEnd | None = None


def speed_for(settings: Settings, measurement: UiMeasurement) -> TurnSpeed:
    """Each optimisation only when the probe measured it and its switch is on (D4)."""
    return TurnSpeed(
        reuse_tab=settings.copilot_reuse_tab and measurement.tab_reuse is not None,
        fast_end=measurement.fast_end if settings.copilot_fast_end else None,
    )


@dataclass
class _TabMemory:
    """What a held tab showed right after it answered (D2): whose conversation, its turns,
    and the elements of the last question and its answer."""

    page: Page
    session_id: object
    remote_ref: str
    users: int
    assistants: int
    last_user: ElementHandle
    answer: ElementHandle
    at: float


class _Held:
    """The browser a conversation keeps open between its questions (design D3, revised
    2026-11-26). The `browser` lock is held as long as this lives."""

    def __init__(self, stack: AsyncExitStack, context: BrowserContext) -> None:
        self.stack = stack
        self.context = context
        self.page: Page | None = None
        # True after a question that did not end with an answer (an error, a deadline,
        # Ctrl+C): the tab may still be typing, sending or rendering, so it is not used again.
        self.untrusted = False
        self.gone = False
        # What the tab showed after its last answer, when the next question may reuse it.
        self.memory: _TabMemory | None = None
        context.on("close", lambda _context: self._lost())

    def _lost(self) -> None:
        self.gone = True

    async def page_for_question(self) -> Page:
        """The tab the next question uses. An untrusted tab is replaced by a new one in the
        same browser (opened first, so the window never loses its last tab) and closed without
        running the page's unload handlers. The question then loads its own conversation, as
        every question does."""
        old = self.page
        if old is None or old.is_closed() or self.untrusted:
            self.memory = None  # a memory belongs to its tab
            self.page = await self.context.new_page()
            self.untrusted = False
            if old is not None and not old.is_closed():
                with contextlib.suppress(PlaywrightError, asyncio.TimeoutError):
                    await asyncio.wait_for(old.close(run_before_unload=False), PAGE_CLOSE_S)
        return self.page

    async def settled_page(self, host: str, until: float) -> Page | None:
        """After the tab was lost before anything was typed: the page the browser settled on,
        when one shows the chat with a message box on the provider's host before `until` (a
        sign-in at start-up may replace the first tab with its own). None otherwise."""
        ready = default_measurement(Learned())
        while not self.gone:
            for page in reversed(self.context.pages):
                with contextlib.suppress(PlaywrightError):
                    if (not page.is_closed() and host_of(page.url) == host
                            and await classify(page, ready, host) is PageState.READY):
                        return page
            if time.monotonic() >= until:
                return None
            await asyncio.sleep(STATE_POLL_S)
        return None

    def adopt(self, page: Page) -> None:
        """Use this page for the next try, as a new tab: no memory, trusted."""
        self.page, self.memory, self.untrusted = page, None, False


class CopilotWebProvider:
    name = PROVIDER_NAME
    synthetic_content = False  # D11: nothing of what is asked or answered is stored
    # loop-prompt-economy D2: a bound conversation keeps its turns (the page shows them, and
    # a question never goes into another one: `guard`), so an `/agent` turn may leave out the
    # rules the same conversation already received; only while the reference is unchanged.
    keeps_conversation = True
    # rules-once-per-conversation: a session's questions all go into its one bound
    # conversation (reopened by its reference, never another: `guard`), so a later question
    # may carry a reminder of the rules the same conversation received earlier.
    keeps_thread_across_questions = True

    def __init__(self, settings: Settings, launcher: EdgeLauncher | None = None, *,
                 speed: TurnSpeed | None = None) -> None:
        self._settings = settings
        self._launcher = launcher
        self._held: _Held | None = None
        # None: decided per question from the switches and the measurement (`speed_for`). The
        # probe's `speed` step passes one to compare the two paths on the real page.
        self._speed = speed
        # Public and stable (the agent loop on develop reads it; keep its name and type): the
        # timings of the last question that ended, whatever its outcome, set before `ask`
        # returns or raises. None before the first question. Durations, fixed words and
        # counts only (`TurnTimings`: path, declined, end, attempts, outcome, phases_ms,
        # total_ms, early_endings); never text, URL or names.
        self.last_timings: TurnTimings | None = None
        self._page_controls = False

    # -- resources for a conversation (interactive-shell D5; this change's D3) --------------

    async def open_resources(self) -> None:
        """Launch Edge on the dedicated profile once for a whole conversation and keep it,
        with the `browser` lock, until `close_resources`. Nothing is loaded yet: the sign-in
        state is judged by the first question, which never types into a sign-in page. A
        browser that is busy fails at once with the usual message."""
        if self._held is None:
            self._held = await self._launch_held(None)

    async def close_resources(self) -> None:
        held, self._held = self._held, None
        if held is not None:
            await held.stack.aclose()

    async def browser_context(self) -> BrowserContext:
        """browser-tool: the conversation's browser, for the harness's own second tab (never
        the chat's tab, which `_Held` keeps to itself). Launched if it is not open yet, or
        again if its window was closed by hand."""
        held = self._held
        if held is not None and held.gone:
            self._held = None
            await held.stack.aclose()
        if self._held is None:
            self._held = await self._launch_held(None)
        return self._held.context

    def chat_url(self) -> str | None:
        """browser-tool: the chat's address, whose origin the browser tools never open."""
        return self._settings.copilot_url

    async def _launch_held(self, wait_s: float | None) -> _Held:
        launcher = self._launcher or EdgeLauncher.from_settings(self._settings)
        stack = AsyncExitStack()
        try:
            context = await stack.enter_async_context(launcher.open(wait_s=wait_s))
        except BaseException:
            await stack.aclose()
            raise
        return _Held(stack, context)

    async def _held_page(self, deadline: float) -> Page:
        held = self._held
        assert held is not None
        if held.gone:  # the window was closed by hand: put it away and launch again
            self._held = None
            await held.stack.aclose()
            held = self._held = await self._launch_held(max(0.0, deadline - time.monotonic()))
        return await held.page_for_question()

    # -- before anything is recorded --------------------------------------------------------

    def check_mode(self, mode: ResponseMode) -> None:
        """Whether the measured page has this mode (response-mode D1, D2): `auto` always."""
        if mode is ResponseMode.AUTO:
            return
        measured = measurement_path(self._settings.data_dir).exists()
        control = load_measurement(self._settings.data_dir).response_mode if measured else None
        if control is None or mode.value not in control.options:
            raise ModeUnavailable(
                f"Copilot cannot set the response mode {mode} yet: the measurement (ui.json) has "
                f"no response-mode control with a {mode} option. Measure it with `uv run python "
                "scripts/copilot_probe.py response-mode` (docs/runbook/copilot.md); `/mode auto` "
                "works meanwhile. Nothing was sent"
            )

    def check(self, prompt: str) -> None:
        """Configuration, measurement and size, without opening anything (D2, D12)."""
        plan = self._plan()
        if len(prompt) > plan.limit:
            raise PromptTooLong(
                f"the prompt has {len(prompt)} characters; the most Copilot takes here is "
                f"{plan.limit} (the largest size the probe measured, or "
                "HARNESS_COPILOT_MAX_PROMPT_CHARS if lower). Nothing was sent"
            )

    def prompt_limit(self) -> int | None:
        """The most characters one message may have here (what `check` enforces), for the
        loop to fit a results turn (browser-tool); None when it cannot be known yet."""
        try:
            return self._plan().limit
        except Exception:  # noqa: BLE001 - not configured or not measured: `check` says why
            return None

    def _plan(self) -> _Plan:
        url = self._settings.require_copilot_url()
        data_dir = self._settings.data_dir
        # A measurement, when present, wins; unless this conversation already found another
        # variant of the page than the measured one (`_Turn.use_page_controls`).
        learning = self._page_controls or not measurement_path(data_dir).exists()
        measurement = (default_measurement(load_learned(data_dir)) if learning
                       else load_measurement(data_dir))
        ref = measurement.conversation_ref
        assert ref is not None and measurement.max_prompt_chars is not None  # complete
        if ref.url_for(url, "probe") is None and not (learning and ref == UNLEARNED_REF):
            raise MeasurementError(
                "the measured conversation reference has no fixed path before the identifier, "
                "so a conversation cannot be reopened; run the probe's measure step again"
            )
        limit = measurement.max_prompt_chars
        if self._settings.copilot_max_prompt_chars is not None:
            limit = min(limit, self._settings.copilot_max_prompt_chars)
        return _Plan(url, measurement, ref, limit, learning)

    # -- one question -----------------------------------------------------------------------

    async def ask(
        self,
        request: LLMRequest,
        on_sent: Callable[[], None],
        *,
        events: ProviderEvents | None = None,
        on_mode: Callable[[ResponseMode], None] | None = None,
    ) -> str:
        timings = TurnTimings(str(request.request_id), str(request.session_id))
        events = events or _NoEvents()
        started = time.monotonic()
        try:
            text = await self._ask(request, on_sent, events, on_mode, timings)
            timings.outcome = "answered"
            return text
        except ProviderUncertain:
            timings.outcome = "uncertain"
            raise
        except PromptNotSent:
            timings.outcome = "not_sent"
            raise
        except asyncio.CancelledError:
            timings.outcome = "cancelled"
            raise
        finally:
            timings.total_ms = round((time.monotonic() - started) * 1000)
            self.last_timings = timings
            # Recording never changes how the question ended (review 2026-11-28, finding 2):
            # only an Exception is caught, and only around the recording, so a cancellation or
            # Ctrl+C still goes through and nothing of the request itself is hidden.
            try:
                record_timings(self._settings.data_dir, timings)
                if self._settings.copilot_timings:
                    events.warn(timings.line())
            except Exception:  # noqa: BLE001
                pass

    async def _ask(
        self,
        request: LLMRequest,
        on_sent: Callable[[], None],
        events: ProviderEvents,
        on_mode: Callable[[ResponseMode], None] | None,
        timings: TurnTimings,
    ) -> str:
        plan = self._plan()
        if len(request.prompt) > plan.limit:  # the service checked; never type an over-long one
            raise PromptTooLong(f"the prompt is longer than {plan.limit} characters")
        held = self._held is not None
        reserve = min(HELD_RESERVE_S if held else CLOSE_RESERVE_S, request.timeout_s * 0.25)
        deadline = time.monotonic() + request.timeout_s - reserve
        speed = self._speed or speed_for(self._settings, plan.measurement)
        turn = _Turn(self._settings, plan, request, on_sent, events, deadline,
                     on_mode or (lambda mode: None), speed=speed, timings=timings)
        try:
            return await self._ask_mapped(turn, deadline, held)
        finally:
            self._page_controls = self._page_controls or turn.plan.learning

    async def _ask_mapped(self, turn: _Turn, deadline: float, held: bool) -> str:
        try:
            if held:
                return await self._ask_held(turn, deadline)
            launcher = self._launcher or EdgeLauncher.from_settings(self._settings)
            # Session lock (held by the service) first, then the browser lock: same order in
            # every command, and a bounded wait.
            async with launcher.open(wait_s=max(0.0, deadline - time.monotonic())) as context:
                page = context.pages[0] if context.pages else await context.new_page()
                text = await turn.run(page)
            return text  # the browser is closed before the answer is handed back
        except asyncio.CancelledError as cancel:
            # The request's deadline fired while the browser was closing after the page gave
            # up: the reason travels with the cancellation, for the service to report it.
            if turn.gave_up is not None and not turn.sent:
                cancel.__context__ = turn.gave_up
            raise
        except (ProviderUncertain, PromptNotSent):
            raise
        except (ProviderError, HarnessError):
            if turn.sent:
                raise ProviderUncertain(turn.uncertain_reason()) from None
            raise
        except PlaywrightError as exc:
            if turn.sent:
                raise ProviderUncertain(turn.uncertain_reason(exc)) from None
            if is_target_gone(exc):
                raise ProviderError("the Edge window was closed before the prompt was sent") from None
            step = f" while {turn.step}" if turn.step else ""
            dump = (f"; what the page is made of there is in {turn.dump} in the copilot folder "
                    "of the data folder (structure only, no text of the page)"
                    if turn.dump else "")
            raise ProviderError(
                f"the browser failed{step} before the prompt was sent ({type(exc).__name__})"
                f"; nothing was sent{dump}"
            ) from None
        except Exception as exc:
            if turn.sent:
                raise ProviderUncertain(turn.uncertain_reason(exc)) from None
            raise ProviderError(
                f"the Copilot provider failed before the prompt was sent ({type(exc).__name__})"
            ) from None


    async def _ask_held(self, turn: _Turn, deadline: float) -> str:
        """One question in the conversation's browser. Only a question that ends with an
        answer leaves its tab trusted; any other end (an error, a deadline, Ctrl+C, which
        arrives here as a cancellation) marks it, and the next question gets a new tab."""
        held = self._held
        memory, held.memory = (held.memory, None) if held is not None else (None, None)
        settled: Page | None = None
        for attempt in (1, 2):
            if settled is not None and self._held is not None and not self._held.gone:
                self._held.adopt(settled)
            page = await self._held_page(deadline)
            answered = False
            # The tab is asked again without reloading only on the first attempt, only when
            # reuse is measured and on, and only with the memory of this very tab (D2).
            turn.reuse = memory if attempt == 1 and turn.speed.reuse_tab else None
            turn.keep_memory = True
            if attempt == 1 and turn.speed.reuse_tab and memory is None:
                turn.timings.declined = "new tab"
            try:
                text = await turn.run(page)
                answered = True
                if self._held is not None and turn.speed.reuse_tab:
                    self._held.memory = turn.memory_after
                return text
            except (_TabGone, PlaywrightError) as exc:
                # Seen once on the real page (2026-11-26, not reproduced): the first question
                # of a conversation ended with the window reported closed before typing.
                # Nothing was typed, so one more try in a new tab (or a new Edge, if the
                # whole browser went) cannot send anything twice. After the send, never.
                lost = isinstance(exc, _TabGone) or is_target_gone(exc)
                if turn.sent or not lost or attempt == 2 or turn.remaining() < RETRY_MIN_S:
                    raise
                turn.events.warn("the Edge tab was lost before anything was typed; "
                                 "trying once more in a new tab")
                # A page that replaced it (a sign-in at start-up) is waited for and used.
                if self._held is not None:
                    until = min(deadline, time.monotonic()
                                + self._settings.copilot_ready_timeout_s)
                    settled = await self._held.settled_page(turn.host, until)
            finally:
                if not answered and self._held is not None:
                    self._held.untrusted = True
        raise AssertionError("unreachable")


class _Turn:
    """The work of one question on an open page."""

    def __init__(
        self,
        settings: Settings,
        plan: _Plan,
        request: LLMRequest,
        on_sent: Callable[[], None],
        events: ProviderEvents,
        deadline: float,
        on_mode: Callable[[ResponseMode], None],
        *,
        speed: TurnSpeed | None = None,
        timings: TurnTimings | None = None,
    ) -> None:
        self.settings = settings
        self.speed = speed or TurnSpeed()
        self.timings = timings or TurnTimings(str(request.request_id), str(request.session_id))
        # Set before `run` by a held conversation: what this tab showed after its last answer.
        self.reuse: _TabMemory | None = None
        # After an answer: what the tab shows now, for the next question (D2).
        self.memory_after: _TabMemory | None = None
        self.keep_memory = False  # only a held conversation keeps its tab between questions
        self._new_user: ElementHandle | None = None
        self._reply: ElementHandle | None = None
        self.on_mode = on_mode
        self.confirmed_mode: ResponseMode | None = None
        self.plan = plan
        self.ref = plan.ref  # learned after the first reply when there is no measurement
        # No measurement and a new conversation: the person's question shows the turns.
        self.learn_turns = plan.learning and request.remote_ref is None
        self.url_at_send = ""
        self.text_at_send: int | None = None  # characters of page text, without a measurement
        self.request = request
        self.on_sent = on_sent
        self.events = events
        self.deadline = deadline
        self.started = time.monotonic()  # before Edge starts: the deadline counts its start
        self.gave_up: ProviderTimeout | None = None  # the page was not ready in time
        self.host = host_of(plan.url)
        self.locators: Locators = plan.measurement.locators
        label = self.locators.code_language
        self.code_label = label.css_selector() if label is not None else None
        self.assistants_at_send = 0
        self.users_at_send = 0
        # D13: the editor element the prompt was typed into, taken right before the key press,
        # and the text it must hold (as `EDITOR_HOLDS_JS` compares it).
        self.typed_into: ElementHandle | None = None
        self.expected_text = editor_text(request.prompt)
        self.sent = False
        self.bound = request.remote_ref is not None
        self.bound_id: str | None = None
        self.stage = "before sending"
        # Before sending: the step under way, and the structure dump written when it timed
        # out, both named by the error (nothing was sent).
        self.step: str | None = None
        self.dump: str | None = None
        # The fast end of this question (D3): only in a mode it was measured in (review
        # 2026-11-28, finding 1a), and never again in this question once it was early (1b).
        fast = self.speed.fast_end
        self.fast: FastEnd | None = (
            fast if fast is not None and request.mode.value in fast.modes else None)
        self._fired: tuple[float, str] | None = None  # when the fast end fired, and the digest
        # When the prompt went out and the reply's first text came: kept across an early end,
        # so `reply_start` and `reply_end` still measure the whole reply.
        self._clock: tuple[float, float | None] | None = None

    def uncertain_reason(self, exc: BaseException | None = None) -> str:
        kind = f" ({type(exc).__name__})" if exc is not None else ""
        if exc is not None and isinstance(exc, PlaywrightError) and is_target_gone(exc):
            return f"the Edge window was closed {self.stage} after the prompt was sent"
        return f"the Copilot provider failed {self.stage} after the prompt was sent{kind}"

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    async def run(self, page: Page) -> str:
        # One attempt: a mode confirmed in an earlier tab says nothing about this one
        # (review 2026-11-27, finding 5).
        self.confirmed_mode = None
        self.memory_after = None
        self.typed_into = None
        self._clock = self._fired = None
        self.gave_up = None  # a reason from an earlier attempt never travels with this one
        timings = self.timings
        timings.attempts += 1
        timings.path = "reload"
        if self.reuse is not None:
            with timings.phase("reuse_check"):
                timings.declined = await self.reuse_refusal(page, self.reuse)
            if timings.declined is None:
                timings.path = "reuse"
        if timings.path == "reuse":
            with timings.phase("guard"):
                await self.guard(page)  # the checks of the old path still run, all of them
        else:
            await self.open_conversation(page)
        with timings.phase("mode"):
            await self.apply_mode(page)
        users = self.locators.user_turn.resolve(page)
        assistants = self.locators.assistant_turn.resolve(page)
        users_before = await users.count()
        self.compare_turns(users_before)
        # The last user turn before sending: the new one comes after it, and the answer after
        # the new one. Indices computed before sending are not used: a history that arrives
        # late is inserted above and moves them (review 2026-11-26, defect 2).
        last_user = await users.last.element_handle() if users_before else None
        self.assistants_at_send = await assistants.count()
        self.users_at_send = users_before
        # The turns shown now, by identity: after sending, only an unmarked one is new.
        await users.evaluate_all(MARK_SEEN_JS, True)
        await assistants.evaluate_all(MARK_SEEN_JS, False)
        try:
            composer = await self.find_composer(page)
            expected = editor_length(self.request.prompt)
            with timings.phase("type"):
                self.step = "focusing the message box"
                near = await buttons_near(page, composer) if self.plan.learning else None
                self.step = "typing the prompt"
                await self.put_prompt(page, composer, expected)
                if near is not None:
                    # Without a measurement: a button that typing showed or enabled by the
                    # editor sends; with none, Enter does (as the probe's discovery decides).
                    button = await send_button(page, composer, near)
                    if button is not None:
                        self.locators = self.locators.model_copy(
                            update={"send_with": "button", "send": button})
            with timings.phase("send"):
                self.step = "pressing send"
                await self.send(composer)
        except PlaywrightTimeoutError:
            if not self.sent:
                await self.dump_before_sending(page)
            raise
        while True:
            self.stage = "while waiting for the answer"
            text, cut = await self.await_reply(page, composer, users, last_user, assistants)
            self.stage = "while waiting for the conversation identifier"
            with timings.phase("identifier"):
                await self.await_identifier(page)
            with timings.phase("post"):
                self.still_this_conversation(page)
                await self.reread_mode(page)
            if timings.end != "signal":
                break
            with timings.phase("recheck"):
                early = await self.early_end(page, composer, assistants)
            if not early:
                break
            # The reply went on after the fast end: never the shorter text. Back to waiting,
            # by the old rule only, and the attempt says so (review 2026-11-28, 1b and 1c).
            timings.early_endings += 1
            self.fast = None
            for name in ("reply_end", "read"):  # measured again when the reply really ends
                timings.phases_ms.pop(name, None)
        if self.speed.reuse_tab and self.keep_memory:
            self.memory_after = await self.remember(page, users, assistants)
        if cut:
            self.events.truncated()
            self.events.warn(
                f"the answer was longer than what is read from the page (at most "
                f"{REPLY_MAX_CHARS} characters, {REPLY_MAX_NODES} elements and "
                f"{REPLY_MAX_DEPTH} levels); only the first part was read. The whole answer "
                "is in Edge"
            )
        return clean_reply(text)

    def still_this_conversation(self, page: Page) -> None:
        """When the answer ends, the address must still name the session's conversation: if
        the platform filed the prompt in another one, the answer belongs to that one."""
        remote = self.request.remote_ref
        if remote is not None and self.ref.identifier_in(page.url) != remote:
            raise ProviderUncertain(
                "the answer ended in another remote conversation than this session's, so it "
                "is not shown and the session keeps its own; the prompt was not resent"
            )

    # -- the response mode (change response-mode, D2 to D4) -----------------------------------

    def _other_controls(self) -> tuple[LocatorSpec, ...]:
        loc = self.locators
        return tuple(s for s in (loc.composer, loc.send, loc.stop, loc.new_conversation)
                     if s is not None)

    def _report_mode(self, mode: ResponseMode) -> None:
        """A change seen after the prompt went out (D4): recorded at once."""
        self.confirmed_mode = mode
        self.on_mode(mode)

    async def apply_mode(self, page: Page) -> None:
        """Set the request's mode with the measured selector and read it back, before anything
        is typed. `auto` without a measured automatic option leaves the page as it is, and
        `auto` never fails because of the selector (D2); `quick` and `deep` fail here when the
        page does not confirm them (D3). Either way the page must still show this session's
        conversation with the same turns."""
        mode = self.request.mode
        control = self.plan.measurement.response_mode
        if control is None or mode.value not in control.options:
            if mode is ResponseMode.AUTO:
                return
            raise ModeNotConfirmed(  # check_mode refused this already; never reached in use
                f"the response mode {mode} is not in the measurement; nothing was sent"
            )
        users = self.locators.user_turn.resolve(page)
        last_before = await users.last.element_handle() if await users.count() else None
        reference = self.ref.identifier_in(page.url)
        selector = _ModeSelector(page, control, self._other_controls())
        unusable = await selector.unusable()
        if unusable is not None:  # finding 4: nothing of this selector is clicked
            if mode is ResponseMode.AUTO:
                self.events.warn(f"the measured response-mode selector is not used ({unusable}); "
                                 "the question goes with the mode the page is in. Measure the "
                                 "selector again (copilot_probe.py response-mode)")
                return
            raise ModeNotConfirmed(
                f"the response mode {mode} could not be confirmed on the page ({unusable}); "
                "nothing was clicked or typed and nothing was sent. Measure the selector again "
                "(copilot_probe.py response-mode)"
            )
        confirmed: ResponseMode | None = None
        try:
            confirmed = await selector.select(mode)
            problem = None if confirmed is mode else f"the page shows {confirmed or 'no mode'}"
        except _NotConfirmed as exc:
            problem = str(exc)
        except PlaywrightError as exc:
            if page.is_closed() or is_target_gone(exc):
                raise
            problem = f"the page did not respond to the selector ({type(exc).__name__})"
        # As `guard` does (finding 1): the address still names the conversation and no user
        # turn came after the last one; a count would also change with a late history.
        if self.ref.identifier_in(page.url) != reference or \
                await users.evaluate_all(NEW_TURN_SINCE_JS, last_before):
            raise ProviderError(
                "the page changed its conversation while the response mode was set, so nothing "
                "was typed and nothing was sent; the session keeps its conversation. Ask again, "
                "or measure the selector again (copilot_probe.py response-mode)"
            )
        try:
            still_open = await selector.is_open()
        except PlaywrightError as exc:
            if page.is_closed() or is_target_gone(exc):
                raise
            still_open = True
        if still_open:  # finding 2: nothing is typed under an open list, in any mode
            raise ProviderError(
                "the list of response modes stayed open after the mode was chosen, so nothing "
                "was typed and nothing was sent. Close it in the Edge window and ask again"
            )
        await self.guard(page)
        if problem is None:
            self.confirmed_mode = mode  # recorded when the prompt goes out (`send`)
            return
        if mode is ResponseMode.AUTO:
            self.events.warn(
                f"the automatic response mode could not be confirmed on the page ({problem}); "
                "the question goes with the mode the page is in"
            )
            self.confirmed_mode = confirmed
            return
        raise ModeNotConfirmed(
            f"the response mode {mode} could not be confirmed on the page ({problem}); nothing "
            "was typed and nothing was sent"
        )

    async def reread_mode(self, page: Page) -> None:
        """After the answer: the mode the page is in now, if it changed by itself (D4). Read
        only; nothing here changes the request's state."""
        control = self.plan.measurement.response_mode
        if self.confirmed_mode is None or control is None:
            return
        now: ResponseMode | None = None
        selector = _ModeSelector(page, control, self._other_controls())
        try:
            async with asyncio.timeout(max(0.1, min(MODE_REREAD_S, self.remaining()))):
                now = await selector.read()
        except (PlaywrightError, TimeoutError, _NotConfirmed):
            now = None
        if not await selector.close():
            self.events.warn("the list of response modes stayed open after it was read again; "
                             "close it in the Edge window")
        if now is None:
            self.events.warn(
                "the response mode could not be read again after the answer; the record keeps "
                f"the mode confirmed before sending ({self.confirmed_mode})"
            )
        elif now is not self.confirmed_mode:
            self._report_mode(now)

    # -- before sending ---------------------------------------------------------------------

    async def open_conversation(self, page: Page) -> None:
        ref, remote = self.ref, self.request.remote_ref
        target = self.plan.url if remote is None else ref.url_for(self.plan.url, remote)
        assert target is not None
        ready_by = min(self.deadline, time.monotonic() + self.settings.copilot_ready_timeout_s)
        timings = self.timings
        try:
            with timings.phase("navigate"):
                await page.goto(target, wait_until="commit",
                                timeout=_ms(ready_by - time.monotonic()))
        except PlaywrightError as exc:
            if page.is_closed() or is_target_gone(exc):
                raise
            # A slow or failed load is judged below, by what the page shows in time.
        with timings.phase("ready"):
            await self.wait_ready(page, ready_by)
        if self.plan.learning:
            # Looking only: the probe's editor rule on the ready page, before anything is typed.
            composer = await learn_composer(page)
            if composer is not None:
                self.locators = self.locators.model_copy(update={"composer": composer})
        with timings.phase("settle"):
            await self.settle(page, ready_by)
        with timings.phase("history"):
            await self.wait_history(page, ready_by)
        with timings.phase("guard"):
            await self.guard(page)

    # -- asking the held tab again without reloading (change copilot-turn-speed, D2) --------

    async def reuse_refusal(self, page: Page, memory: _TabMemory) -> str | None:
        """Why this tab must not be asked again without reloading; None when it may.

        Trusted means, all of it, read without touching the page: the same tab that answered
        this session's last question in this very conversation less than REUSE_MAX_IDLE_S
        ago; the address names that conversation; the page is the ready chat on the
        configured host; the turns are exactly those the tab showed after that answer (the
        same number, the same last question and answer elements, still in the page); no reply
        is in progress and the editor is empty. Any doubt, including any error of the page,
        is a refusal: the question then reloads as before."""
        remote = self.request.remote_ref
        if memory.page is not page:
            return "new tab"
        if remote is None:
            return "no conversation"
        if memory.session_id != self.request.session_id or memory.remote_ref != remote:
            return "other session"
        if time.monotonic() - memory.at > REUSE_MAX_IDLE_S:
            return "idle"
        if self.ref.identifier_in(page.url) != remote or host_of(page.url) != self.host:
            return "address"
        try:
            if await classify(page, self.plan.measurement, self.host) is not PageState.READY:
                return "page state"
            users = self.locators.user_turn.resolve(page)
            assistants = self.locators.assistant_turn.resolve(page)
            if (await users.count(), await assistants.count()) != (memory.users, memory.assistants):
                return "turns"
            if not await users.evaluate_all(SAME_LAST_TURNS_JS, [memory.last_user, memory.answer]):
                return "turns"
            stop = self.locators.stop
            if stop is not None and await stop.resolve(page).count() and \
                    await stop.resolve(page).first.is_visible():
                return "busy"
            if await _editor_length(self.locators.composer.resolve(page).first) != 0:
                return "busy"
        except PlaywrightError as exc:
            if page.is_closed() or is_target_gone(exc):
                raise
            return "error"
        return None

    async def remember(self, page: Page, users: Locator, assistants: Locator) -> _TabMemory | None:
        """What the tab shows after this answer, for the next question of this session."""
        remote = self.request.remote_ref or self.bound_id
        if remote is None or self._new_user is None or self._reply is None:
            return None
        try:
            # The reply element read, never the turn now at the index it had then: the page
            # may have removed an older turn since (review of b69f6bf, finding 3).
            answer = self._reply
            return _TabMemory(page, self.request.session_id, remote, await users.count(),
                              await assistants.count(), self._new_user, answer, time.monotonic())
        except PlaywrightError:
            return None

    async def wait_history(self, page: Page, ready_by: float) -> None:
        """When reopening, wait (at most HISTORY_WAIT_S) until the conversation shows the
        turns this session completed in it: a history can arrive after the page stopped
        changing (review 2026-11-26, defect 2). It may show fewer and stay so (the real list
        is virtualized, D6): some turns, unchanged for SETTLE_S, are enough. None at all is a
        conversation that is gone, even if the address kept its identifier (defect 3)."""
        need = self.request.completed_turns if self.request.remote_ref is not None else 0
        if need == 0:
            return
        users = self.locators.user_turn.resolve(page)
        until = min(ready_by, time.monotonic() + HISTORY_WAIT_S)
        seen, changed = await users.count(), time.monotonic()
        while seen < need and time.monotonic() < until:
            if seen > 0 and time.monotonic() - changed >= SETTLE_S:
                break  # a part of a long conversation, shown and stable
            await asyncio.sleep(STATE_POLL_S)
            now = await users.count()
            if now != seen:
                seen, changed = now, time.monotonic()
        if seen == 0:
            raise _lost()

    async def wait_ready(self, page: Page, ready_by: float) -> None:
        state, since = PageState.UNKNOWN, time.monotonic()
        waited_since = since
        other_since: float | None = None  # the measured editor missing, another one shown
        while True:
            now_state = await classify(page, self.plan.measurement, self.host)
            if now_state is not state:
                state, since = now_state, time.monotonic()
            held = time.monotonic() - since
            if state is PageState.READY:
                return
            if state is PageState.UNKNOWN and not self.plan.learning:
                # Another variant of the page than the measured one (another account, say):
                # the measured editor stays missing while a message box is shown. Then this
                # question finds its controls on the page, as without a measurement.
                anywhere = await classify(page, default_measurement(Learned()), self.host)
                if anywhere is not PageState.READY:
                    other_since = None
                elif other_since is None:
                    other_since = time.monotonic()
                elif time.monotonic() - other_since >= SETTLE_S:
                    self.use_page_controls()
                    state, since = PageState.UNKNOWN, time.monotonic()
                    continue
            if state is PageState.CLOSED:
                raise _TabGone("the Edge window was closed before the prompt was sent")
            if state is PageState.LOGIN and held >= STATE_PERSIST_S:
                raise _sign_in_needed()
            if time.monotonic() >= ready_by:
                if state is PageState.LOGIN:
                    raise _sign_in_needed()
                if state is PageState.GUEST:
                    raise ProviderError(
                        guest_page_advice(self.plan.url, recorded_ready_path(self.settings.data_dir))
                        + ". Nothing was sent"
                    )
                self.gave_up = ProviderTimeout(
                    "the Copilot page was not ready in time "
                    f"(HARNESS_COPILOT_READY_TIMEOUT_S is {self.settings.copilot_ready_timeout_s:g} s, "
                    "within HARNESS_REQUEST_TIMEOUT_S); nothing was sent; "
                    + await self.not_ready_seen(page, state, waited_since, ready_by)
                    + (SIGN_IN_FINISHING if host_of(page.url).startswith("login.")
                       else NO_EDITOR_ADVICE if self.plan.learning else "")
                )
                raise self.gave_up
            await asyncio.sleep(STATE_POLL_S)

    async def not_ready_seen(self, page: Page, state: PageState, waited_since: float,
                             ready_by: float) -> str:
        """What the page showed when the readiness wait ran out, by structure only: its
        address without the query, the editor and the user turns found, the state, and which
        bound ended the wait. Never a text of the page (Windows parity 3)."""
        now = time.monotonic()
        bound = ("HARNESS_REQUEST_TIMEOUT_S, which counts the start of Edge"
                 if ready_by >= self.deadline else "HARNESS_COPILOT_READY_TIMEOUT_S")
        timing = (f"waited {now - waited_since:.1f} s, {now - self.started:.1f} s since the "
                  f"request started, ended by {bound}")
        # Bounded: an element removed between two reads makes Playwright wait for it, and a
        # busy renderer holds even `count()` (review of windows-parity-3, finding 2). At most
        # NOT_READY_READ_S and half of what is left before the request's own deadline, so the
        # rest of the reserve still closes Edge; nothing here may raise instead of the timeout.
        left = self.started + self.request.timeout_s - now
        budget = min(NOT_READY_READ_S, max(0.0, left / 2))
        try:
            async with asyncio.timeout(budget):
                editor = self.locators.composer.resolve(page)
                matched = await editor.count()
                visible = matched > 0 and await editor.first.is_visible()
                enabled = visible and await editor.first.is_enabled(timeout=budget * 1000)
                users = await self.locators.user_turn.resolve(page).count()
            where = address(page.url)
        except Exception:  # noqa: BLE001 - a diagnostic that fails says so and nothing more
            return f"{timing}; the page could not be read"
        shown = ("visible and enabled" if enabled else "visible, not enabled" if visible
                 else "not visible")
        return (f"{timing}; page {where}, state {state}, editor {matched} matched, {shown}, "
                f"{users} user turns")

    async def settle(self, page: Page, ready_by: float) -> None:
        """Wait until the page stops adding elements: a key press on a page still rendering
        was lost on the real page. Bounded; a page that keeps changing is used as it is."""
        last, same_since = -1, time.monotonic()
        while time.monotonic() < ready_by:
            count = await page.locator("*").count()
            if count != last:
                last, same_since = count, time.monotonic()
            elif time.monotonic() - same_since >= SETTLE_S:
                return
            await asyncio.sleep(STATE_POLL_S)

    async def guard(self, page: Page) -> None:
        """Right before typing and again before sending: the chat, on the configured host,
        and when reopening, the session's own conversation (D6, D7)."""
        state = await classify(page, self.plan.measurement, self.host)
        if state is PageState.CLOSED:
            raise _TabGone("the Edge window was closed before the prompt was sent")
        if state is PageState.LOGIN:
            raise _sign_in_needed()
        if state is not PageState.READY or host_of(page.url) != self.host:
            raise ProviderError("the Copilot page stopped being ready before sending; nothing was sent")
        remote = self.request.remote_ref
        users = await self.locators.user_turn.resolve(page).count()
        if remote is None:
            # A new conversation only: an address with an identifier, or turns already on the
            # page, is some other conversation (the new-chat address can restore the last
            # one), and typing there would mix two sessions (review 2026-11-26, SEC-02).
            if self.ref.identifier_in(page.url) is not None or users:
                raise ProviderError(
                    "the new-chat address showed an existing conversation instead of a new "
                    "one, so nothing was typed; open a new chat in the Edge window and ask again"
                )
            return
        if self.ref.identifier_in(page.url) != remote:
            raise _lost()
        if users == 0 and self.request.completed_turns > 0:
            raise _lost()  # an empty chat that kept the address (review 2026-11-26, defect 3)

    def compare_turns(self, users_visible: int) -> None:
        completed = self.request.completed_turns
        if self.request.remote_ref is None:
            if completed:
                self.events.warn(
                    f"this session completed {completed} question(s) but has no remote "
                    "conversation reference; this question starts a new remote conversation "
                    "without the earlier context"
                )
            return
        if users_visible > completed:
            extra = users_visible - completed
            self.events.warn(
                f"the remote conversation has {extra} more turn(s) than the harness completed; "
                "an uncertain request may have reached it (it stays uncertain and was not resent)"
            )

    async def find_composer(self, page: Page) -> Locator:
        """The message box to type into. Without a measurement, the editor rule names it again
        right now (a reply shown since the page loaded, such as a code viewer with its own
        text box, is never it); when it names none within the ready timeout, nothing is typed
        and nothing was sent."""
        self.step = "finding the message box"
        if not self.plan.learning:
            return self.locators.composer.resolve(page).first
        until = min(self.deadline, time.monotonic() + self.settings.copilot_ready_timeout_s)
        while True:
            composer = await learn_composer(page)
            if composer is not None:
                self.locators = self.locators.model_copy(update={"composer": composer})
                return composer.resolve(page).first
            if time.monotonic() >= until:
                raise ProviderError("no message box was found on the Copilot page (only boxes "
                                    "inside the conversation); nothing was sent. Ask again")
            await asyncio.sleep(POLL_S)

    async def dump_before_sending(self, page: Page) -> None:
        """A step before sending timed out: the structure dump, as for an unrecognised
        question (structure only, no text of the page). Never hides the error."""
        lines = [line for line in self.request.prompt.splitlines() if line.strip()]
        with contextlib.suppress(Exception):
            self.dump = await asyncio.wait_for(write_diagnosis(
                page, self.settings.data_dir, self.request.prompt,
                lines[-1] if lines else "", None), timeout=DUMP_S)

    async def put_prompt(self, page: Page, composer: Locator, expected: int) -> None:
        for _ in range(2):  # a page that resets its editor while loading gets one more fill
            await composer.fill(self.request.prompt, timeout=_ms(self.remaining()))
            got = await _editor_length(composer)
            if got == expected:
                await self.guard(page)  # still the chat, still this conversation
                return
        raise ProviderError(
            f"the editor held {got} of the prompt's {expected} characters, so the prompt "
            "would have been cut; nothing was sent"
        )

    async def send(self, composer: Locator) -> None:
        await self.ready_to_send(composer)
        if self.confirmed_mode is not None:
            self.on_mode(self.confirmed_mode)  # the mode this attempt confirmed (finding 5)
        self.stage = "while sending"
        self.url_at_send = composer.page.url
        if self.plan.learning:
            self.text_at_send = await text_amount(composer.page)
        self.sent = True
        self.on_sent()  # just before the key press: a failure during it counts as sent
        await self.submit(composer)

    async def ready_to_send(self, composer: Locator) -> None:
        """Right before the key press (D13): the editor the composer locator finds still holds
        exactly the prompt and, sending with the button, the send control is shown and
        enabled. A page still switching back after the last answer (a fast end returns as
        soon as the reply is complete) may take a moment; at most SEND_READY_S. An editor
        that lost the prompt (replaced, emptied) gets it typed once more: nothing was sent.
        The element found ready is the one the checks after the press read."""
        page = composer.page
        until = min(self.deadline, time.monotonic() + SEND_READY_S)
        refilled = False
        while True:
            typed = await composer.element_handle(timeout=_ms(min(SEND_READY_S,
                                                                  self.remaining())))
            problem = await self.send_blocker(page, composer, typed)
            if problem is None:
                self.typed_into = typed
                return
            with contextlib.suppress(PlaywrightError):
                await typed.dispose()
            if problem == EDITOR_LOST and not refilled:
                refilled = True
                await self.put_prompt(page, composer, editor_length(self.request.prompt))
                continue
            if time.monotonic() >= until:
                raise ProviderError(
                    f"the Copilot page was not ready to send within {SEND_READY_S:g} s "
                    f"({problem}); nothing was sent. Ask again"
                )
            await asyncio.sleep(POLL_S)

    async def send_blocker(self, page: Page, composer: Locator,
                           typed: ElementHandle) -> str | None:
        """Why the prompt cannot be sent now, in fixed words; None when it can."""
        if not await typed.evaluate(EDITOR_HOLDS_JS, self.expected_text):
            return EDITOR_LOST
        if not await composer.is_editable(timeout=_ms(min(SEND_READY_S, self.remaining()))):
            return "the editor is not editable"
        if self.locators.send_with == "enter":
            return None
        assert self.locators.send is not None  # the schema requires it
        state = await self.locators.send.resolve(page).evaluate_all(SEND_STATE_JS)
        return SEND_STATES.get(state, "the send control cannot be read") if state != 0 else None

    async def submit(self, composer: Locator) -> None:
        # Bounded: the page was ready a moment ago, and a press that waits longer would hold
        # the whole deadline (D13).
        timeout = _ms(min(SEND_READY_S, self.remaining()))
        if self.locators.send_with == "enter":
            await composer.press("Enter", timeout=timeout)
        else:
            assert self.locators.send is not None  # the schema requires it
            page = composer.page
            await self.locators.send.resolve(page).first.click(timeout=timeout)

    async def still_lost(self, page: Page, composer: Locator, users: Locator,
                         last_user: ElementHandle | None, assistants: Locator) -> bool:
        """Whether, read now and all of it, nothing shows the prompt left (D13): no question of
        it on the page, no user or assistant turn added or removed since sending, and the
        editor typed into still in the page, still the page's editor, still holding exactly
        the prompt and still taking a press (editable; the send control shown and enabled).
        Anything else, including any error of the page, is doubt: False. It is the last read
        before the second press and before `PromptNotSent` (review of PR #69, findings 1, 2
        and 4)."""
        typed = self.typed_into
        if typed is None:
            return False
        try:
            return (await users.evaluate_all(NEW_USER_JS, last_user) < 0
                    and await users.count() == self.users_at_send
                    and await assistants.count() == self.assistants_at_send
                    and bool(await self.locators.composer.resolve(page).evaluate_all(
                        SAME_EDITOR_JS, typed))
                    and await self.send_blocker(page, composer, typed) is None)
        except PlaywrightError:
            return False

    # -- after sending ----------------------------------------------------------------------

    async def await_reply(
        self,
        page: Page,
        composer: Locator,
        users: Locator,
        last_user: ElementHandle | None,
        assistants: Locator,
    ) -> tuple[str, bool]:
        """The new reply, once the measured signal holds and its text has not changed for the
        stability window (D8). The new reply is the first assistant turn after the new user
        turn, which is the last user turn and comes after `last_user` (the last one before
        sending), in document order.

        With a measured fast end (change copilot-turn-speed, D3) the reply may end sooner: its
        signal was seen busy after sending, has been done without interruption for the short
        confirmation window, and the text has not changed for that window either. The old end
        stays in the same loop, so a signal that never shows busy, flickers or stays busy
        leaves the stability window to decide, as before."""
        signal = self.plan.measurement.end_signal
        assert signal is not None
        window_s = max(
            self.plan.measurement.stability_window_ms or 0, signal.window_ms or 0
        ) / 1000
        fast = self.fast
        confirm_s = fast.confirm_ms / 1000 if fast is not None else 0.0
        seen_busy = False
        done_since: float | None = None  # the fast signal done without interruption since then
        timings = self.timings
        sent_at, first_text_at = self._clock or (time.monotonic(), None)
        # Back here after an early end (`run`), the question was already found on the page.
        confirmed, resubmitted = self._clock is not None, False
        unchanged = True
        pressed_at = sent_at
        digest, since = None, time.monotonic()
        new_user: ElementHandle | None = None
        turn: ElementHandle | None = None
        while True:
            if self.remaining() <= 0:
                if self.learn_turns and new_user is None:  # nothing recognised: say what was seen
                    raise ProviderUncertain(await self.unrecognised(page))
                raise ProviderUncertain(
                    "the answer did not finish before the deadline (HARNESS_REQUEST_TIMEOUT_S)"
                )
            self.try_bind(page)
            # Learned only while the turn locators (a known variant's, or learned before) find
            # nothing: they are tried first.
            if self.learn_turns and new_user is None and not await users.count():
                learned = await learn_turns(page, self.request.prompt, self.typed_into)
                if learned is not None:
                    self.learn_turns = False
                    self.locators = self.locators.model_copy(
                        update={"user_turn": learned[0], "assistant_turn": learned[1]})
                    users = self.locators.user_turn.resolve(page)
                    assistants = self.locators.assistant_turn.resolve(page)
                    new_user = turn = None
                    self.save_learned()
            # The new user turn and its reply as elements: every read below is of that element
            # wherever the page moves it, never of whatever is now at its index. Each poll
            # checks they still are what a fresh search would find (one call each) and takes
            # them again only when not, so a poll costs no more page calls than before.
            if new_user is None or not await users.evaluate_all(IS_NEW_USER_JS,
                                                                [last_user, new_user]):
                new_user = await _new_user_turn(users, last_user)
                if new_user is not None and self.plan.learning and not await is_question(
                        page, self.request.prompt, new_user):
                    new_user = None  # a turn, but not the one just sent
            if turn is not None and (new_user is None or not await assistants.evaluate_all(
                    IS_ANSWER_JS, [new_user, turn])):
                with contextlib.suppress(PlaywrightError):
                    await turn.dispose()
                turn = None
            if turn is None:
                turn = await reply_element(assistants, new_user)
            if fast is not None:
                # The signal is read before the text: a reply only grows, so text read after
                # the signal is at least as complete as it was when the signal was read.
                turn_now = turn
                done = await self.fast_signal_done(page, composer, turn_now, fast)
                # Busy counts only once the reply exists: a signal already busy before
                # sending (a leftover stop control) says nothing about it (finding 1e).
                if done is False and turn_now is not None:
                    seen_busy, done_since = True, None
                elif done is False:
                    done_since = None
                elif done is True and seen_busy and done_since is None:
                    done_since = time.monotonic()
            if new_user is not None:
                confirmed = True  # the question is on the page: it left
            if not confirmed and turn is None:
                # D13. `unchanged`: since the press, every read showed the prompt still lost
                # (`still_lost`). Once anything else is seen it stays False: the state is in
                # doubt for good, and doubt is never pressed again nor reported not sent.
                # A page that shows an error or a usage notice as a turn and puts the prompt
                # back is never sent to twice, nor reported not sent.
                waited = time.monotonic() - pressed_at
                if unchanged:
                    # The last read before acting: nothing is read between it and the press
                    # or the report (review of PR #69, finding 4).
                    unchanged = await self.still_lost(page, composer, users, last_user,
                                                      assistants)
                if unchanged and waited >= RESUBMIT_AFTER_S:
                    if resubmitted:
                        raise PromptNotSent(
                            "the page still holds the prompt and shows no question after two "
                            "key presses"
                        )
                    resubmitted = True  # the prompt never left: press once more, never again
                    self.events.warn(
                        "the key press seemed lost (no question appeared on the page and the "
                        "editor still held the prompt); it was pressed once more"
                    )
                    await self.submit(composer)
                    pressed_at = time.monotonic()
                elif (not unchanged and time.monotonic() - sent_at >= USER_TURN_WAIT_S
                      and self.plan.learning and await question_shown(page, self.request.prompt)):
                    # The question is on the page, its reply not yet: the request's deadline
                    # governs from here, not the recognition window.
                    confirmed = True
                elif not unchanged and time.monotonic() - sent_at >= USER_TURN_WAIT_S:
                    if self.plan.learning:
                        raise ProviderUncertain(await self.unrecognised(page))
                    raise ProviderUncertain(
                        f"no question appeared on the page within {USER_TURN_WAIT_S:g} s of "
                        "sending, and what the page shows does not prove the prompt stayed "
                        "behind; it may have reached Copilot. In the Edge window, if your last "
                        "message is not there, it did not arrive and you can repeat it"
                    )
            if turn is not None:
                read_at = time.monotonic()
                text, cut = await read_reply(turn, self.code_label)
                read_s = time.monotonic() - read_at
                now = _digest(text)
                if now != digest:
                    digest, since = now, time.monotonic()
                if first_text_at is None and text.strip():
                    first_text_at = read_at
                    timings.add("reply_start", first_text_at - sent_at)
                stable = time.monotonic() - since >= window_s
                end = None
                if text.strip() and stable and await self.signal_met(page, composer, turn):
                    end = "window"
                elif (self.plan.learning and text.strip()
                      and time.monotonic() - since >= ACTION_ROW_WINDOW_S
                      and await shows_action_row(page, turn)):
                    end = "window"  # the reply's action row, then a shorter quiet window
                elif (text.strip() and done_since is not None
                      and time.monotonic() - max(done_since, since) >= confirm_s):
                    end = "signal"
                if end is not None:
                    timings.end = end
                    self._fired = (time.monotonic(), now) if end == "signal" else None
                    self._clock = (sent_at, first_text_at)
                    timings.add("read", read_s)
                    timings.add("reply_end", time.monotonic() - (first_text_at or sent_at))
                    self._new_user = new_user
                    self._reply = turn
                    return text, cut
            await asyncio.sleep(POLL_S)

    async def early_end(self, page: Page, composer: Locator, assistants: Locator) -> bool:
        """After a fast end and the checks that follow it (review 2026-11-28, finding 1b):
        True when the reply grew or its signal went busy again, so the end was early.

        It watches until `confirm_ms` has passed since the rule fired. The identifier and the
        checks after the reply already ran in that time, so only what is left of it is
        waited: about nothing when they took that long, at most `confirm_ms` when they took
        nothing. A pause longer than twice `confirm_ms` is not seen here: the probe only
        writes the rule when none of its timed sends had one (D3)."""
        assert self._fired is not None and self.fast is not None and self._reply is not None
        fired_at, digest = self._fired
        until = fired_at + self.fast.confirm_ms / 1000
        turn = self._reply  # the element read, wherever the page moved it since
        while True:
            if not await turn.evaluate("(t) => t.isConnected"):
                # The page replaced the reply element: what it shows now is not what was read.
                return True
            if await self.fast_signal_done(page, composer, turn, self.fast) is False:
                return True
            text, _ = await read_reply(turn, self.code_label)
            if _digest(text) != digest:
                return True
            if time.monotonic() >= until or self.remaining() <= 0:
                return False
            await asyncio.sleep(POLL_S)

    async def fast_signal_done(self, page: Page, composer: Locator, turn: ElementHandle | None,
                               fast: FastEnd) -> bool | None:
        """The fast-end signal now: True done, False busy, None cannot tell yet (D3)."""
        loc = self.locators
        if fast.signal == "stop_hidden":
            assert loc.stop is not None  # the schema requires it
            stop = loc.stop.resolve(page)
            return not (await stop.count() and await stop.first.is_visible())
        if fast.signal == "done_control":
            assert loc.response_done_control is not None
            if turn is None:
                return None
            return await holds_control(loc.response_done_control, page, turn)
        if fast.signal == "aria_busy":
            if loc.busy_region is not None:
                region = loc.busy_region.resolve(page)
                if not await region.count():
                    return None
                return await region.last.get_attribute("aria-busy") != "true"
            if turn is None:
                return None
            return await turn.get_attribute("aria-busy") != "true"
        send_ok = loc.send is None or await loc.send.resolve(page).first.is_visible()
        return bool(send_ok and await composer.is_editable())

    async def signal_met(self, page: Page, composer: Locator, turn: ElementHandle) -> bool:
        signal = self.plan.measurement.end_signal
        assert signal is not None
        loc = self.locators
        if signal.name == "stop_hidden" and loc.stop is not None:
            stop = loc.stop.resolve(page)
            return await stop.count() == 0 or not await stop.first.is_visible()
        if signal.name == "done_control" and loc.response_done_control is not None:
            return await holds_control(loc.response_done_control, page, turn)
        if signal.name == "aria_busy":
            region = loc.busy_region.resolve(page).last if loc.busy_region else turn
            return await region.get_attribute("aria-busy") != "true"
        if signal.name == "send_ready":
            send_ok = loc.send is None or await loc.send.resolve(page).first.is_visible()
            return send_ok and await composer.is_editable()
        return True  # text_stable: the stability window is the signal

    async def unrecognised(self, page: Page) -> str:
        """Without a measurement, the question was sent and not recognised on the page: what
        the person can do. Never resent."""
        seen = ""
        try:
            grown = await text_amount(page) - (self.text_at_send or 0)
            # More new text than the whole question could show: an answer is there.
            if self.text_at_send is not None and grown > len("".join(self.request.prompt.split())):
                seen = "New text appeared on the page after sending, so Copilot probably answered. "
        except PlaywrightError:
            pass
        lines = [line for line in self.request.prompt.splitlines() if line.strip()]
        try:
            name = await write_diagnosis(page, self.settings.data_dir, self.request.prompt,
                                         lines[-1] if lines else "", self.typed_into)
        except Exception:  # noqa: BLE001 - a diagnosis that fails never hides the outcome
            name = None
        report = (f"what the page is made of there is in {name} in the copilot folder of the "
                  "data folder (structure only, no text of the page); attach it to a report"
                  if name else "to report it, attach the file that `ai-harness copilot "
                  "structure` writes (structure only, no text of the page)")
        return (f"{seen}The harness could not recognise your question on the Copilot page, so "
                "the answer was not read here; it is in the Edge window. It was not sent again. "
                f"{report[0].upper()}{report[1:]}")

    def use_page_controls(self) -> None:
        """From now on in this question: built-in values and controls found on the page."""
        learned = load_learned(self.settings.data_dir)
        measurement = default_measurement(learned)
        self.plan = dataclasses.replace(self.plan, measurement=measurement, learning=True,
                                        ref=measurement.conversation_ref or UNLEARNED_REF)
        self.locators = measurement.locators
        self.ref = self.plan.ref
        self.code_label = None
        self.fast = None
        self.speed = TurnSpeed()  # the measured optimisations belong to the measured page
        self.learn_turns = self.request.remote_ref is None

    def save_learned(self) -> None:
        """Keep what this question learned for the next ones (selectors and the shape of the
        reference only). A failure to write only means learning again next time."""
        loc = self.locators
        turns = loc.user_turn != UNLEARNED and loc.assistant_turn != UNLEARNED
        learned = Learned(user_turn=loc.user_turn if turns else None,
                          assistant_turn=loc.assistant_turn if turns else None,
                          conversation_ref=None if self.ref == UNLEARNED_REF else self.ref)
        with contextlib.suppress(OSError):
            save_learned(self.settings.data_dir, learned)

    def try_bind(self, page: Page) -> None:
        """Report the identifier as soon as the platform puts it in the URL (D6)."""
        if self.bound:
            return
        identifier = self.ref.identifier_in(page.url)
        if identifier is not None:
            self.bound = True
            self.bound_id = identifier
            self.events.bound(identifier)

    async def await_identifier(self, page: Page) -> None:
        """The reply is complete; the identifier may still be on its way (D6, window 3)."""
        until = min(self.deadline, time.monotonic() + ID_WAIT_AFTER_END_S)
        while not self.bound and time.monotonic() < until:
            if self.plan.learning and self.ref.identifier_in(page.url) is None:
                # Learned now, or again when this page files conversations elsewhere.
                ref = learn_reference(self.url_at_send, page.url)
                if ref is not None:
                    self.ref = ref
                    self.save_learned()
            self.try_bind(page)
            await asyncio.sleep(POLL_S)
        if not self.bound:
            self.events.warn(
                "Copilot answered, but the conversation identifier did not reach the address "
                "in time, so this session has no remote conversation reference; the next "
                "question starts a new remote conversation without this context"
            )


def _lost() -> RemoteConversationLost:
    return RemoteConversationLost(
        "the remote conversation of this session could not be found again, so nothing "
        "was sent and the session is now closed. Create a new session to go on"
    )


def _sign_in_needed() -> AuthenticationRequired:
    return AuthenticationRequired(
        "Copilot asks to sign in again; nothing was sent. Run `ai-harness login`, sign in "
        "in the Edge window, and ask again"
    )


# The turns on the page right before sending, kept by identity (a WeakSet on the page's
# window, replaced at each send): a page that virtualises its list removes older turns when a
# new one mounts and mounts them again (as new elements) when scrolled to, so neither a count,
# an index nor the document position of a removed turn tells the new question apart.
SEEN_KEY = "__aiHarnessSeenTurns"
MARK_SEEN_JS = f"""(turns, fresh) => {{
  if (fresh || !(window.{SEEN_KEY} instanceof WeakSet)) window.{SEEN_KEY} = new WeakSet();
  for (const t of turns) window.{SEEN_KEY}.add(t);
}}"""
# Index of the last user turn if it is new: not one of the turns marked before sending (when
# they were marked), and after `previous` while that is still in the page (or `previous` is
# None and there is one): the user turn of the prompt just sent. -1 otherwise. A removed
# `previous` says nothing: the position of an element no longer in the page is arbitrary.
NEW_USER_JS = f"""(turns, previous) => {{
  const last = turns.length - 1;
  if (last < 0) return -1;
  const seen = window.{SEEN_KEY};
  if (seen instanceof WeakSet && seen.has(turns[last])) return -1;
  if (previous === null || !previous.isConnected) return last;
  if (turns[last] === previous) return -1;
  return previous.compareDocumentPosition(turns[last]) & Node.DOCUMENT_POSITION_FOLLOWING ? last : -1;
}}"""
# Whether the tab still ends with the question and answer it showed after its last answer:
# both still in the page, the question the last user turn, the answer after it (D2).
SAME_LAST_TURNS_JS = """(turns, [user, answer]) => user.isConnected && answer.isConnected
  && turns[turns.length - 1] === user
  && !!(user.compareDocumentPosition(answer) & Node.DOCUMENT_POSITION_FOLLOWING)"""
# Whether `t` was on the page before sending (marked by MARK_SEEN_JS).
_SEEN_JS = f"((t) => window.{SEEN_KEY} instanceof WeakSet && window.{SEEN_KEY}.has(t))"
# Index of the first assistant turn after `user` in document order that was not on the page
# before sending; -1 if none yet.
ANSWER_AFTER_JS = f"""(turns, user) => turns.findIndex(
  (t) => !{_SEEN_JS}(t) && user.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING)"""


# Whether `handle` is, now, the user turn NEW_USER_JS finds.
IS_NEW_USER_JS = f"""(turns, [previous, handle]) => {{
  const index = ({NEW_USER_JS})(turns, previous);
  return index >= 0 && turns[index] === handle;
}}"""


async def _new_user_turn(users: Locator, previous: ElementHandle | None) -> ElementHandle | None:
    """The user turn of the prompt just sent, as an element checked to be it after it was
    taken; None when there is none yet, or when the page kept moving it. Like
    `reply_element`: the page may remove an older turn between finding the index and taking
    it, and the index then names nothing (a Locator waits its whole timeout) or another turn
    (gate of 4866c77, `[end-off]`)."""
    for _ in range(3):
        index = await users.evaluate_all(NEW_USER_JS, previous)
        if index < 0:
            return None
        try:
            handle = await users.nth(index).element_handle(timeout=REPLY_HANDLE_MS)
        except PlaywrightError:
            continue  # it moved in between: look again
        if await users.evaluate_all(IS_NEW_USER_JS, [previous, handle]):
            return handle
        await handle.dispose()
    return None


async def _answer_after(assistants: Locator, user: ElementHandle) -> int | None:
    index = await assistants.evaluate_all(ANSWER_AFTER_JS, user)
    return None if index < 0 else int(index)


async def reply_turn(users: Locator, assistants: Locator,
                     last_user: ElementHandle | None) -> tuple[ElementHandle | None, int | None]:
    """The user turn of the prompt just sent and the index, among `assistants`, of its reply:
    the last user turn if it comes after `last_user` (the last one before sending), then the
    first assistant turn after it in document order; None for what is not there yet.

    Found by document order, not by counting: a page that unmounts older turns while it
    replies keeps the count where it was. The probe's `speed` step calls this very function
    and then `reply_element`, as `await_reply` takes the same two turns (`_new_user_turn`,
    `reply_element`), so the turn it judges is the turn read there (bugfix/probe-long-prompts)."""
    new_user = await _new_user_turn(users, last_user)
    answer = await _answer_after(assistants, new_user) if new_user is not None else None
    return new_user, answer


# Whether `handle` is, now, the first assistant turn after `user` in document order.
IS_ANSWER_JS = f"""(turns, [user, handle]) => turns.find(
  (t) => !{_SEEN_JS}(t) && user.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING)
  === handle"""
# Whether one of `controls` is inside `turn`.
HOLDS_JS = "(controls, turn) => controls.some((c) => turn.contains(c))"


async def reply_element(assistants: Locator, new_user: ElementHandle | None) -> ElementHandle | None:
    """The reply element itself (the first assistant turn after `new_user`), checked to be it
    after it was taken; None when there is none, or when the page kept moving it.

    Reads of a reply go to this element, never to an index: between finding the index and
    reading, a page may remove an older turn, and the index then names nothing (a Locator
    read there waits for its whole timeout) or another turn (review of b69f6bf, findings 2
    and 3). An element handle waits for nothing, and stays the reply wherever it moves."""
    if new_user is None:
        return None
    for _ in range(3):
        index = await _answer_after(assistants, new_user)
        if index is None:
            return None
        try:
            handle = await assistants.nth(index).element_handle(timeout=REPLY_HANDLE_MS)
        except PlaywrightError:
            continue  # it moved in between: look again
        if await assistants.evaluate_all(IS_ANSWER_JS, [new_user, handle]):
            return handle
        await handle.dispose()
    return None


async def holds_control(spec: LocatorSpec, page: Page, turn: ElementHandle) -> bool:
    """Whether `turn` holds an element `spec` matches, read without waiting for anything."""
    return bool(await spec.resolve(page).evaluate_all(HOLDS_JS, turn))


async def _editor_length(composer: Locator) -> int:
    return int(await composer.evaluate(EDITOR_LENGTH_JS))


def _ms(seconds: float) -> float:
    return max(1.0, seconds * 1000)
