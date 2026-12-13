"""The harness's own browser as an internal server of the plan catalogue (browser-tool).

`browser.read` and `browser.find` are reads, every argument bounded, so inside the agent they
run by rule with no box, like the work folder's reads. A read returns one part of the page's
text at a time (`offset` for the next) sized to fit the provider's message (`size_reads`);
`find` searches the whole text of the last read of the page, kept in memory only.
`browser.open`, `browser.click`, `browser.type` and `browser.press` are actions: a step kind of their own (`InternalServer.action_tools`), never
run by the gateway (the policy denies a write), only by `run_action_plan` after the box of
each action, in order; the first one not done stops the plan. A plan of actions holds actions
only (`mixed_plan`).

All of it works on one dedicated tab (`harness.browser_tab`) of the harness's own Edge. The
server exists only while the person turned the browser on (`/browser on`, or
`HARNESS_BROWSER=on` at start): otherwise no `browser` server is in the catalogue and a plan
that names it is `server_not_allowed`. Its name is reserved: a local MCP list that declares
`browser` is refused when it is read.

What a page says is foreign text: the read's text, an element's name, a page's title. It goes
in a result's `| ` lines, never in a harness line. The audit keeps the tool, a keyed hash of
the arguments, the decision, the status and the sizes in `tool_calls`: never an address, a
selector or a typed text.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from datetime import UTC, timedelta
from typing import TYPE_CHECKING, Any

from harness.browser.page_text import FIND_MAX_CHARS, OFFSET_MAX, READ_MAX_CHARS
from harness.browser_tab import (
    BrowserTab,
    BrowserToolError,
    Target,
    call_soon,
    host_of,
    typed_text,
)
from harness.mcp.audit import PlanLink, new_call_id
from harness.mcp.config import InternalServer, ToolEntry
from harness.mcp.policy import ParsedArguments
from harness.outcome import DONE, NOT_DONE, Outcome
from harness.storage.database import transaction, utc_now
from harness.text.safe_text import terminal_safe

if TYPE_CHECKING:
    from harness.mcp.client import StopSignal

SERVER = "browser"
ENV = "HARNESS_BROWSER"
ACTION_TOOLS = frozenset({"open", "click", "type", "press"})
FIELD_ROLES = frozenset({"textbox", "searchbox", "combobox"})  # what `type` may fill
READ_TIMEOUT_S = 30
ACTION_TIMEOUT_S = 60
# The result budget of one `browser.read` in the next turn (loop.py): its own, not the 4 KB of
# another step; shared only by the plan's other reads of the browser.
READ_SEND_MAX_BYTES = 12 * 1024
TEXT_MAX_CHARS = 2_000
READ_MIN_CHARS = 600  # a part smaller than this is no use; the loop's fitting cuts further
URL_MAX_CHARS = 2_000
SELECTOR_MAX_CHARS = 64  # bounded (`BOUNDED_STRING_MAX_LENGTH`): the read runs by rule
TARGET_MAX_CHARS = 200
_PRINTABLE = r"[ -~]+"
BUTTON_QUESTION = ("Approve does this one browser action now; Reject does nothing, and the "
                   "model is told.")

TOOLS: dict[str, ToolEntry] = {
    "read": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": READ_MAX_CHARS * 4 + 1024,
        "description": "visible text of the tab's main region or a CSS selector, by parts "
                       "(offset), and its elements (mode controls: only them)",
        "arguments": {
            "selector": {"type": "string", "max_length": SELECTOR_MAX_CHARS,
                         "pattern": _PRINTABLE, "required": False},
            "offset": {"type": "integer", "minimum": 0, "maximum": OFFSET_MAX},
            "mode": {"type": "enum", "values": ["text", "controls"]},
        },
    }),
    "find": ToolEntry.model_validate({
        "operation": "read",
        "auto_read": True,
        "max_result_bytes": READ_MAX_CHARS * 4 + 1024,
        "description": "lines of the last read page's whole text that hold a text (any "
                       "case, literal), with context and offsets",
        "arguments": {
            "text": {"type": "string", "max_length": FIND_MAX_CHARS, "pattern": _PRINTABLE,
                     "required": True},
        },
    }),
    "open": ToolEntry.model_validate({
        "operation": "write",
        "description": "open an http(s) address in the browser tab; the person approves it",
        "arguments": {
            "url": {"type": "string", "max_length": URL_MAX_CHARS,
                    "pattern": r"https?://[!-~]+", "required": True},
        },
    }),
    "click": ToolEntry.model_validate({
        "operation": "write",
        "description": "click an element: a handle of the last browser.read or a CSS "
                       "selector; the person approves it",
        "arguments": {
            "target": {"type": "string", "max_length": TARGET_MAX_CHARS,
                       "pattern": _PRINTABLE, "required": True},
        },
    }),
    "type": ToolEntry.model_validate({
        "operation": "write",
        "description": "clear a field (handle or CSS selector) and type text in it; \\n in "
                       "text is a line break; the person approves it",
        "arguments": {
            "target": {"type": "string", "max_length": TARGET_MAX_CHARS,
                       "pattern": _PRINTABLE, "required": True},
            "text": {"type": "string", "max_length": TEXT_MAX_CHARS, "required": True},
        },
    }),
    "press": ToolEntry.model_validate({
        "operation": "write",
        "description": "press a key in the tab (Enter, Escape, Tab, Control+S...); the "
                       "person approves it",
        "arguments": {
            "key": {"type": "string", "max_length": 32,
                    "pattern": r"[A-Za-z0-9]+(\+[A-Za-z0-9]+)*", "required": True},
        },
    }),
}
READ_ONLY = {"read": TOOLS["read"], "find": TOOLS["find"]}
READS = frozenset(READ_ONLY)


def browser_setting(environ) -> bool:
    """`HARNESS_BROWSER`: `on` turns the browser tools on at start; anything else, off."""
    return (environ.get(ENV) or "").strip().lower() == "on"


def _hmac(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def record_call(conn: sqlite3.Connection, key: bytes, *, tool: str, canonical_args: bytes,
                status: str, error: str | None, result_bytes: int | None, duration_ms: int,
                plan: PlanLink | None) -> str:
    """One `tool_calls` row, finished: never an address, a selector or a text."""
    call_id = new_call_id()
    now = utc_now()
    operation = "read" if tool in READS else "write"
    if status == "denied":
        decision, reason = "denied", "write_requires_approval"
    else:
        decision, reason = "allowed", "allowed"
    with transaction(conn):
        conn.execute(
            "INSERT INTO tool_calls (call_id, server, tool, operation, decision, reason, "
            "args_hmac, args_bytes, status, error_code, result_bytes, duration_ms, "
            "created_at, finished_at, plan_id, plan_step) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, SERVER, tool, operation, decision, reason,
             _hmac(key, canonical_args) if canonical_args else None, len(canonical_args),
             status, error, result_bytes, duration_ms, now, now,
             plan.plan_id if plan is not None else None,
             plan.position if plan is not None else None))
    return call_id


class BrowserServer(InternalServer):
    """The `browser` server of one conversation's tab."""

    tools = TOOLS
    writes_by_diff = True  # its actions go to `run_action_plan`, one box each
    action_tools = ACTION_TOOLS
    call_timeout_s = READ_TIMEOUT_S

    def __init__(self, tab: BrowserTab, *, actions: bool = True) -> None:
        self.tab = tab
        if not actions:  # plan mode: the read only
            self.tools = READ_ONLY
            self.writes_by_diff = False
            self.action_tools = frozenset()

    def bound(self) -> dict[str, Any]:
        return {"internal": SERVER}

    def call(self, conn: sqlite3.Connection, key: bytes, tool: str, parsed: ParsedArguments,
             plan: PlanLink | None, stop: StopSignal | None = None):
        from harness.mcp.client import Outcome as CallOutcome
        from harness.mcp.gateway import COMPLETED, FAILED, TIMEOUT, CallReport
        from harness.mcp.policy import Decision
        from harness.mcp.render import Rendered
        from harness.workspace.server import bounded

        started = time.monotonic()
        allowed = Decision(True, "allowed", operation="read")
        given = parsed.value if isinstance(parsed.value, dict) else {}
        selector = given.get("selector")
        offset = given.get("offset") or 0
        mode = given.get("mode") or "text"

        def work():
            try:
                if tool == "find":
                    return "ok", self.tab.find(given["text"])
                return "ok", call_soon(
                    self.tab, lambda tab: tab.read(selector, offset=offset, mode=mode),
                    self.call_timeout_s)
            except BrowserToolError as refused:
                return refused.code, f"refused: {refused.code}: {refused.detail}"

        if tool not in READS:  # never: the policy denies every action
            finished, answer = True, ("not_a_read", "refused: not a read of the browser")
        else:
            finished, answer = bounded(work, self.call_timeout_s + 1, stop)
        duration = int((time.monotonic() - started) * 1000)
        if not finished:
            code = "interrupted" if stop is not None and stop.is_set() else "timeout"
            call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                                  status="timeout" if code == "timeout" else "failed",
                                  error=code, result_bytes=None, duration_ms=duration,
                                  plan=plan)
            outcome = CallOutcome(phase="call", error_code=code, call_sent=True,
                                  interrupted=code == "interrupted", duration_ms=duration)
            if code == "interrupted":
                interrupt = KeyboardInterrupt()
                interrupt.outcome = outcome  # type: ignore[attr-defined]
                raise interrupt
            return CallReport(TIMEOUT, allowed, outcome, "timeout", call_id=call_id)
        code, text = answer
        text = text.encode("utf-8", "replace").decode("utf-8")
        data = text.encode("utf-8")
        ok = code == "ok"
        call_id = record_call(conn, key, tool=tool, canonical_args=parsed.canonical,
                              status="completed" if ok else "failed",
                              error=None if ok else "tool_error",
                              result_bytes=len(data) if ok else None, duration_ms=duration,
                              plan=plan)
        outcome = CallOutcome(phase="done", call_bytes=len(data), duration_ms=duration,
                              call_sent=True)
        if ok:
            return CallReport(COMPLETED, allowed, outcome, None, Rendered(text, 0), call_id)
        return CallReport(FAILED, allowed, outcome, "tool_error", Rendered(text, 0), call_id)


