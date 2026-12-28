"""What `browser.read` returns of a page: compact visible text and the interactive elements.

Two halves. `SNAPSHOT_JS` runs in the page and returns plain data: the visible text of one
region (the element a selector names; else the page's main region, `<main>`, `[role=main]` or
an `<article>`, without its navigation, side bars, search boxes and menus; else its body
without those nor the page's own header and footer) as lines (headings `## `, list items
`- `, table cells ` | `, inline text joined), how long the whole page's text is, and the
interactive elements that are visible, each with its role, its accessible name, a short value
for a text field (never for a password or a one-time code) and a CSS selector that finds it
again. Hidden nodes (`display: none`, `visibility: hidden`, `aria-hidden`, `hidden`, zero
size, or placed off the page at negative coordinates) are skipped.

`compose` (pure Python, unit-tested on plain data) turns that into the tool's text: blank
runs collapsed, the text from an offset cut at a line's end within the read's size with a
line that says which characters it shows and the offset of the next part, and, with the
first part only, the element list numbered with stable handles (`e12`) and capped with a
count. `find` searches the whole text of the last read of the page. Everything here is
foreign text: the caller marks it so.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

READ_MAX_CHARS = 12_000  # the most one read may ever return (the loop's own budget)
# One part of a read by default: what fits Copilot's default 8000-character message with a
# results turn's fixed text; the loop sizes it down further when it knows less fits.
READ_PAGE_CHARS = 6_000
OFFSET_MAX = 2_000_000
MAX_ELEMENTS = 40  # listed with the first part of a read; the rest are counted
MAX_CONTROLS = 120  # listed by `mode` `controls`
FIND_MAX_CHARS = 64
FIND_CONTEXT_LINES = 2
FIND_MAX_HITS = 20
NAME_MAX_CHARS = 80
VALUE_MAX_CHARS = 60

# The page-side helpers every script below shares: visibility, role, accessible name, a safe
# value, a description for the boxes (where a link or a submit goes) and a CSS path.
_HELPERS = r"""
  const NAME_MAX = args.nameMax, VALUE_MAX = args.valueMax;
  const seen = new Map();
  function hidden(el) {
    if (seen.has(el)) return seen.get(el);
    let result = false;
    if (el.hidden || el.getAttribute('aria-hidden') === 'true') result = true;
    else {
      const style = getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' ||
          style.visibility === 'collapse' || parseFloat(style.opacity) === 0 ||
          parseFloat(style.fontSize) === 0 ||
          /rect\(\s*0(px)?[\s,]+0(px)?[\s,]+0(px)?[\s,]+0(px)?\s*\)/.test(style.clip) ||
          /inset\(\s*50%/.test(style.clipPath)) result = true;
      else if (style.display !== 'contents') {
        const r = el.getBoundingClientRect();
        // A positioned element pushed past the page's width is a hiding trick: what a reader
        // of the page cannot scroll to is not read (the scroll width grows with it).
        const width = Math.max(document.documentElement.clientWidth, window.innerWidth);
        const placed = style.position === 'absolute' || style.position === 'fixed';
        if ((r.width === 0 && r.height === 0 && style.overflow !== 'visible') ||
            r.right + window.scrollX < 0 || r.bottom + window.scrollY < 0 ||
            (placed && r.left + window.scrollX >= width)) result = true;
      }
    }
    seen.set(el, result);
    return result;
  }
  function visible(el) {
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      if (hidden(node)) return false;
    }
    return true;
  }
  const clip = (text, max) => {
    const t = (text || '').replace(/\s+/g, ' ').trim();
    return t.length > max ? t.slice(0, max - 1) + '…' : t;
  };
  function role(el) {
    const explicit = el.getAttribute('role');
    if (explicit && explicit.trim()) return explicit.trim().split(/\s+/)[0];
    const tag = el.tagName;
    if (tag === 'A' || tag === 'AREA') return el.hasAttribute('href') ? 'link' : '';
    if (tag === 'BUTTON' || tag === 'SUMMARY') return 'button';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'SELECT') return 'combobox';
    if (tag === 'INPUT') {
      const type = (el.type || 'text').toLowerCase();
      if (['submit', 'button', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox' || type === 'radio') return type;
      if (type === 'password') return 'password';
      if (type === 'hidden') return '';
      return 'textbox';
    }
    if (el.isContentEditable) return 'textbox';
    return tag.toLowerCase();
  }
  function name(el) {
    const label = el.getAttribute('aria-label');
    if (label && label.trim()) return clip(label, NAME_MAX);
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const text = by.split(/\s+/).map(id => document.getElementById(id))
        .filter(Boolean).map(n => n.textContent).join(' ');
      if (text.trim()) return clip(text, NAME_MAX);
    }
    if (el.labels && el.labels.length) {
      const text = Array.from(el.labels).map(n => n.textContent).join(' ');
      if (text.trim()) return clip(text, NAME_MAX);
    }
    if (el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes(el.type) && el.value)
      return clip(el.value, NAME_MAX);
    const text = el.innerText || el.textContent || '';
    if (text.trim() && !['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))
      return clip(text, NAME_MAX);
    const img = el.querySelector && el.querySelector('img[alt]');
    if (img && img.alt.trim()) return clip(img.alt, NAME_MAX);
    return clip(el.getAttribute('placeholder') || el.getAttribute('title') || '', NAME_MAX);
  }
  const SECRET_AUTOCOMPLETE = /(^|\s)(one-time-code|current-password|new-password|cc-[a-z-]+)(\s|$)/i;
  function value(el, kind) {
    // A secret never leaves the page: a password field, whatever its role says, and a field
    // whose autocomplete names a one-time code, a password or a card.
    if ((el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'password') ||
        SECRET_AUTOCOMPLETE.test(el.getAttribute('autocomplete') || '')) return null;
    if (kind === 'password') return null;
    if (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && kind === 'textbox'))
      return clip(el.value, VALUE_MAX);
    if (el.tagName === 'SELECT') {
      const option = el.selectedOptions && el.selectedOptions[0];
      return option ? clip(option.textContent, VALUE_MAX) : '';
    }
    if (el.isContentEditable) return clip(el.innerText, VALUE_MAX);
    if (kind === 'checkbox' || kind === 'radio') return el.checked ? 'checked' : 'unchecked';
    return null;
  }
  function describe(el) {
    const kind = role(el);
    const out = {role: kind, name: name(el), value: value(el, kind), href: null, submits: null,
                 tab: location.href};
    const link = el.closest ? el.closest('a[href], area[href]') : null;
    if (link) out.href = link.href;
    const type = el.tagName === 'BUTTON' ? (el.getAttribute('type') || 'submit').toLowerCase()
               : el.tagName === 'INPUT' ? (el.type || '').toLowerCase() : '';
    const form = el.form || (el.closest ? el.closest('form') : null);
    if (form && (['submit', 'image'].includes(type) || ['TEXTAREA', 'INPUT', 'SELECT']
        .includes(el.tagName) && !['submit', 'image', 'button', 'reset'].includes(type))) {
      const submitter = ['submit', 'image'].includes(type);
      const method = (submitter && el.getAttribute('formmethod')) || form.getAttribute('method')
        || 'get';
      const action = submitter && el.getAttribute('formaction') ? el.formAction : form.action;
      out.submits = {method: method.toUpperCase(), action: action, direct: submitter};
    }
    return out;
  }
  function selector(el) {
    const esc = (s) => CSS.escape(s);
    if (el.id && document.querySelectorAll('#' + esc(el.id)).length === 1)
      return '#' + esc(el.id);
    const steps = [];
    for (let node = el; node && node.nodeType === 1 && node !== document.documentElement;
         node = node.parentElement) {
      if (node !== el && node.id && document.querySelectorAll('#' + esc(node.id)).length === 1) {
        steps.unshift('#' + esc(node.id));
        return steps.join(' > ');
      }
      const tag = node.tagName.toLowerCase();
      let index = 1;
      for (let sib = node.previousElementSibling; sib; sib = sib.previousElementSibling)
        if (sib.tagName === node.tagName) index += 1;
      steps.unshift(`${tag}:nth-of-type(${index})`);
    }
    return 'html > ' + steps.join(' > ');
  }
"""

SNAPSHOT_JS = "(args) => {" + _HELPERS + r"""
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'IFRAME', 'OBJECT',
                        'CANVAS', 'INPUT', 'TEXTAREA', 'SELECT', 'OPTION']);
  // What the default region leaves out: navigation, side bars, search boxes and menus.
  const AROUND = 'nav, aside, search, [role="navigation"], [role="banner"], ' +
    '[role="contentinfo"], [role="complementary"], [role="search"], [role="menu"], ' +
    '[role="menubar"]';
  const PARAGRAPH = new Set(['P', 'BLOCKQUOTE', 'PRE', 'TABLE', 'UL', 'OL', 'DL', 'FIGURE',
                             'SECTION', 'ARTICLE', 'HR']);
  let root;
  let scope;
  if (args.selector) {
    try { root = document.querySelector(args.selector); }
    catch (e) { return {error: 'bad_selector'}; }
    if (!root) return {error: 'no_match'};
    scope = 'selector';
  } else {
    const first = (css) => Array.from(document.querySelectorAll(css)).find(visible);
    root = first('main, [role="main"]');
    scope = 'main';
    if (!root) { root = first('article'); scope = 'article'; }
    if (!root) { root = document.body; scope = 'page'; }
  }
  // The text as lines: a block starts a line, a paragraph, a heading or a table leaves a
  // blank line, inline text joins; headings `## `, list items `- `, cells ` | `.
  function walker(skipAround, page) {
    const parts = [];
    let pending = 0;
    const brk = (level) => { if (parts.length) pending = Math.max(pending, level); };
    const emit = (text) => {
      if (pending) { parts.push(pending === 2 ? '\n\n' : '\n'); pending = 0; }
      parts.push(text);
    };
    function walk(node, pre) {
      if (node.nodeType === 3) {
        const text = pre ? node.nodeValue : node.nodeValue.replace(/\s+/g, ' ');
        if (!text) return;
        if (!pre && text === ' ' && (pending || !parts.length)) return;
        emit(text);
        return;
      }
      if (node.nodeType !== 1) return;
      const el = node;
      const tag = el.tagName.toUpperCase();
      if (SKIP.has(tag) || hidden(el)) return;
      if (skipAround && el !== root && el.matches(AROUND)) return;
      // A page's own header and footer (not those of an article or a section in it).
      if (skipAround && page && (tag === 'HEADER' || tag === 'FOOTER') &&
          !el.parentElement.closest('article, section, main, [role="main"]')) return;
      if (tag === 'BR') { emit('\n'); return; }
      const style = getComputedStyle(el);
      const inPre = pre || style.whiteSpace.startsWith('pre');
      const heading = /^H[1-6]$/.test(tag) || el.getAttribute('role') === 'heading';
      if (heading) { brk(2); emit('## '); }
      else if (tag === 'LI') { brk(1); emit('- '); }
      else if (tag === 'TR') brk(1);
      else if (tag === 'TD' || tag === 'TH') { if (el.cellIndex > 0) emit(' | '); }
      else if (PARAGRAPH.has(tag)) brk(2);
      else if (!style.display.startsWith('inline') && style.display !== 'contents') brk(1);
      for (const child of el.childNodes) walk(child, inPre);
      if (tag === 'TD' || tag === 'TH') return;
      if (heading || PARAGRAPH.has(tag)) brk(2);
      else if (!style.display.startsWith('inline') && style.display !== 'contents') brk(1);
    }
    return {walk, parts};
  }
  let text = '';
  if (root && visible(root)) {
    const reading = walker(scope !== 'selector', scope === 'page');
    reading.walk(root, false);
    text = reading.parts.join('');
  }
  // How much more the whole page says than the main region (its count only).
  let pageChars = null;
  if (scope === 'main' || scope === 'article') {
    const whole = walker(false, false);
    whole.walk(document.body, false);
    pageChars = whole.parts.join('').replace(/\s+/g, ' ').length;
  }
  const INTERACTIVE = 'a[href], button, input:not([type="hidden"]), textarea, select, summary, ' +
    '[role="button"], [role="link"], [role="textbox"], [role="checkbox"], [role="radio"], ' +
    '[role="tab"], [role="menuitem"], [role="option"], [role="switch"], [role="combobox"], ' +
    '[contenteditable=""], [contenteditable="true"]';
  const pool = args.selector ? root : document;
  const found = [];
  const candidates = Array.from(pool.querySelectorAll(INTERACTIVE));
  if (args.selector && root.matches && root.matches(INTERACTIVE)) candidates.unshift(root);
  for (const el of candidates) {
    if (!visible(el)) continue;
    const kind = role(el);
    found.push({role: kind, name: name(el), value: value(el, kind), selector: selector(el),
                disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true'});
  }
  return {title: document.title, url: location.href, scope, text, pageChars,
          elements: found};
}
"""

# One element as the boxes show it (`locator.evaluate`, on the very locator that acts).
ELEMENT_JS = "(el, args) => {" + _HELPERS + "  return describe(el);\n}"
# The element that has the focus now, None when it is the page itself.
FOCUS_JS = "(args) => {" + _HELPERS + r"""
  const el = document.activeElement;
  if (!el || el === document.body || el === document.documentElement) return null;
  return describe(el);
}"""


def snapshot_args(selector: str | None = None) -> dict:
    return {"selector": selector, "nameMax": NAME_MAX_CHARS, "valueMax": VALUE_MAX_CHARS}


def shown_url(url: str) -> str:
    """Origin and path only: a query or a fragment can carry a token or a message id."""
    parts = urlsplit(url)
    if parts.scheme in ("http", "https"):
        return f"{parts.scheme}://{parts.netloc}{parts.path or '/'}"
    return parts.scheme + ":" if parts.scheme else "-"


def collapse(text: str) -> str:
    """Each line's blanks collapsed and trimmed; runs of empty lines kept as one."""
    lines: list[str] = []
    for raw in text.replace("\r", "\n").split("\n"):
        line = re.sub(r"[ \t\f\v ]+", " ", raw).strip()
        if line in ("##", "-", "|"):  # a heading, an item or a cell with nothing visible
            line = ""
        if line or (lines and lines[-1]):
            lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


