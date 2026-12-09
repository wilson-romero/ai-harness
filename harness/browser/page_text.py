"""What `browser.read` returns of a page: compact visible text and the interactive elements.

Two halves. `SNAPSHOT_JS` runs in the page and returns plain data: the visible text of one
region (the element a selector names, else the page's main region, else its body) with its
line breaks, and the interactive elements that are visible, each with its role, its
accessible name, a short value for a text field (never for a password) and a CSS selector
that finds it again. Hidden nodes (`display: none`, `visibility: hidden`, `aria-hidden`,
`hidden`, zero size, or placed off the page at negative coordinates) are skipped.

`compose` (pure Python, unit-tested on plain data) turns that into the tool's text:
whitespace collapsed, the element list numbered with stable handles (`e12`) and cut with a
count, and the whole held under `READ_MAX_CHARS` by keeping the head and the tail of the page
text with a line that says how much of the middle was cut. Everything here is foreign text:
the caller marks it so.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

READ_MAX_CHARS = 12_000
MAX_ELEMENTS = 80  # listed per read; the rest are counted
NAME_MAX_CHARS = 80
VALUE_MAX_CHARS = 60
HEAD_SHARE = 2 / 3

SNAPSHOT_JS = r"""
(args) => {
  const NAME_MAX = args.nameMax, VALUE_MAX = args.valueMax;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'IFRAME', 'OBJECT',
                        'CANVAS', 'INPUT', 'TEXTAREA', 'SELECT', 'OPTION']);
  const seen = new Map();
  function hidden(el) {
    if (seen.has(el)) return seen.get(el);
    let result = false;
    if (el.hidden || el.getAttribute('aria-hidden') === 'true') result = true;
    else {
      const style = getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' ||
          style.visibility === 'collapse') result = true;
      else if (style.display !== 'contents') {
        const r = el.getBoundingClientRect();
        if ((r.width === 0 && r.height === 0 && style.overflow !== 'visible') ||
            r.right + window.scrollX < 0 || r.bottom + window.scrollY < 0) result = true;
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
  let root;
  let scope;
  if (args.selector) {
    try { root = document.querySelector(args.selector); }
    catch (e) { return {error: 'bad_selector'}; }
    if (!root) return {error: 'no_match'};
    scope = 'selector';
  } else {
    root = document.querySelector('main, [role="main"]');
    scope = 'main';
    if (!root || !visible(root)) { root = document.body; scope = 'page'; }
  }
  const parts = [];
  function walk(node, pre) {
    if (node.nodeType === 3) {
      parts.push(pre ? node.nodeValue : node.nodeValue.replace(/\s+/g, ' '));
      return;
    }
    if (node.nodeType !== 1) return;
    const el = node;
    if (SKIP.has(el.tagName.toUpperCase()) || hidden(el)) return;
    if (el.tagName === 'BR') { parts.push('\n'); return; }
    const style = getComputedStyle(el);
    const block = !style.display.startsWith('inline') && style.display !== 'contents';
    const inPre = pre || style.whiteSpace.startsWith('pre');
    if (block) parts.push('\n');
    for (const child of el.childNodes) walk(child, inPre);
    if (block) parts.push('\n');
  }
  if (root && visible(root)) walk(root, false);
  const INTERACTIVE = 'a[href], button, input:not([type="hidden"]), textarea, select, summary, ' +
    '[role="button"], [role="link"], [role="textbox"], [role="checkbox"], [role="radio"], ' +
    '[role="tab"], [role="menuitem"], [role="option"], [role="switch"], [role="combobox"], ' +
    '[contenteditable=""], [contenteditable="true"]';
  function role(el) {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit.split(' ')[0];
    const tag = el.tagName;
    if (tag === 'A') return 'link';
    if (tag === 'BUTTON' || tag === 'SUMMARY') return 'button';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'SELECT') return 'combobox';
    if (tag === 'INPUT') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['submit', 'button', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox' || type === 'radio') return type;
      if (type === 'password') return 'password';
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
  function value(el, kind) {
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
  return {title: document.title, url: location.href, scope, text: parts.join(''),
          elements: found};
}
"""

# The same description of one element, for checking that a handle still names what the
# box showed: (role, name) of the element the selector finds now.
DESCRIBE_JS = SNAPSHOT_JS.replace(
    "  const pool = args.selector ? root : document;",
    "  if (args.describe) { const el = root; const kind = role(el);\n"
    "    return {role: kind, name: name(el), value: value(el, kind)}; }\n"
    "  const pool = args.selector ? root : document;", 1)


def snapshot_args(selector: str | None = None, *, describe: bool = False) -> dict:
    return {"selector": selector, "nameMax": NAME_MAX_CHARS, "valueMax": VALUE_MAX_CHARS,
            "describe": describe}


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

    def reset(self) -> None:
        self.by_selector.clear()
        self.targets.clear()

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


def compose(snapshot: dict, handles: Handles, *, limit: int = READ_MAX_CHARS,
            max_elements: int = MAX_ELEMENTS) -> str:
    """The tool's text from a snapshot (see the module docstring); at most `limit` characters."""
    scope = {"selector": "the element the selector names", "main": "the page's main region",
             "page": "the whole page"}.get(snapshot.get("scope", ""), "the page")
    head = [f"page: {' '.join((snapshot.get('title') or '').split())[:200] or '(no title)'} — "
            f"{shown_url(snapshot.get('url') or '')}",
            f"text of {scope}:"]
    elements = snapshot.get("elements") or []
    listed = [element_line(handles.assign(item), item) for item in elements[:max_elements]]
    tail = [f"interactive elements visible ({len(elements)}); pass the handle (e12) to "
            "browser.click or browser.type:", *listed]
    if len(elements) > max_elements:
        tail.append(f"[{len(elements) - max_elements} more interactive elements not listed; "
                    "read a smaller part of the page with a selector]")
    text = collapse(snapshot.get("text") or "") or "(no visible text)"
    fixed = len("\n".join(head)) + len("\n".join(tail)) + 2
    room = max(200, limit - fixed - 80)
    if len(text) > room:
        head_chars = int(room * HEAD_SHARE)
        tail_chars = room - head_chars
        cut = len(text) - head_chars - tail_chars
        text = (text[:head_chars] + f"\n[cut by the harness: {cut} characters of the middle of "
                "the page text]\n" + text[len(text) - tail_chars:])
    whole = "\n".join([*head, text, *tail])
    if len(whole) > limit:  # only with a very long element list and a tiny limit
        whole = whole[:limit - 40] + "\n[cut by the harness at the read's limit]"
    return whole