def size_reads(config, chars: int | None) -> None:
    """The characters each browser read (and find) of the next plan may return, so that its
    results fit the provider's message (the loop's estimate, `loop.read_page_chars`); None
    puts back the read's own size. Nothing when the browser is off."""
    server = config.internal.get(SERVER) if config is not None else None
    if isinstance(server, BrowserServer):
        server.tab.read_chars = chars if chars is None else max(READ_MIN_CHARS, chars)


def with_browser(config, tab: BrowserTab | None, *, actions: bool = True):
    """The policy view plus the `browser` server, while the person has it on."""
    if tab is None:
        return config
    import dataclasses

    return dataclasses.replace(config, internal={**config.internal,
                                                 SERVER: BrowserServer(tab, actions=actions)})


# -- the actions: one box each ------------------------------------------------------------------


def _clip(text: str, limit: int = 60) -> str:
    text = terminal_safe(" ".join(text.split()))
    return text if len(text) <= limit else text[:limit - 1] + "…"


# Review of #107, M3: keys that can submit a form or send a message from where the focus is.
SENDING_KEYS = frozenset({"enter", "control+enter", "meta+enter", "shift+enter",
                          "numpadenter"})
KEY_WARNING = "warning: this key can submit or send"


def key_warns(key: str) -> bool:
    return key.lower() in SENDING_KEYS or len(key) == 1