@dataclass
class Handles:
    """The handles of one page: the same selector keeps its handle between reads, until the
    page navigates (`reset`)."""

    by_selector: dict[str, str] = field(default_factory=dict)
    targets: dict[str, dict] = field(default_factory=dict)
    counter: int = 0
    text: str | None = None  # the whole text of the last read of this page (`find`)

    def reset(self) -> None:
        self.by_selector.clear()
        self.targets.clear()
        self.text = None

    def assign(self, element: dict) -> str:
        selector = element["selector"]
        handle = self.by_selector.get(selector)
        if handle is None:
            self.counter += 1
            handle = f"e{self.counter}"
            self.by_selector[selector] = handle
        self.targets[handle] = {"selector": selector, "role": element.get("role") or "",
                                "name": element.get("name") or ""}
        return handle


def element_line(handle: str, element: dict) -> str:
    line = f"{handle} {element.get('role') or '?'} \"{element.get('name') or ''}\""
    value = element.get("value")
    if value is not None:
        line += f" value=\"{value}\""
    if element.get("disabled"):
        line += " (disabled)"
    return line


def _element_lines(elements: list[dict], handles: Handles, room: int,
                   max_elements: int) -> list[str]:
    """The numbered elements within `room` characters and `max_elements` lines, then a count
    of the rest with the way to see them."""
    listed: list[str] = []
    used = 0
    for item in elements[:max_elements]:
        line = element_line(handles.assign(item), item)
        if listed and used + len(line) + 1 > room:
            break
        listed.append(line)
        used += len(line) + 1
    rest = len(elements) - len(listed)
    if rest:
        listed.append(f"[{rest} more interactive elements not listed; read a smaller part of "
                      "the page with a selector]")
    return listed


