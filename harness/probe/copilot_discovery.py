"""Find the Copilot controls by behaviour, for the probe (`copilot_probe.py discover`).

Nothing here is written for one page. The probe types a fixed synthetic prompt, sends it, and
then looks for what changed: the element that shows the prompt back (user turn), the element
that holds the reply's marker (assistant turn), controls that appear while the reply streams
and go away at its end (stop), controls that appear only at the end (done), `aria-busy` that
flips, and a "new conversation" control that empties the thread and changes the URL.

Locators are derived from stable attributes of those elements and their ancestors (`data-*`,
`role`, `id`, `type`, class tokens, tag), never from text content. An attribute value is used
only when it is a plain word (letters, `-`, `_`, no digit), and never when the same word also
appears in the page's text or human-readable attributes: an id built from a name, a title or a
tenant cannot become a locator. The JavaScript returns element serials, numbers, booleans and
such selectors; it never returns page text.

What discovery cannot find it names, and the probe asks for that single item.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from harness.browser.page_state import SIGNED_OUT_HINTS_JS
from harness.browser.structure import structure_dump

ECHO_TIMEOUT_S = 15.0
RETRY_AFTER_S = 4.0
NEW_CHAT_TIMEOUT_S = 6.0
WATCH_INTERVAL_MS = 100

INSTALL_JS = r"""
() => {
  if (window.__aiHarnessProbe && window.__aiHarnessProbe.version === 3) return;
  const P = window.__aiHarnessProbe = {
    version: 3, elements: new Map(), serialOf: new WeakMap(), next: 1, watch: null,
  };
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"]);
  const EDITABLE = 'textarea, input[type="text"], input:not([type]), [contenteditable="true"], ' +
    '[contenteditable=""], [contenteditable="plaintext-only"], [role="textbox"]';
  const CONTROL = 'button, [role="button"], a[role], [aria-busy]';
  const reg = (el) => {
    let s = P.serialOf.get(el);
    if (!s) { s = P.next++; P.serialOf.set(el, s); P.elements.set(s, el); }
    return s;
  };
  const get = (s) => P.elements.get(s);
  const parentOf = (el) => el.parentElement ||
    (el.getRootNode() instanceof ShadowRoot ? el.getRootNode().host : null);
  const visible = (el) => {
    if (!el || !el.isConnected) return false;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none";
  };
  const enabled = (el) => !(el.disabled || el.getAttribute("aria-disabled") === "true");
  const norm = (t) => t.replace(/\s+/g, " ").trim().toLowerCase();

  // -- words a locator must never be built from: the page's text and human attributes --
  const haystack = () => {
    const parts = [document.title];
    const walk = (root) => {
      const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
      for (let n = w.currentNode; n; n = w.nextNode()) {
        if (n.nodeType === 3) {
          if (!(n.parentElement && SKIP.has(n.parentElement.tagName))) parts.push(n.nodeValue);
          continue;
        }
        if (n.nodeType !== 1) continue;  // a shadow root itself: its children are walked
        for (const a of ["aria-label", "title", "alt", "placeholder", "value"]) {
          const v = n.getAttribute(a); if (v) parts.push(v);
        }
        if (n.shadowRoot) walk(n.shadowRoot);
      }
    };
    walk(document.documentElement);
    return parts.join("\n").toLowerCase();
  };
  const SAFE = /^[A-Za-z][A-Za-z_-]{1,40}$/;
  const PLAIN_PATH = /^\/[a-z][a-z-]{1,30}$/;
  const appRoot = () => "/" + (location.pathname.split("/").filter(Boolean)[0] || "");
  const STATE_NAME = /state|status|busy|load|active|select|expand|open|visib|hidden|disabl|focus|hover|index|idx|key|time|count|track|bi-|telemetry|clarity|^data-m$|^data-id$|-id$/i;
  const STATE_CLASS = /active|select|disabl|hover|focus|open|close|hidden|visible|load|busy|anim|appear|enter|exit|motion|transition|show|fade|ripple/i;
  const PREF_DATA = new Set(["data-testid", "data-test-id", "data-automation-id", "data-tid", "data-qa"]);

  const ownParts = (el, hay) => {
    const tag = el.tagName.toLowerCase();
    const parts = [];
    const ok = (v) => SAFE.test(v) && !hay.includes(v.toLowerCase());
    for (const a of el.attributes) {
      const name = a.name.toLowerCase();
      let pref = null;
      if (PREF_DATA.has(name)) pref = 0;
      else if (name.startsWith("data-") && !STATE_NAME.test(name)) pref = 1;
      else if (name === "role") pref = 2;
      else if (name === "aria-live" || name === "aria-multiline") pref = 3;
      else if (name === "id") pref = 4;
      else if (name === "type" || name === "contenteditable") pref = 5;
      else if (name === "href" && PLAIN_PATH.test(a.value) && a.value === appRoot()) {
        // a link to the app's own first path segment (`/chat` of /chat/conversation/<id>):
        // it comes from the configured address, not from the page's text
        parts.push({ sel: `[href="${a.value}"]`, pref: 5 });
        continue;
      }
      if (pref === null) continue;
      if (name === "contenteditable") { parts.push({ sel: `[contenteditable="${a.value}"]`, pref }); continue; }
      if (!ok(a.value)) continue;
      parts.push({ sel: `[${name}="${a.value}"]`, pref });
    }
    for (const c of el.classList) {
      if (ok(c) && !STATE_CLASS.test(c)) parts.push({ sel: "." + c, pref: 6 });
    }
    return { tag, parts };
  };
  const candidates = (el, hay) => {
    const { tag, parts } = ownParts(el, hay);
    const out = [];
    for (const p of parts) {
      out.push({ sel: p.sel, score: p.pref * 2 + 1 });
      out.push({ sel: tag + p.sel, score: p.pref * 2 + 2 });
    }
    for (let i = 0; i < parts.length; i++) for (let j = i + 1; j < parts.length; j++) {
      out.push({ sel: tag + parts[i].sel + parts[j].sel, score: (parts[i].pref + parts[j].pref) * 2 + 4 });
    }
    out.push({ sel: tag, score: 30 });
    return out.sort((a, b) => a.score - b.score);
  };
  // Every match under `root`, open shadow roots included (Playwright's css locators pierce
  // them; a closed shadow root is invisible to both).
  const deepAll = (root, sel) => {
    const out = [...root.querySelectorAll(sel)];
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) out.push(...deepAll(el.shadowRoot, sel));
    return out;
  };
  const matches = (sel, root) => { try { return deepAll(root, sel); } catch { return null; } };
  const kids = (el) => el.shadowRoot ? [...el.shadowRoot.children, ...el.children] : [...el.children];
  // An element's text with its open shadow roots' text (a shadow host's textContent has none).
  const deepText = (el) => {
    if (!el.shadowRoot) {
      if (!el.querySelector("*")) return el.textContent || "";
      let any = false;
      for (const x of el.querySelectorAll("*")) if (x.shadowRoot) { any = true; break; }
      if (!any) return el.textContent || "";
    }
    let out = "";
    const walk = (n) => {
      if (n.nodeType === 3) { out += n.nodeValue; return; }
      if (n.nodeType !== 1 && n.nodeType !== 11) return;
      if (n.nodeType === 1 && SKIP.has(n.tagName)) return;
      if (n.shadowRoot) walk(n.shadowRoot);
      for (const c of n.childNodes) walk(c);
    };
    walk(el);
    return out;
  };

  // Selectors for `s` that match exactly `expect` elements in `scope` (or the document),
  // `s` among them. Own attributes first, then "ancestor descendant" pairs.
  P.selectors = (s, expect, scopeSerial) => {
    const el = get(s);
    if (!el) return [];
    const root = scopeSerial ? get(scopeSerial) : document;
    if (!root) return [];
    const hay = haystack();
    const found = [];
    const test = (sel, score) => {
      const m = matches(sel, root);
      if (m && m.length === expect && m.includes(el) && !found.some((f) => f.sel === sel)) {
        found.push({ sel, score });
      }
    };
    const own = candidates(el, hay);
    for (const c of own) test(c.sel, c.score);
    if (found.length < 3) {
      let anc = parentOf(el);
      for (let level = 1; anc && level <= 5 && anc !== root; level++, anc = parentOf(anc)) {
        if (anc === document.body || anc === document.documentElement) break;
        const ancParts = candidates(anc, hay).filter((c) => c.score < 30).slice(0, 4);
        for (const a of ancParts) for (const c of own.slice(0, 6)) {
          test(`${a.sel} ${c.sel}`, a.score + c.score + 10 + level);
        }
      }
    }
    return found.sort((a, b) => a.score - b.score).slice(0, 4).map((f) => f.sel);
  };
  P.count = (sel, scopeSerial) => {
    const root = scopeSerial ? get(scopeSerial) : document;
    const m = root && matches(sel, root);
    return m ? m.length : -1;
  };
  P.lastContains = (sel, s) => {
    const m = matches(sel, document);
    const el = get(s);
    return !!(m && m.length && el && (m[m.length - 1] === el || m[m.length - 1].contains(el)));
  };

  // -- the editor --
  const editableTarget = (el) => {
    if (el.isContentEditable || el.tagName === "TEXTAREA" || el.tagName === "INPUT") return el;
    return el.querySelector('[contenteditable="true"], [contenteditable=""], textarea, input') || el;
  };
  // Never a message box: a read-only or hidden box, or one inside a question, a reply or a
  // code block (a code viewer in a reply has a read-only textbox and a 1-pixel textarea).
  const NOT_COMPOSER = '[data-testid="markdown-reply"], [data-testid="chatOutput"], ' +
    '[data-testid="lastChatMessage"], [role="article"], pre, code, [aria-hidden="true"]';
  const notComposer = (el) => el.readOnly || el.getAttribute("aria-readonly") === "true" ||
    !!el.closest(NOT_COMPOSER);
  P.editors = () => {
    const seen = new Set();
    const out = [];
    for (const raw of deepAll(document, EDITABLE)) {
      if (!visible(raw) || !enabled(raw) || notComposer(raw)) continue;
      const el = editableTarget(raw);
      const outer = el.parentElement && el.parentElement.closest('[contenteditable="true"], [contenteditable=""]');
      const target = outer || el;
      if (!visible(target) || notComposer(target)) continue;
      if (seen.has(target)) continue;
      seen.add(target);
      const r = target.getBoundingClientRect();
      out.push({
        serial: reg(target), area: Math.round(r.width * r.height), bottom: Math.round(r.bottom),
        kind: target.tagName === "TEXTAREA" ? "textarea" : target.isContentEditable
          ? "contenteditable" : target.tagName === "INPUT" ? "input" : "textbox",
        paragraph: !!target.querySelector("p"),
      });
    }
    return out;
  };
  P.editorLength = (s) => {
    const el = get(s);
    if (!el) return -1;
    const text = "value" in el && el.tagName !== "DIV" ? el.value : el.textContent;
    return text.replace(/[​-‍⁠﻿]/g, "").length;  // cursor anchors do not count
  };

  // -- buttons near the editor and their state, to see which one a typed prompt enables --
  P.buttonsNear = (s) => {
    const ed = get(s);
    const out = [];
    const seen = new Set();
    let anc = ed && parentOf(ed);
    for (let level = 1; anc && level <= 6; level++, anc = parentOf(anc)) {
      for (const b of anc.querySelectorAll('button, [role="button"]')) {
        if (seen.has(b) || ed.contains(b)) continue;
        seen.add(b);
        out.push({ serial: reg(b), level, visible: visible(b), enabled: enabled(b) });
      }
    }
    return out;
  };

  // -- where a fixed string shows up: deepest visible elements, outside editors and `exclude` --
  P.findText = (needle, exclude, without) => {
    const n = norm(needle);
    const w = without ? norm(without) : null;
    const excluded = (exclude || []).map(get).filter(Boolean);
    const hits = [];
    const descend = (el) => {
      let found = false;
      const kids = el.shadowRoot ? [...el.shadowRoot.children, ...el.children] : [...el.children];
      for (const child of kids) {
        if (SKIP.has(child.tagName)) continue;
        if (norm(child.textContent).includes(n)) { found = true; descend(child); }
      }
      if (!found && el !== document.body) hits.push(el);
    };
    if (norm(document.body.textContent).includes(n)) descend(document.body);
    const readable = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
    return hits  // a 1-pixel screen-reader copy is not the turn
      .filter((el) => visible(el) && readable(el) && !el.closest(EDITABLE) &&
                      !excluded.some((x) => x.contains(el)) &&
                      !(w && norm(el.textContent).includes(w)))  // the prompt itself is no reply
      .map(reg);
  };
  // A cheap signature of an element's text: its length and a hash. Never the text.
  P.textSig = (s, marker) => {
    const el = get(s);
    if (!el || !el.isConnected) return null;
    let t = el.textContent;
    if (marker) { const i = t.lastIndexOf(marker); if (i >= 0) t = t.slice(0, i + marker.length); }
    let h = 0;
    for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) | 0;
    return `${t.length}:${h}`;
  };

  // -- ancestry --
  P.chain = (s) => {
    const out = [];
    for (let el = get(s); el && el !== document.body && el !== document.documentElement; el = parentOf(el)) {
      out.push(reg(el));
    }
    return out;
  };
  P.contains = (a, b) => { const A = get(a), B = get(b); return !!(A && B && A.contains(B)); };
  P.alive = (s) => { const el = get(s); return !!(el && el.isConnected); };
  P.serial = (el) => (el ? reg(el) : null);

  // -- what appears, disappears and flips while a reply streams --
  P.watchStart = () => {
    if (P.watch) clearInterval(P.watch.timer);
    const W = P.watch = { t0: performance.now(), items: new Map(), timer: null, ticks: 0,
                          path0: location.pathname, pathChanged: null };
    const tick = () => {
      const now = Math.round(performance.now() - W.t0);
      const first = W.ticks === 0;
      // when the address changes (the platform assigns the conversation id): a time only
      if (W.pathChanged === null && location.pathname !== W.path0) W.pathChanged = now;
      W.ticks += 1;
      const present = new Set();
      for (const el of document.querySelectorAll(CONTROL)) {
        const s = reg(el);
        present.add(s);
        const vis = visible(el);
        const busy = el.getAttribute("aria-busy");
        let it = W.items.get(s);
        if (!it) {
          it = { serial: s, existing: first && vis, appeared: null, disappeared: null,
                 visibleNow: false, busyTrue: null, busyEnd: null, selectors: null,
                 button: el.matches('button, [role="button"], a[role]') };
          W.items.set(s, it);
        }
        if (vis && !it.existing && it.appeared === null) {
          it.appeared = now;
          if (it.button) it.selectors = P.selectors(s, 1, null);
        }
        if (!vis && it.visibleNow && it.disappeared === null) it.disappeared = now;
        if (vis && it.disappeared !== null && it.appeared !== null && now > it.disappeared) {
          it.disappeared = null;  // it came back: only the last disappearance counts
        }
        it.visibleNow = vis;
        if (busy === "true" && it.busyTrue === null) {
          it.busyTrue = now;
          it.selectors = P.selectors(s, 1, null);
        }
        if (busy !== "true" && it.busyTrue !== null && it.busyEnd === null) it.busyEnd = now;
        if (busy === "true") it.busyEnd = null;
      }
      for (const it of W.items.values()) {
        if (!present.has(it.serial) && it.visibleNow) {
          it.visibleNow = false;
          if (it.disappeared === null) it.disappeared = now;
        }
        if (!present.has(it.serial) && it.busyTrue !== null && it.busyEnd === null) it.busyEnd = now;
      }
    };
    tick();
    W.timer = setInterval(tick, %INTERVAL%);
    return true;
  };
  P.watchNow = () => (P.watch ? Math.round(performance.now() - P.watch.t0) : null);
  P.watchPathChanged = () => (P.watch ? P.watch.pathChanged : null);
  P.watchStop = () => {
    const W = P.watch;
    if (!W) return [];
    clearInterval(W.timer);
    P.watch = null;
    return [...W.items.values()].filter((it) => !it.existing || it.busyTrue !== null);
  };

  // -- "new conversation": by accessible name in common UI languages, or by attributes --
  P.newChatCandidates = () => {
    const NAME = /^\s*(new chat|new conversation|nuevo|nueva|start (a )?new (chat|conversation)|nuevo chat|nueva conversaci[oó]n|chat nuevo|iniciar (un )?(nuevo chat|nueva conversaci[oó]n)|neuer chat|neue unterhaltung|nouvelle conversation|nouveau chat|nova conversa|novo chat|nuova chat|nuova conversazione)\b/i;
    const ATTR = /new[-_]?(chat|conversation)|newchat|newconversation/i;
    const out = [];
    for (const el of document.querySelectorAll('button, [role="button"], a')) {
      if (!visible(el) || !enabled(el)) continue;
      const name = el.getAttribute("aria-label") || el.getAttribute("title") || el.textContent || "";
      const byName = NAME.test(name.replace(/\s+/g, " "));
      let byAttr = false;
      for (const a of el.attributes) {
        if ((a.name === "id" || a.name === "class" || a.name.startsWith("data-")) && ATTR.test(a.value)) byAttr = true;
      }
      if (byName || byAttr) out.push({ serial: reg(el), byName, byAttr });
    }
    return out;
  };
  P.click = (s) => { const el = get(s); if (el) el.click(); return !!el; };

  // -- the person's own question and its reply, without a test prompt (provider defaults) --
  // A page may show a long question collapsed: only its first lines, cut by CSS or in the
  // page's text, with its lines as separate paragraphs. So the question is recognised by the
  // first PREFIX_CHARS characters of what was sent, every space and line break left out on
  // both sides, in the text of the page's elements (clipped text counts). The newest place
  // that shows it (the last in document order) is the question; climbing from it, the first
  // level with a later visible sibling holding text of its own (not only controls, not the
  // question again) gives the user turn and the reply. Serials only; null while there is none.
  const PREFIX_CHARS = 100;
  const CONTROLS = 'button, [role="button"], [role="toolbar"], [role="menu"], [role="menuitem"]';
  const squeeze = (t) => t.replace(/[\s​-‍⁠﻿ ]+/g, "").toLowerCase();
  P.questionKey = (prompt) => squeeze(prompt).slice(0, PREFIX_CHARS);
  const ownText = (el) => {  // the element's text outside controls
    let out = "";
    const walk = (n) => {
      if (n.nodeType === 3) { out += n.nodeValue; return; }
      if (n.nodeType !== 1 || SKIP.has(n.tagName) || n.matches(CONTROLS)) return;
      if (n.shadowRoot) for (const c of n.shadowRoot.childNodes) walk(c);
      for (const c of n.childNodes) walk(c);
    };
    walk(el);
    return squeeze(out);
  };
  P.findQuestion = (prompt) => {
    const key = P.questionKey(prompt);
    if (!key) return [];
    const hits = [];
    const descend = (el) => {
      let found = false;
      for (const child of kids(el)) {
        if (SKIP.has(child.tagName)) continue;
        if (squeeze(deepText(child)).includes(key)) { found = true; descend(child); }
      }
      if (!found && el !== document.body) hits.push(el);
    };
    P.lastSearch = { key: key.length, examined: 0 };
    if (squeeze(deepText(document.body)).includes(key)) descend(document.body);
    // Never in navigation: a history entry is titled by the question's beginning, and a
    // screen-reader copy of it is a 1-pixel element.
    const inNav = (el) => { for (let x = el; x; x = parentOf(x)) if (x.matches && x.matches("a, nav, [role=navigation]")) return true; return false; };
    const tiny = (el) => { const r = el.getBoundingClientRect(); return r.width <= 2 || r.height <= 2; };
    return hits.filter((el) => visible(el) && !el.closest(EDITABLE) && !inNav(el) && !tiny(el)).map(reg);
  };
  P.startsWithQuestion = (prompt, el) => {
    const key = P.questionKey(prompt);
    const text = el ? squeeze(deepText(el)) : "";
    // At the start of the turn's text (a short label may come first), or a turn that holds
    // only the first part of a collapsed question.
    return !!key && text.length > 0 &&
      (text.slice(0, key.length + 60).includes(key) || (text.length >= 20 && key.startsWith(text)));
  };
  P.turnPair = (prompt, editor) => {
    const found = P.findQuestion(prompt);
    const key = P.questionKey(prompt);
    // What the matcher did, as codes and counts, for the diagnosis.
    const why = P.lastWhy = { key: key.length, questions: found.length, siblings: 0, hidden: 0,
                              controls_only: 0, question_line: 0, result: "no-question" };
    if (!found.length) return null;
    const whole = squeeze(prompt);
    const hit = get(found[found.length - 1]);  // the newest
    for (let user = hit; user && user !== document.body; user = parentOf(user)) {
      if (editor && user.contains(editor)) { why.result = "reached-the-editor"; return null; }
      for (let r = user.nextElementSibling; r; r = r.nextElementSibling) {
        if (editor && r.contains(editor)) break;
        why.siblings++;
        if (!visible(r) || SKIP.has(r.tagName)) { why.hidden++; continue; }
        // Without an ellipsis a collapsed question may end with: a later line of the
        // question itself is no reply.
        const text = ownText(r).replace(/^(…|\.\.\.)+|(…|\.\.\.)+$/g, "");
        if (!text) { why.controls_only++; continue; }
        if (text.startsWith(key) || whole.includes(text)) { why.question_line++; continue; }
        why.result = "found";
        return { user: reg(user), reply: reg(r) };
      }
    }
    why.result = "no-reply-sibling";
    return null;
  };
  // Whether a reply shows its action row: two or more visible controls inside it, or as the
  // next sibling, holding no text of their own. The page adds that row when a reply ends.
  P.actionRow = (s) => {
    const el = get(s);
    if (!el || !el.isConnected) return false;
    const count = (root) => [...root.querySelectorAll(CONTROLS)].filter(visible).length;
    const next = el.nextElementSibling;
    return count(el) >= 2 || !!(next && visible(next) && !ownText(next) && count(next) >= 2);
  };
  P.why = () => P.lastWhy || null;
  // Characters of the page's text, open shadow roots included: to tell, when the question is
  // not recognised, whether something new appeared after sending. A number only.
  P.textAmount = () => squeeze(deepText(document.body)).length;

  // -- a diagnosis when the question is not recognised: STRUCTURE only, never page text ----
  // Tags, the number of classes and children, text LENGTHS, visibility, sizes; a role or a
  // data-testid only when it is a plain word that is not in the page's text (as the
  // locators), else its length. `needles` are already squeezed: they are searched, never
  // returned.
  P.diagnose = (needles, editorHint) => {
    const hay = haystack();
    const safe = (v) => v == null ? null
      : (/^[A-Za-z][A-Za-z_-]{0,40}$/.test(v) && !hay.includes(v.toLowerCase()) ? v : `<len:${v.length}>`);
    const depthOf = (el) => { let d = 0; for (let x = el; x; x = parentOf(x)) if (x.parentNode instanceof ShadowRoot) d++; return d; };
    const hasControl = (el) => el.matches(CONTROLS) || matches(CONTROLS, el).length > 0;
    const sum = (el) => {
      const r = el.getBoundingClientRect();
      return { tag: el.tagName.toLowerCase(), role: safe(el.getAttribute("role")),
               testid: safe(el.getAttribute("data-testid")), classes: el.classList.length,
               children: kids(el).length, text: deepText(el).length, visible: visible(el),
               controls_only: !ownText(el) && hasControl(el), shadow_depth: depthOf(el),
               box: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)] };
    };
    const short = (el) => { const x = sum(el); return `${x.tag}${x.role ? "[role=" + x.role + "]" : ""}${x.testid ? "[testid=" + x.testid + "]" : ""}(${x.classes}c)`; };
    const path = (el) => { const out = []; for (let x = parentOf(el), i = 0; x && i < 8 && x !== document.body; x = parentOf(x), i++) out.push(short(x)); return out; };
    const around = (el) => {
      const out = [];
      for (let x = el, i = 0; x && i < 8 && x !== document.body; x = parentOf(x), i++) {
        const sibs = x.parentNode ? [...x.parentNode.children] : [];
        const at = sibs.indexOf(x);
        out.push({ level: i, node: short(x), before: Math.max(0, at), after: Math.max(0, sibs.length - at - 1),
                   following: sibs.slice(at + 1, at + 9).map(sum) });
      }
      return out;
    };
    const deepest = (needle) => {
      const hits = [];
      let examined = 0;
      const descend = (el) => {
        let found = false;
        for (const child of kids(el)) {
          if (SKIP.has(child.tagName)) continue;
          examined++;
          if (squeeze(deepText(child)).includes(needle)) { found = true; descend(child); }
        }
        if (!found && el !== document.body && hits.length < 20) hits.push(el);
      };
      if (document.body && squeeze(deepText(document.body)).includes(needle)) descend(document.body);
      return { examined, in_inner_text: squeeze(document.body ? document.body.innerText || "" : "").includes(needle),
               matches: hits.map((el) => ({ ...sum(el), in_editor: !!el.closest(EDITABLE), path: path(el), around: around(el) })) };
    };
    const hosts = [];
    let shadows = 0;
    for (const el of deepAll(document, "*")) if (el.shadowRoot) { shadows++; if (hosts.length < 20) hosts.push(short(el)); }
    const editors = deepAll(document, EDITABLE).filter(visible);
    const editor = editorHint || editors[0] || null;
    // The message list: the scrollable element with the most content, near the editor first.
    let list = null;
    const scrolls = (el) => { const st = getComputedStyle(el); return el.scrollHeight > el.clientHeight + 10 && /(auto|scroll)/.test(st.overflowY); };
    for (let x = editor && parentOf(editor); x && x !== document.body; x = parentOf(x)) {
      for (const c of kids(x)) if (scrolls(c) && (!list || c.scrollHeight > list.scrollHeight)) list = c;
    }
    if (!list) for (const el of deepAll(document, "*")) if (scrolls(el) && (!list || el.scrollHeight > list.scrollHeight)) list = el;
    const lastSix = list ? kids(list).slice(-6).map(sum) : [];
    return {
      shadow_roots: shadows, shadow_hosts: hosts,
      editors: editors.length, editor_shadow_depth: editor ? depthOf(editor) : null,
      needles: needles.map((n) => ({ length: n.length, ...deepest(n) })),
      list: list ? { ...sum(list), path: path(list), last: lastSix } : null,
    };
  };

  // -- a page that offers to sign in is not the chat: count visible elements marked so --
  P.signedOutHints = (%HINTS%);
}
""".replace("%INTERVAL%", str(WATCH_INTERVAL_MS)).replace("%HINTS%", SIGNED_OUT_HINTS_JS.strip())


@dataclass
class Discovery:
    """What discovery found. `locators` is in the shape of `candidates.json`."""

    locators: dict[str, Any] = field(default_factory=dict)
    facts: dict[str, Any] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    structure: list[str] = field(default_factory=list)  # sanitised, labelled; after send two


# One line per item that discovery may fail to find: what to give the probe instead.
ASK = {
    "signed_in": "the page looks signed out (it offers to sign in): run `probe login`, sign in "
    "and choose to stay signed in, then run this step again",
    "composer": "the message box: record a click in it with codegen",
    "send": "how to send: record a click on the send button with codegen",
    "user_turn": "your message in the thread: record a click on the text you sent",
    "assistant_turn": "the reply in the thread: record a click on the reply text",
    "new_conversation": "the new-conversation control: record a click on it with codegen",
}


async def js(page: Page, call: str, *args: Any) -> Any:
    """Call one of the installed helpers, installing them first if the page navigated."""
    await page.evaluate(INSTALL_JS)
    return await page.evaluate(f"(args) => window.__aiHarnessProbe.{call}(...args)", list(args))


def css(selector: str) -> dict[str, str]:
    return {"css": selector}


async def wait_for(check, timeout_s: float, interval_s: float = 0.25):
    deadline = time.monotonic() + timeout_s
    while True:
        value = await check()
        if value or time.monotonic() >= deadline:
            return value
        await asyncio.sleep(interval_s)


async def find_editor(page: Page, found: Discovery, lowest: bool = False) -> int | None:
    """The largest visible editable box; with `lowest`, the one lowest on the page (the
    message box sits below the conversation)."""
    editors = await js(page, "editors")
    found.facts["editors_visible"] = len(editors)
    if not editors:
        return None
    rank = (lambda e: (e["bottom"], e["area"])) if lowest else (lambda e: (e["area"], e["bottom"]))
    best = max(editors, key=rank)
    found.facts["editor_kind"] = best["kind"]
    found.facts["editor_has_paragraph"] = best["paragraph"]
    selectors = await js(page, "selectors", best["serial"], 1, None)
    if not selectors:
        return None
    found.locators["composer"] = css(selectors[0])
    return best["serial"]


@dataclass
class Timing:
    """How long a reply must stay unchanged to count as finished, and the hard limits."""

    stable_ms: int
    settle_ms: int
    deadline_s: float


@dataclass
class Sent:
    method: str | None  # "enter", "button" or None when nothing sent the prompt
    user_hits: list[int]
    answer: int | None
    echo_ms: int | None
    answer_seen_ms: int | None
    truth_ms: int | None  # watch clock: when the reply, up to its marker, last changed
    sent_watch_ms: int | None = None  # watch clock: when the prompt was submitted


async def editor_empty(page: Page, editor: int) -> bool:
    return await js(page, "editorLength", editor) == 0


async def send_and_follow(
    page: Page, editor: int, composer_css: str, prompt: str, marker: str, timing: Timing,
    method: str | None, send_css: str | None,
) -> tuple[Sent, list[int]]:
    """Type the prompt and send it, then follow the reply until it stops changing.

    With no known method, Enter is tried first; if Enter does not send, only a button that
    typing enabled is clicked (never another one). Returns what was seen and the serials of
    the buttons that typing enabled.
    """
    composer = page.locator(composer_css).first
    before = {b["serial"]: b for b in await js(page, "buttonsNear", editor)}
    await composer.fill(prompt)
    after = await js(page, "buttonsNear", editor)
    enabled_by_typing = [
        b["serial"] for b in after
        if b["visible"] and b["enabled"]
        and not (before.get(b["serial"], {}).get("visible") and before.get(b["serial"], {}).get("enabled"))
    ]
    started = time.monotonic()

    async def sent() -> bool:
        return bool(await js(page, "findText", prompt, [])) or await editor_empty(page, editor)

    used = None
    sent_at = await js(page, "watchNow")
    if method in (None, "enter"):
        await composer.press("Enter")
        if await wait_for(sent, RETRY_AFTER_S):
            used = "enter"
        elif await js(page, "editorLength", editor) == len(prompt):
            # nothing left the editor: the key press was lost while the page rendered, so a
            # second press cannot send twice
            await composer.press("Enter")
            if await wait_for(sent, ECHO_TIMEOUT_S):
                used = "enter"
    if used is None and method in (None, "button"):
        target = send_css
        if target is None and enabled_by_typing:
            selectors = await js(page, "selectors", enabled_by_typing[0], 1, None)
            target = selectors[0] if selectors else None
        if target is not None:
            await page.locator(target).first.click(timeout=5000)
            if await wait_for(sent, ECHO_TIMEOUT_S):
                used = "button"
    result = Sent(used, [], None, None, None, None, sent_at)
    if used is None:
        return result, enabled_by_typing

    async def echoed() -> list[int]:
        return await js(page, "findText", prompt, [])

    result.user_hits = await wait_for(echoed, 3.0) or []
    if result.user_hits:
        result.echo_ms = round((time.monotonic() - started) * 1000)

    async def answered() -> list[int]:
        return await js(page, "findText", marker, result.user_hits, prompt)

    hits = await wait_for(answered, timing.deadline_s, 0.1)
    if not hits:
        return result, enabled_by_typing
    result.answer = hits[-1]  # the newest place that holds the marker
    result.answer_seen_ms = round((time.monotonic() - started) * 1000)
    last_sig, truth = None, await js(page, "watchNow")
    changed_at = time.monotonic()
    while time.monotonic() - started < timing.deadline_s:
        sig = await js(page, "textSig", result.answer, marker)
        if sig != last_sig:
            last_sig, changed_at, truth = sig, time.monotonic(), await js(page, "watchNow")
        elif (time.monotonic() - changed_at) * 1000 >= timing.stable_ms + timing.settle_ms:
            break
        await asyncio.sleep(0.1)
    result.truth_ms = truth
    # Pages may replace the elements first seen (an optimistic copy of the message, a reply
    # rendered again at its end): look again, so that what follows uses live elements.
    result.user_hits = await js(page, "findText", prompt, [], None) or result.user_hits
    again = await js(page, "findText", marker, result.user_hits, prompt)
    if again:
        result.answer = again[-1]
    return result, enabled_by_typing


async def first_selector(page: Page, serial: int) -> str:
    selectors = await js(page, "selectors", serial, 1, None)
    if not selectors:
        raise LookupError("no stable selector")
    return selectors[0]


async def levels_between(page: Page, hit: int, other: int | None, editor: int) -> list[int]:
    """The element and its ancestors that do not also hold `other` (or the editor)."""
    levels = []
    for serial in await js(page, "chain", hit):
        if other is not None and await js(page, "contains", serial, other):
            break
        if await js(page, "contains", serial, editor):
            break
        levels.append(serial)
    return levels


async def nearest(page: Page, hits: list[int], target: int) -> int:
    """Of several places that hold the prompt, the one closest to the reply in the tree."""
    target_chain = await js(page, "chain", target)
    best, best_rank = hits[0], len(target_chain) + 1
    for hit in hits:
        for rank, serial in enumerate(target_chain):
            if await js(page, "contains", serial, hit):
                if rank < best_rank:
                    best, best_rank = hit, rank
                break
    return best


async def candidates_by_level(page: Page, levels: list[int]) -> list[tuple[int, list[str]]]:
    return [(index, await js(page, "selectors", serial, 1, None)) for index, serial in enumerate(levels)]


async def pick_turn(
    page: Page, options: list[tuple[int, list[str]]], newest: int
) -> tuple[str, int] | None:
    """After the second send: the highest level whose selector now matches exactly two
    elements, the last of which holds the new text."""
    for index, selectors in reversed(options):
        for selector in selectors:
            if await js(page, "count", selector, None) == 2 and await js(
                page, "lastContains", selector, newest
            ):
                return selector, index
    return None


def kind_of(selector: str) -> str:
    """The kind of a selector, for the tenant-free summary (never the selector itself)."""
    if "[data-" in selector:
        return "data-attribute"
    if "[role=" in selector:
        return "role"
    if "[id=" in selector:
        return "id"
    if "[contenteditable" in selector or "[type=" in selector or "[aria-" in selector:
        return "attribute"
    if "." in selector:
        return "class"
    return "tag"


async def discover(
    page: Page, prompts: tuple[str, str], markers: tuple[str, str], timing: Timing, locate_reference
) -> Discovery:
    """Two fixed sends in one conversation, then a check of the new-conversation control."""
    found = Discovery()
    facts = found.facts
    facts["sends"] = 0
    facts["signed_out_hints"] = await js(page, "signedOutHints")
    if facts["signed_out_hints"]:
        found.missing = ["signed_in"]  # never type into a page that offers to sign in
        return found
    editor = await find_editor(page, found)
    if editor is None:
        found.missing = ["composer"]
        return found
    composer_css = found.locators["composer"]["css"]
    url_before = page.url

    await js(page, "watchStart")
    first, enabled = await send_and_follow(
        page, editor, composer_css, prompts[0], markers[0], timing, None, None
    )
    path_changed = await js(page, "watchPathChanged")
    watched = await js(page, "watchStop")
    facts["sends"] = 1 if first.method else 0
    facts["send_with"] = first.method
    if first.method is None:
        found.missing = ["send"]
        return found
    found.locators["send_with"] = first.method
    send_css = None
    if enabled:
        selectors = await js(page, "selectors", enabled[0], 1, None)
        send_css = selectors[0] if selectors else None
    if send_css:
        found.locators["send"] = css(send_css)
    elif first.method == "button":
        found.missing.append("send")
    facts["send_button_found"] = send_css is not None
    facts["echo_ms"] = first.echo_ms
    facts["answer_seen_ms"] = first.answer_seen_ms
    facts["user_echo_found"] = bool(first.user_hits)
    if first.answer is None:
        found.missing += (["user_turn"] if not first.user_hits else []) + ["assistant_turn"]
        return found

    user_hit = await nearest(page, first.user_hits, first.answer) if first.user_hits else None
    user_levels = await levels_between(page, user_hit, first.answer, editor) if user_hit else []
    answer_levels = await levels_between(page, first.answer, user_hit, editor)
    user_options = await candidates_by_level(page, user_levels)
    answer_options = await candidates_by_level(page, answer_levels)
    ref = locate_reference([url_before], [page.url])
    facts["conversation_ref"] = ref.model_dump(mode="json", exclude_none=True) if ref else None

    # End-of-response candidates, from what changed while the first reply streamed.
    truth = first.truth_ms or 0
    turn_top = answer_levels[-1] if answer_levels else first.answer
    stops = [
        w for w in watched
        if w["button"] and w["appeared"] is not None and w["appeared"] <= truth
        and w["disappeared"] is not None and not w["visibleNow"] and w["selectors"]
    ]
    stop = min(stops, key=lambda w: abs(w["disappeared"] - truth), default=None)
    if stop:
        found.locators["stop"] = css(stop["selectors"][0])
    dones = [
        w for w in watched
        if w["button"] and w["appeared"] is not None and w["visibleNow"]
        and await js(page, "contains", turn_top, w["serial"])
    ]
    done = min(dones, key=lambda w: abs(w["appeared"] - truth), default=None)
    busy_items = [
        w for w in watched
        if w["busyTrue"] is not None and w["busyEnd"] is not None and w["selectors"]
    ]
    busy = min(busy_items, key=lambda w: abs(w["busyEnd"] - truth), default=None)
    facts["truth_watch_ms"] = first.truth_ms
    # When the conversation id reaches the address, against the reply's start and end, all
    # from the moment the first prompt was submitted (watch clock; times only, no address).
    sent_at = first.sent_watch_ms or 0

    def since(t: int | None) -> int | None:
        return None if t is None else max(0, t - sent_at)

    facts["id_in_url_after_send_ms"] = since(path_changed)
    facts["reply_start_after_send_ms"] = since(stop["appeared"]) if stop else None
    facts["reply_end_after_send_ms"] = since(first.truth_ms)
    facts["stop_found"] = stop is not None
    facts["busy_found"] = busy is not None
    facts["controls_appeared"] = sum(1 for w in watched if w["appeared"] is not None)

    # Second send: the turn locators must now match exactly two turns each.
    second, _ = await send_and_follow(
        page, editor, composer_css, prompts[1], markers[1], timing, first.method, send_css
    )
    facts["sends"] = 2 if second.method else 1
    if second.answer is not None:
        newest_user = (
            await nearest(page, second.user_hits, second.answer) if second.user_hits else None
        )
        picked = await pick_turn(page, user_options, newest_user) if newest_user else None
        if picked:
            found.locators["user_turn"] = css(picked[0])
            facts["user_turn_level"] = picked[1]
        picked = await pick_turn(page, answer_options, second.answer)
        if picked:
            found.locators["assistant_turn"] = css(picked[0])
            facts["assistant_turn_level"] = picked[1]
            chosen = answer_levels[picked[1]]
            if done and await js(page, "contains", chosen, done["serial"]):
                scoped = await js(page, "selectors", done["serial"], 1, chosen)
                if scoped:
                    found.locators["response_done_control"] = css(scoped[0])
            if busy and busy["serial"] != chosen:
                found.locators["busy_region"] = css(busy["selectors"][0])
    facts["done_control_found"] = "response_done_control" in found.locators
    facts["user_hits"] = [len(first.user_hits), len(second.user_hits)]
    facts["user_levels"] = len(user_levels)
    facts["user_level_counts"] = [
        [await js(page, "count", selector, None) for selector in selectors]
        for _, selectors in user_options
    ]
    labels = {editor: "editor"}
    for name, hits in (("user-one", first.user_hits), ("user-two", second.user_hits)):
        labels |= {hit: name for hit in hits}
    for name, hit in (("answer-one", first.answer), ("answer-two", second.answer)):
        if hit is not None:
            labels[hit] = name
    for name, level in (("user-level", user_levels), ("answer-level", answer_levels)):
        labels |= {serial: name for serial in level if serial not in labels}
    found.structure = await structure_dump(page, labels)
    for part in ("user_turn", "assistant_turn"):
        if part not in found.locators:
            found.missing.append(part)

    # New conversation: a control named or marked like one, proven by what it does.
    candidates = await js(page, "newChatCandidates")
    facts["new_chat_candidates"] = len(candidates)
    facts["new_chat_verified"] = False
    turns = [found.locators[p]["css"] for p in ("user_turn", "assistant_turn") if p in found.locators]
    tried = facts["new_chat_tried"] = []
    for candidate in candidates[:3]:
        attempt = {"by_name": candidate["byName"], "selector": False, "clicked": False}
        tried.append(attempt)
        try:
            selector = await first_selector(page, candidate["serial"])
        except LookupError:
            continue
        attempt["selector"] = True
        url_then = page.url
        try:
            await page.locator(selector).first.click(timeout=5000)
        except PlaywrightError:
            continue
        attempt["clicked"] = True

        async def emptied() -> bool:
            counts = [await js(page, "count", t, None) for t in turns]
            return page.url != url_then and all(c == 0 for c in counts)

        if turns and await wait_for(emptied, NEW_CHAT_TIMEOUT_S):
            found.locators["new_conversation"] = css(selector)
            facts["new_chat_verified"] = True
            facts["new_chat_by_name"] = candidate["byName"]
            break
        attempt["url_changed"] = page.url != url_then
        attempt["turn_counts"] = [await js(page, "count", t, None) for t in turns]
    # Not required: without the control a new conversation opens at the configured address.
    facts["locator_kinds"] = {
        name: kind_of(spec["css"]) for name, spec in found.locators.items() if isinstance(spec, dict)
    }
    return found