def _leaves(url: str | None, tab_url: str | None) -> str:
    """The host of an address (IDNA), and whether it leaves the tab's host (M2, S4)."""
    host = host_of(url) or "-"
    here = host_of(tab_url)
    if here is not None and host != here:
        return f"{host} (leaves {here})"
    return host


def box_rows(tool: str, arguments: dict, target: Target | None, where: str | None,
             *, tab_url: str | None = None, focus: Target | None = None) -> list[str]:
    """What the box shows of one action, exactly (its content rows; the hash binds them).
    An element's name and a page's title are the page's words: shown here, cleaned, in
    quotes. A click says where it goes (review of #107, M2); a key says what has the focus
    and warns when it can submit (M3); an address shows its host (S4)."""
    rows = [f"tool:    browser.{tool}"]
    if tool == "open":
        rows.append(f"url:     {terminal_safe(arguments['url'])}")
        rows.append(f"host:    {terminal_safe(_leaves(arguments['url'], tab_url))}")
    if target is not None:
        rows.append(f"target:  {terminal_safe(target.shown)}")
        rows.append(f"css:     {terminal_safe(target.selector.removeprefix('css='))}")
        if tool == "click" and target.href:
            rows.append(f"href:    {terminal_safe(target.href)}")
            rows.append(f"host:    {terminal_safe(_leaves(target.href, tab_url))}")
        if tool == "click" and target.submits and target.direct:
            method, action = target.submits
            rows.append(f"submits: {terminal_safe(method)} {terminal_safe(action)}")
            rows.append(f"host:    {terminal_safe(_leaves(action, tab_url))}")
    if tool == "press":
        rows.append(f"key:     {terminal_safe(arguments['key'])}")
        if focus is None:
            rows.append("focus:   the page itself (no element has the focus)")
        else:
            rows.append(f"focus:   {terminal_safe(focus.role)} \"{_clip(focus.name)}\"")
            if focus.submits:
                method, action = focus.submits
                rows.append(f"form:    {terminal_safe(method)} {terminal_safe(action)} "
                            f"(host {terminal_safe(_leaves(action, tab_url))})")
        if key_warns(arguments["key"]):
            rows.append(KEY_WARNING)
    if where is not None:
        rows.append(f"tab now: {terminal_safe(where)}")
    if tool == "type":
        text = typed_text(arguments["text"])
        lines = text.split("\n")
        rows.append(f"text:    {len(text)} characters, {len(lines)} line(s), exactly "
                    "(it replaces what the field holds):")
        rows += [f"  | {terminal_safe(line)}" for line in lines]
    return rows