def _page_line(snapshot: dict) -> str:
    title = " ".join((snapshot.get("title") or "").split())[:200] or "(no title)"
    return f"page: {title} — {shown_url(snapshot.get('url') or '')}"


def _cut_end(text: str, start: int, end: int) -> int:
    """Where a part of the text that must end by `end` ends best: after the last line break
    (or else blank) of its last fifth; `end` itself when there is none."""
    if end >= len(text):
        return len(text)
    floor = start + (end - start) * 4 // 5
    for mark in ("\n", " "):
        found = text.rfind(mark, floor, end)
        if found > start:
            return found + 1
    return end


def compose(snapshot: dict, handles: Handles, *, limit: int = READ_PAGE_CHARS,
            offset: int = 0, mode: str = "text", max_elements: int = MAX_ELEMENTS) -> str:
    """The tool's text from a snapshot (see the module docstring); at most `limit` characters.

    `mode` `text`: the region's text from `offset`, then (first part only) the elements; a
    text longer than its room is cut at a line's end and says where the next part starts.
    `mode` `controls`: the elements only. The whole collapsed text is kept in `handles`
    (`browser.find` searches it) until the page navigates."""
    elements = snapshot.get("elements") or []
    if mode == "controls":
        head = [_page_line(snapshot),
                f"interactive elements visible ({len(elements)}); pass the handle (e12) to "
                "browser.click or browser.type:"]
        room = limit - len("\n".join(head)) - 120
        return "\n".join([*head, *_element_lines(elements, handles, room, MAX_CONTROLS)])
    text = collapse(snapshot.get("text") or "")
    handles.text = text
    scope = snapshot.get("scope", "")
    if scope in ("main", "article"):
        more = max(0, (snapshot.get("pageChars") or 0) - len(" ".join(text.split())))
        where = "text of the main region" if scope == "main" else "text of the article"
        if more:
            where += (f"; the whole page has {more} more characters: use selector \"body\" "
                      "for everything")
    else:
        where = {"selector": "text of the element the selector names",
                 "page": "text of the page"}.get(scope, "text of the page")
    if offset:
        where += f"; from character {offset}"
    head = [_page_line(snapshot), where + ":"]
    tail: list[str] = []
    if offset == 0 and elements:
        tail = [f"interactive elements visible ({len(elements)}); pass the handle (e12) to "
                "browser.click or browser.type:",
                *_element_lines(elements, handles, limit // 3, max_elements)]
    if not text:
        return "\n".join([*head, "(no visible text)", *tail])
    if offset >= len(text):
        return "\n".join([*head, f"(nothing from offset {offset}: the text has {len(text)} "
                                 "characters)"])
    marker_room = 160
    room = max(200, limit - len("\n".join(head)) - len("\n".join(tail)) - marker_room)
    end = _cut_end(text, offset, offset + room)
    body = [*head, text[offset:end].rstrip("\n")]
    if end < len(text):
        body.append(f"[cut: showing characters {offset}-{end} of {len(text)}; call "
                    f"browser.read with offset {end} for the next part, or browser.find to "
                    "jump to a word]")
    whole = "\n".join([*body, *tail])
    if len(whole) > limit:  # only with a tiny limit
        whole = whole[:max(0, limit - 40)] + "\n[cut by the harness at the read's limit]"
    return whole


def find(handles: Handles, needle: str, *, limit: int = READ_PAGE_CHARS,
         context: int = FIND_CONTEXT_LINES, max_hits: int = FIND_MAX_HITS) -> str:
    """`browser.find`: the lines of the last read's whole text (this page) that hold `needle`,
    case-insensitive and literal, each with `context` lines around it and the character
    offset of its line (for `browser.read` with offset); at most `limit` characters."""
    text = handles.text
    if text is None:
        return "no text is kept for this page: call browser.read first"
    lines = text.split("\n")
    starts, at = [], 0
    for line in lines:
        starts.append(at)
        at += len(line) + 1
    folded = needle.casefold()
    hits = [n for n, line in enumerate(lines) if folded in line.casefold()]
    out = [f"\"{needle}\" in the text of the last read of this page ({len(text)} characters): "
           f"{len(hits)} line(s)"]
    used = len(out[0])
    shown_to = -1
    listed = 0
    for n in hits[:max_hits]:
        first, last = max(0, n - context, shown_to + 1), min(len(lines) - 1, n + context)
        piece = [f"-- line {n + 1}, at character {starts[n]}:"]
        piece += [lines[k] for k in range(first, last + 1)]
        size = len("\n".join(piece)) + 1
        if used + size > limit - 120:
            break
        out += piece
        used += size
        listed += 1
        shown_to = last
    if listed < len(hits):
        out.append(f"[{len(hits) - listed} more matching line(s) not shown; search a longer "
                   "text or read from an offset]")
    return "\n".join(out)