def _outcome_line(tool: str, arguments: dict, target: Target | None, where: str) -> str:
    if tool == "open":
        return f"opened {terminal_safe(where)}"
    if tool == "click":
        return f"clicked {_clip(target.shown if target else '')}"
    if tool == "type":
        count = len(typed_text(arguments["text"]))
        return f"typed {count} characters into {_clip(target.shown if target else '')}"
    return f"pressed {terminal_safe(arguments['key'])}"


def _detail(tool: str, arguments: dict, target: Target | None) -> str:
    """The harness's words of a done action for the next turn: never the page's."""
    named = (target.handle if target is not None and target.handle else "the selector")
    if tool == "open":
        return "opened"
    if tool == "click":
        return f"clicked {named}"
    if tool == "type":
        return f"typed {len(typed_text(arguments['text']))} characters into {named}"
    return f"pressed {arguments['key']}"


async def run_action_plan(plan, request, request_id, config, conn, view, terminal, setting, *,
                          tab: BrowserTab, key: bytes):
    """The loop's plan of browser actions: each one shown and asked in its own box, in
    order, and done once approved; the first one not done stops the plan. Shaped as a plan of
    writes for the loop (`error_code` `rejected`, or an unanswered box that stops it)."""
    from harness.mcp.plan_flow import PlanOutcome, withdraw_pending_interrupt
    from harness.mcp.plan_run import (
        PlanReport,
        StepResult,
        deadline_s,
        new_plan_id,
        plan_proposal,
        record_plan,
    )
    from harness.mcp.policy import entry_sha256
    from harness.workspace.write_flow import Asker, Notice, _plan_started, ask, finish_plan

    plan_id = new_plan_id()
    proposal = plan_proposal(plan, session_id=request.session_id, request_id=request_id,
                             plan_id=plan_id)
    record_plan(conn, plan_id=plan_id, session_id=request.session_id, request_id=request_id,
                plan=plan, approval_hash=proposal.sha256, deadline=deadline_s(plan, config),
                now=setting.clock(), ttl_s=setting.ttl_s)
    _plan_started(conn, plan_id, setting.clock())
    total = len(plan.steps)
    view.say(f"plan: {plan_id}: {total} browser action(s); each one is shown and asked in its "
             "own box, in order; the first one not done stops the plan")
    cut: list[bool] = []

    def interrupted() -> bool:
        hit = withdraw_pending_interrupt()
        if hit:
            cut.append(True)
        return hit

    # permission-modes: a browser action asks its box in EVERY mode (`ask` here whatever the
    # person's mode is), and its box never offers "Always allow" (`ask` gets no `always`).
    asker = Asker(terminal=terminal, show=view.approval, say=view.say, ttl_s=setting.ttl_s,
                  clock=setting.clock, confirm_rejection=setting.confirm_rejection,
                  interrupted=interrupted, explain=setting.explain, permission="ask")
    results: list[StepResult] = []
    stopped_at: int | None = None
    plan_error: str | None = None
    for position, step in enumerate(plan.steps, start=1):
        if stopped_at is not None:
            results.append(StepResult(position, step.id, step.server, step.tool, "not_run",
                                      detail="an earlier action was not done"))
            continue
        link = PlanLink(plan_id, position)
        arguments = dict(step.arguments)
        started = time.monotonic()

        def finish(status: str, error: str | None, detail: str, text: str = "",
                   code: str | None = None) -> None:
            nonlocal stopped_at, plan_error
            error = error or ("tool_error" if status == "failed" else None)
            call_id = record_call(
                conn, key, tool=step.tool, canonical_args=step.canonical_arguments,
                status=status, error=error,
                result_bytes=len(text.encode("utf-8")) if status == "completed" else None,
                duration_ms=int((time.monotonic() - started) * 1000), plan=link)
            results.append(StepResult(position, step.id, step.server, step.tool, status,
                                      error_code=code, detail=detail, text=text,
                                      call_id=call_id,
                                      result_bytes=len(text.encode("utf-8"))))
            if status != "completed":
                stopped_at, plan_error = position, code or "tool_error"

        if entry_sha256(setting.load_config(), step.server, step.tool) != step.entry_sha256:
            view.say(Outcome(f"refused: browser.{step.tool}: the browser tools changed since "
                             "the plan was read (/browser off?); nothing was done", NOT_DONE))
            finish("failed", None, "refused: list_changed: the browser tools changed since the "
                   "plan was read; nothing was done", code="list_changed")
            continue
        target: Target | None = None
        focus: Target | None = None
        where: str | None = None
        try:
            if step.tool in ("click", "type"):
                target = await tab.target(arguments["target"])
            if step.tool == "type" and target is not None and target.role not in FIELD_ROLES:
                raise BrowserToolError("not_a_field", f"{target.handle or 'the selector'} is a "
                                       f"{target.role or 'element'}, not a text field")
            if step.tool == "press":
                focus = await tab.focus()
                key_pressed = arguments["key"]
                if len(key_pressed) == 1 and key_pressed.isalnum() and (
                        focus is None or focus.role not in FIELD_ROLES):
                    # Review of #107, M3: a bare letter or digit outside a text field is a
                    # page's shortcut (send, delete, archive): refused, never asked.
                    raise BrowserToolError("shortcut_key", "a single letter or digit is "
                                           "pressed only while a text field has the focus")
            if step.tool != "open":
                where = await tab.where()
        except BrowserToolError as refused:
            view.say(Outcome(f"refused: browser.{step.tool}: {refused.code}: {refused.detail}; "
                             "nothing was done", NOT_DONE))
            finish("failed", None, f"refused: {refused.code}: {refused.detail}; nothing was "
                   "done", code="tool_error")
            continue
        rows = box_rows(step.tool, arguments, target, where, tab_url=tab.current_url(),
                        focus=focus)
        nonce = secrets.token_hex(8)
        approval_hash = hashlib.sha256(json.dumps(
            {"scope": "browser-action/1", "plan": plan_id, "position": position,
             "session": str(request.session_id), "rows": rows, "nonce": nonce},
            ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        asked = setting.clock()
        expires = (asked + timedelta(seconds=setting.ttl_s)).astimezone(UTC).isoformat()
        head = ["Browser action approval requested",
                f"  action:   step {position} of {total} ({terminal_safe(step.id)}): "
                f"browser.{step.tool}, the model's proposal: you decide",
                "  where:    the harness's own Edge tab (dedicated profile, signed-in "
                "sessions included); a click or a key can send, save or delete on the site"]
        details = [f"  source:   the model's plan {plan_id}",
                   f"  hash:     {approval_hash}",
                   f"  expires:  {expires} (UTC)"]
        state, _means = ask(asker, Notice(head, details, details), rows, approval_hash, asked,
                            button_question=BUTTON_QUESTION)
        if state != "granted":
            view.say(Outcome(f"not done: browser.{step.tool}: {state}; nothing was done",
                             NOT_DONE))
            finish("denied", None, f"not done: the person did not approve it ({state})",
                   code=state)
            continue
        try:
            if step.tool == "open":
                where = await asyncio.wait_for(tab.open(arguments["url"]), ACTION_TIMEOUT_S)
            elif step.tool == "click":
                where = await asyncio.wait_for(tab.click(target), ACTION_TIMEOUT_S)
            elif step.tool == "type":
                where = await asyncio.wait_for(tab.type(target, arguments["text"]),
                                               ACTION_TIMEOUT_S)
            else:
                where = await asyncio.wait_for(tab.press(arguments["key"], focus),
                                               ACTION_TIMEOUT_S)
        except BrowserToolError as refused:
            view.say(Outcome(f"failed: browser.{step.tool}: {refused.code}: {refused.detail}",
                             NOT_DONE))
            finish("failed", None, f"failed: {refused.code}: {refused.detail}",
                   code="tool_error")
            continue
        except TimeoutError:
            view.say(Outcome(f"failed: browser.{step.tool}: it took more than "
                             f"{ACTION_TIMEOUT_S} s; check the tab", NOT_DONE))
            finish("failed", None, f"failed: timeout after {ACTION_TIMEOUT_S} s; the tab may "
                   "have done part of it", code="tool_error")
            continue
        line = _outcome_line(step.tool, arguments, target, where)
        view.say(Outcome(line, DONE))
        # What goes back: the harness's words in the detail, the page's (an element's name,
        # the title) in the text, which the loop sends as foreign lines.
        detail = _detail(step.tool, arguments, target)
        page_words = ([f"element: {target.role} \"{target.name}\""] if target else []) + \
            [f"page now: {where}"]
        popups = tab.take_popups()
        if popups:  # S5: what the page tried to open, closed by the harness
            view.say(f"browser: the page opened {popups} window(s); the harness closed them")
            detail += f"; the page opened {popups} new window(s), closed by the harness"
        finish("completed", None, detail, "\n".join(page_words))
    status = "completed" if stopped_at is None else "failed"
    if cut:
        status, plan_error = "interrupted", "interrupted"
    error = None if status == "completed" else plan_error
    finish_plan(conn, plan_id, setting.clock(), status, stopped_at, error, say=view.say)
    sent = (f"what became of each action goes back to {setting.loop_to} in the next turn"
            if setting.loop_to is not None and status != "interrupted" else
            "nothing more is sent")
    view.say(f"plan: {plan_id}: {sum(r.status == 'completed' for r in results)} of {total} "
             f"browser action(s) done; {sent}")
    return PlanOutcome("ran", PlanReport(plan_id, status, tuple(results), stopped_at, error,
                                         "" if status == "completed" else "stopped"))
