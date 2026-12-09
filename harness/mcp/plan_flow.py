"""`/plan`: one question, one plan, one approval, the reads, the results (code-mode slice 2).

The steps, in order, and what stops each:

1. The catalogue from the local allowlist (`plan_prompt`); no read tool, or a catalogue over
   its bounds, stops here: nothing recorded, nothing sent.
2. One question to the provider, with a new nonce and the harness's instructions first
   (`SessionService.ask_plan`): the provider's size check runs on the whole text before
   anything is recorded; a timeout after the send leaves the request `uncertain`, never resent.
3. The reply is shown as any reply. It is read for a plan only here, only because the person
   typed `/plan`, and only if it completed whole (`read_plan_reply`). No plan: it is the
   answer. A refusal: its reason is shown and nothing more happens (no repair, no resend).
4. The plan's approval (D9): the box (buttons) on the full screen, the typed code elsewhere,
   with the harness's header and the steps written by the harness from the validated plan;
   the approval is bound to the plan's id, its hash (which covers the nonce), the session and
   the question's request, and expires. A plan whose steps are all reads the local list
   allows by rule (`auto_read`, code-mode A2) is approved by that rule instead, unless the
   rule is switched off (`HARNESS_AUTO_READ=off`): no box, a `running plan:` line with every
   step first, and `means = rule` in the record and the audit.
5. The steps run in a worker thread (`plan_run.execute_plan`), which Ctrl+C stops through a
   `StopSignal`; each step's result is shown as text from outside the harness, under a line
   the harness writes. Nothing goes back to the provider: exactly one question per `/plan`.

The conversation and the `plan` command show it through a `PlanView`; neither adds a way to
approve: the only answer that runs a plan is `approvals.decide` granting this plan's hash.
"""

from __future__ import annotations

import asyncio
import functools
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from harness.core.contracts import RequestStatus
from harness.core.errors import UsageError
from harness.core.service import SessionService
from harness.mcp.config import LoadedConfig
from harness.mcp.plan import NoPlan, Plan, Refusal, read_plan_reply
from harness.mcp.plan_prompt import build_catalogue, plan_instructions
from harness.mcp.plan_run import (
    BUTTON_QUESTION,
    RESULTS_SHOWN_ONLY,
    SHOWN_MAX_BYTES,
    ApprovedPlan,
    PlanReport,
    StepResult,
    approval_header,
    deadline_s,
    execute_plan,
    new_plan_id,
    plan_proposal,
    record_plan,
    record_rule,
    record_verdict,
)
from harness.memory.context import ProjectContext, new_nonce
from harness.memory.recall import Recall
from harness.outcome import DONE, NOT_DONE, Outcome
from harness.providers.base import LLMProvider
from harness.skills.approvals import Terminal, Verdict, decide
from harness.text.safe_text import safe_line

PLAN_COMMAND = "/plan"


# loop-prompt-economy D6: the kinds of text a view shows as its output style says.
SENT = "sent"  # what a turn of a loop sends, whole
PLAN = "plan"  # a reply that holds a valid plan (the model's raw JSON)
RESULT = "result"  # the text a step of a plan returned
INSTRUCTIONS = "instructions"  # the harness's block sent before a /plan or /agent question
DETAIL_KINDS = (SENT, PLAN, RESULT, INSTRUCTIONS)


class PlanView(Protocol):
    """Where the steps of `/plan` are shown. Every method gets harness text except `reply`
    (the provider's reply) and the `text` of `result` (a tool's result): those are foreign
    and the view shows them as such."""

    def say(self, text: str) -> None: ...

    def reply(self, text: str) -> None: ...

    def result(self, header: str, text: str) -> None: ...

    def detail(self, header: str | None, summary: str, text: str, *, kind: str,
               excerpt: str = "", markdown: bool = False) -> None:
        """loop-prompt-economy D3, D6: `header` (a harness line, shown as it is), then `text`
        of `kind` (SENT, PLAN, RESULT, INSTRUCTIONS) as the output style says: one line of
        `summary` (harness words) and `excerpt` (a short line drawn from foreign text, shown
        as such), folded under that line, or whole. Never hidden for good: one keypress or
        one command away (INSTRUCTIONS: `/context`)."""
        ...

    def approval(self, header: list[str], content: list[str],
                 details: list[str] | tuple[str, ...] = ()) -> str:
        """Lay out the notice (`header` above the content, `details` below it) and hand it
        to the terminal; return the text `decide` shows."""
        ...

    def waiting(self) -> AbstractAsyncContextManager[None]: ...


@dataclass(frozen=True)
class PlanRequest:
    question: str
    session_id: UUID
    provider: LLMProvider
    context: ProjectContext | None = None
    attachment: str | None = None
    # memory-recall: the memory line, the preferences and the start block of turn 1.
    recall: Recall | None = None


@dataclass(frozen=True)
class PlanOutcome:
    """How one `/plan` ended: `answer` (the reply held no plan), `refused` (it held one the
    reader refused, or the question did not complete), `not_approved` (rejected, expired or
    undecided), `interrupted` (Ctrl+C at the code prompt: recorded as undecided) or `ran` (the
    executor was called; `report` says what it did)."""

    kind: str
    report: PlanReport | None = None

    @property
    def ok(self) -> bool:
        return self.kind == "answer" or (self.kind == "ran" and self.report is not None
                                         and self.report.status == "completed")


@dataclass(frozen=True)
class PlanSetting:
    """What the flow needs from outside; tests replace any of it."""

    data_dir: Path
    environ: Mapping[str, str]
    load_config: Callable[[], LoadedConfig]
    ttl_s: int
    confirm_rejection: bool = True
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    # A2: reads the local list allows by rule run without the box; False (`HARNESS_AUTO_READ
    # =off`) asks the box for every plan, as before A2.
    auto_read: bool = True
    # A3: the provider the results go back to, in a loop (`/agent`); None: they are only
    # shown (`/plan`). It only words the box and the report: the loop sends them itself.
    loop_to: str | None = None
    # A3: told (k, n) in the conversation's thread just before step k of n is called; the
    # progress of a loop for the side panel. It only observes.
    progress: Callable[[int, int], None] | None = None
    # A3-12 (owner decision of 2026-11-28): where reads by rule also need every argument
    # bounded (`config.free_argument`), in the harness's words: inside `/agent`, or in a
    # session whose conversation already holds tool results (A3-13). None: `/plan` as in A2.
    bounded_only: str | None = None
    # workspace-tools B2-12: inside `/agent`, with a provider whose content is not
    # synthetic, why a plan's results must not be sent (`/workspace send off` for the work
    # folder whose text they hold), or None. Asked before the turn is composed; a
    # reason stops the loop and nothing is sent. None: nothing is withheld.
    withhold: Callable[[PlanReport], str | None] | None = None
    # workspace-tools B2-12 (owner decision of 2026-11-28, like OpenCode): the servers whose
    # results go back inside `/agent` without the loop's send box (A3-14): the work folder's
    # own reads. A turn whose plan has any step of another server still asks the box.
    unboxed_servers: frozenset[str] = frozenset()
    # workspace-write D6, agent-by-default D3: what applies a plan of writes of the work
    # folder, one box per file (`write_flow.run_write_plan`, bound by the conversation to its
    # folder). None: a plan of writes writes nothing. Given only to the agent (a plain
    # message, `/agent`), never to `/plan` (plan mode, agent-by-default D2).
    run_writes: Callable[..., Awaitable[PlanOutcome]] | None = None
    # agent-by-default D2: `/plan` as plan mode: the loop's first turn says it investigates
    # and writes nothing. It only words the question; `run_writes` None is what writes nothing.
    plan_mode: bool = False
    # agent-by-default D5 (independent review of #60, ALTA-1): the loop's memory of the
    # changes the person rejected, by their effect (`write_flow.WriteGuard`); None outside a
    # loop. The writer consults it after preparing a change and before opening its box.
    write_guard: object | None = None
    # loop-prompt-economy D6: the output style `explain` shows a file change's box with every
    # technical field on its own line. Display only: the box's content and hash never change.
    explain: bool = False
    # loop-prompt-economy, review of #62 finding 3: whether the output style shows each send
    # of `/agent` whole (`explain`), and whether the provider is outside this machine. With
    # both, a turn whose results need the send box is shown whole in every style: a style
    # never reduces what a consent covers. Display and wording only.
    sends_whole: bool = True
    outside: bool = False
    # code-run D11: the loop's runs (`run_step.RunGuard`: its budget of `MAX_RUNS_PER_LOOP` and
    # the commands the person rejected); None outside a loop.
    run_guard: object | None = None
    # permission-modes: the person's mode (`workspace.permission.MODES`), handed to the
    # writers of the agent's plans only; `ask` keeps a box for every change and command.
    permission: str = "ask"
    # rules-once-per-conversation: the conversation's memory of the rules each chat thread
    # holds (`rules_memory.RulesMemory`); None: every question sends them whole, as before.
    rules_memory: object | None = None


def results_shown_whole(setting: PlanSetting, servers) -> bool:
    """Whether the turn that sends these servers' results back is shown whole before it goes
    (finding 3, rule a): in a style that shows every send whole, or when the results are of a
    server that the send box covers (any but the work folder's) and the provider is outside
    this machine. Otherwise the turn is one line (rule b)."""
    servers = set(servers)
    return setting.sends_whole or (setting.outside and (
        not servers or any(server not in setting.unboxed_servers for server in servers)))


LOOP_SHOWN_WHOLE = "the exact text is shown before it goes"
LOOP_SHOWN_LINE = ("that turn is one line here when it goes; /detail N shows its exact text "
                   "once the loop ends")


def loop_shown(setting: PlanSetting, servers) -> str:
    """What the screen does with the turn that carries these results, in true words."""
    return LOOP_SHOWN_WHOLE if results_shown_whole(setting, servers) else LOOP_SHOWN_LINE


AUTO_READ_ENV = "HARNESS_AUTO_READ"


def auto_read_setting(environ: Mapping[str, str]) -> bool:
    """`HARNESS_AUTO_READ`: `on` (the default, also when unset, empty or blank) lets the
    reads the local list marks `auto_read` run by rule; `off` asks the box for every plan, for
    this whole run of the harness. Anything else (`On`, `0`, `no`) is refused before anything
    is sent."""
    raw = (environ.get(AUTO_READ_ENV) or "").strip()
    if not raw:  # unset, empty or blank: the default, said so (review of fa6b6d1, finding 8)
        return True
    if raw not in ("on", "off"):
        raise UsageError(f"{AUTO_READ_ENV} must be on or off; nothing was sent")
    return raw == "on"


BOX_OPTION = "--box"


def box_option(words: tuple[str, ...]) -> tuple[bool, tuple[str, ...]]:
    """`/plan --box QUESTION` (A2-4): whether the first word asks the box for every plan of
    this one question, and the words of the question. `--box` alone is no question."""
    if words and words[0] == BOX_OPTION:
        if len(words) == 1:
            raise UsageError(f"{BOX_OPTION} needs a question after it; nothing was sent")
        return True, words[1:]
    return False, words


async def run_plan(request: PlanRequest, *, service: SessionService, conn, view: PlanView,
                   terminal: Terminal, setting: PlanSetting) -> PlanOutcome:
    """The whole of one `/plan` (see the module docstring)."""
    config = setting.load_config()
    catalogue = build_catalogue(config, writes=setting.run_writes is not None)
    nonce = new_nonce()
    instructions = plan_instructions(nonce, catalogue)
    left_out = (f"; {catalogue.write_tools} write tool(s) left out" if catalogue.write_tools
                else "")
    offered = (f" and {catalogue.offered_writes} write tool(s) of the work folder (one box "
               "per file)" if catalogue.offered_writes else "")
    view.say(f"plan: catalogue of {len(catalogue.lines) - catalogue.offered_writes} read "
             f"tool(s) from {catalogue.servers} server(s){offered}{left_out}")
    view.detail("plan: the harness's instructions, sent before the question (the memory "
                "block, if any, and the question follow; /context shows them)",
                f"instructions: {len(instructions)} characters, with the rules and the "
                "catalogue", instructions, kind=INSTRUCTIONS)
    async with view.waiting():
        response = await service.ask_plan(
            request.session_id, request.provider, request.question, instructions,
            request.context, attachment=request.attachment,
            stored_text=f"{PLAN_COMMAND} {request.question}", recall=request.recall,
        )
    for warning in response.warnings:
        view.say(f"warning: {warning}")
    reading = read_plan_reply(response, nonce=nonce, config=config)
    if response.status is RequestStatus.COMPLETED and response.text is not None:
        show_reply(view, response.text, reading)
    else:
        detail = safe_line(response.detail or "").text
        view.say(f"error: request {response.request_id} ended as {response.status}: {detail}")
    if isinstance(reading, NoPlan):
        view.say("plan: the reply holds no plan; it is the answer, and nothing was run")
        return PlanOutcome("answer")
    if isinstance(reading, Refusal):
        step = f" (step {reading.step})" if reading.step else ""
        view.say(f"warning: plan refused: {reading.reason}{step}: {reading.detail}; nothing "
                 "was run, and nothing is asked again")
        return PlanOutcome("refused")
    return await approve_and_run(reading, request, response.request_id, config, conn, view,
                                 terminal, setting)


SUMMARY_MAX_CHARS = 160  # of the steps in a folded plan's one-line summary
ARG_SHOWN_CHARS = 60  # of the one argument each step shows there


def _shown_path(step) -> str:
    """The `path` of a step when the work folder's path grammar restricts it, else nothing.

    The summary is a harness line: it holds only words the harness chose and identifiers it
    validated (review of #62, finding 2). The server and the tool are names of the local list
    (a valid plan names only listed ones); a model's free text, such as `echo_env`'s `name`,
    could read as a harness statement and is never put there. A path that matches the
    folder's grammar (letters, digits, `.`, `_`, `-` and `/`, no space) cannot."""
    from harness.workspace.server import PATH_MAX_CHARS, PATH_PATTERN  # no import cycle

    value = step.arguments.get("path")
    if isinstance(value, str) and len(value) <= min(PATH_MAX_CHARS, ARG_SHOWN_CHARS) and \
            re.fullmatch(PATH_PATTERN, value):
        return value
    return ""


def plan_summary(plan: Plan) -> str:
    """The steps of a validated plan in one harness line (loop-prompt-economy D4): each
    `server.tool`, in order, with its `path` only where the path grammar restricts it, bounded.
    Every other argument is the model's text and stays in the plan, shown as foreign text."""
    parts = []
    for step in plan.steps:
        argument = _shown_path(step)
        parts.append(f"{step.server}.{step.tool}" + (f" {argument}" if argument else ""))
    text = safe_line("; ".join(parts)).text
    return text if len(text) <= SUMMARY_MAX_CHARS else text[:SUMMARY_MAX_CHARS - 1] + "…"


def show_reply(view: PlanView, text: str, reading: object) -> None:
    """A reply of `/plan` or `/agent`: folded under `plan: N step(s)` and its summary when it
    holds a valid plan (whose steps the approval or the `running plan:` lines show again,
    canonical), whole otherwise: an answer, or a refused plan the person must be able to
    read (loop-prompt-economy D4)."""
    if isinstance(reading, Plan):
        count = len(reading.steps)
        view.detail(None, f"plan: {count} step{'s' if count != 1 else ''}", text, kind=PLAN,
                    excerpt=plan_summary(reading), markdown=True)
        return
    view.reply(text)


RULE_HEADER = ("running plan: {plan_id}, {steps} step(s), every one a read your local MCP list "
               "allows by rule (auto_read){bounded}; no approval is asked (--box, or "
               "HARNESS_AUTO_READ=off, asks for every plan). Ctrl+C stops it")
BOUNDED_RULE = " and whose every argument is bounded (an enum, a number, a yes/no or a pattern)"


def free_text_reason(plan: Plan, where: str) -> str | None:
    """Why a plan of reads by rule goes to the box all the same (A3-12), or None."""
    step = plan.first_free
    if step is None:
        return None
    position = plan.steps.index(step) + 1
    return (f"step {position} ({step.server}.{step.tool}) takes free text in argument "
            f"{step.free_argument}; {where}, a read runs by rule only when every argument is "
            "bounded, so this whole plan asks you")


async def approve_and_run(plan: Plan, request: PlanRequest, request_id: UUID,
                          config: LoadedConfig, conn, view: PlanView, terminal: Terminal,
                          setting: PlanSetting) -> PlanOutcome:
    """Approve one validated plan (by the rule, or by the person in the box) and run it."""
    if plan.writes:
        # workspace-write D6, agent-by-default D3: never the rule, never `execute_plan`; one
        # box per file, and only where the writer was given (the agent with a work folder).
        if setting.run_writes is None:
            view.say("warning: plan refused: writes_not_offered: a plan of writes runs only "
                     "from the agent (a plain message or /agent) with a work folder, one box "
                     "per file; here nothing was written")
            return PlanOutcome("refused")
        return await setting.run_writes(plan, request, request_id, config, conn, view,
                                        terminal, setting)
    plan_id = new_plan_id()
    deadline = deadline_s(plan, config)
    proposal = plan_proposal(plan, session_id=request.session_id, request_id=request_id,
                             plan_id=plan_id)
    approval_hash = proposal.sha256
    expires = record_plan(conn, plan_id=plan_id, session_id=request.session_id,
                          request_id=request_id, plan=plan, approval_hash=approval_hash,
                          deadline=deadline, now=setting.clock(), ttl_s=setting.ttl_s)
    by_rule = setting.auto_read and plan.by_rule
    why = (free_text_reason(plan, setting.bounded_only)
           if by_rule and setting.bounded_only is not None else None)
    if why is not None:
        by_rule = False  # the box's header says why (its `why:` line)
    if by_rule:
        # Every step was `auto_read` when the plan was read; the executor checks it again
        # against the list as it is when it runs (A2).
        if record_rule(conn, plan_id=plan_id, plan=plan, now=setting.clock()) != "granted":
            # Its row was no longer pending: nothing is run on a rule that did not hold.
            view.say(Outcome(f"plan: {plan_id} could not be approved by rule; nothing was run",
                             NOT_DONE))
            return PlanOutcome("not_approved")
        bounded = BOUNDED_RULE if setting.bounded_only is not None else ""
        view.result(RULE_HEADER.format(plan_id=plan_id, steps=len(plan.steps), bounded=bounded),
                    proposal.content)
        return await _run(plan, plan_id, request, request_id, approval_hash, deadline, view,
                          setting)
    results = (RESULTS_SHOWN_ONLY if setting.loop_to is None else
               f"sent back to {setting.loop_to} as data in the next turn of this /agent loop; "
               + loop_shown(setting, {step.server for step in plan.steps}))
    header = approval_header(proposal, plan, approval_hash, expires, deadline, results, why)
    # The box shows the very content that was hashed, line by line (D7).
    shown = view.approval(header, proposal.content.split("\n"))
    if terminal.is_interactive():
        verdict = decide(terminal, shown, approval_hash,
                         confirm_rejection=setting.confirm_rejection,
                         button_question=BUTTON_QUESTION)
    else:
        verdict = Verdict("undecided")
    interrupted = withdraw_pending_interrupt()
    if interrupted:
        verdict = Verdict("undecided")  # whatever was typed after the Ctrl+C grants nothing
    state = record_verdict(conn, plan_id=plan_id, verdict=verdict,
                           identity=terminal.identity(), now=setting.clock())
    if interrupted:
        view.say(Outcome(f"interrupted: plan {plan_id} was not approved; nothing was run, and "
                         "this approval cannot be used again", NOT_DONE))
        return PlanOutcome("interrupted")
    if state != "granted":
        view.say(Outcome({
            "rejected": f"plan: {plan_id} was rejected; nothing was run",
            "expired": f"plan: {plan_id}: the approval expired before the answer; nothing "
                       "was run. Ask /plan again for a new one",
            "undecided": f"plan: {plan_id} was not approved; nothing was run, and this "
                         "approval cannot be used again",
        }[state], NOT_DONE))
        return PlanOutcome("not_approved")
    # "starting", never "running": what became of the plan is its outcome line, after the
    # steps (outcome-always-visible).
    view.say(f"plan: {plan_id} approved; starting {len(plan.steps)} step(s) in order, "
             f"{deadline} s at most (Ctrl+C stops it)")
    return await _run(plan, plan_id, request, request_id, approval_hash, deadline, view,
                      setting)


async def _run(plan: Plan, plan_id: str, request: PlanRequest, request_id: UUID,
               approval_hash: str, deadline: int, view: PlanView,
               setting: PlanSetting) -> PlanOutcome:
    approved = ApprovedPlan(plan, plan_id, request.session_id, request_id, approval_hash)
    on_step = None
    if setting.progress is not None:
        here, progress = asyncio.get_running_loop(), setting.progress

        def on_step(position: int, total: int) -> None:  # in the worker thread
            here.call_soon_threadsafe(progress, position, total)

    report = await run_in_thread(functools.partial(
        execute_plan, setting.data_dir, approved, setting.load_config, setting.environ,
        clock=setting.clock, on_step=on_step,
    ))
    show_report(view, report, len(plan.steps), deadline, loop_to=setting.loop_to,
                loop_shown=loop_shown(setting, {step.server for step in plan.steps}))
    return PlanOutcome("ran", report)


def withdraw_pending_interrupt() -> bool:
    """True if this task was cancelled while the code prompt blocked it (Ctrl+C under
    `asyncio.run` only marks the task: `input()` keeps waiting). The cancellation is withdrawn
    so that the caller's cleanup (closing the provider) is not cut by it on its first await;
    the interruption is reported by the outcome instead."""
    task = asyncio.current_task()
    if task is None or not task.cancelling():
        return False
    while task.cancelling():
        task.uncancel()  # at zero this also clears the pending CancelledError (3.13+)
    return True


async def run_in_thread(execute: Callable[..., PlanReport]) -> PlanReport:
    """Run the plan in a worker thread (the MCP client runs its own event loop) and turn a
    cancellation of this task (Ctrl+C) into a stop of the plan: the step in course and its
    process tree end, the following ones are not called, and the report still comes back."""
    from harness.mcp.client import StopSignal

    stop = StopSignal()
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(None, functools.partial(execute, stop=stop))
    while True:
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            stop.set("interrupted")
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()  # the interruption is reported by the plan itself


def step_header(result: StepResult, total: int) -> str:
    where = f"step {result.position} of {total} ({result.step_id}): {result.server}.{result.tool}"
    if result.status == "completed":
        return (f"{where} completed in {result.duration_ms} ms, {result.result_bytes} bytes, "
                f"{result.redactions} credential(s) redacted")
    if result.status == "not_run":
        return f"{where} not run: {result.detail}"
    word = "interrupted" if result.status == "interrupted" else "error"
    return f"{word}: {where} {result.status}: {result.detail}"


def show_report(view: PlanView, report: PlanReport, total: int, deadline: int, *,
                loop_to: str | None = None, loop_shown: str = LOOP_SHOWN_WHOLE) -> None:
    for result in report.steps:
        header = step_header(result, total)
        if result.text and result.status != "completed":
            # A step that failed: its text says why (a refusal, an error), so it is shown
            # whole in every output style (loop-prompt-economy D6).
            view.result(header, result.text)
        elif result.text:
            lines = result.text.count("\n") + 1
            view.say(header)  # the step's own line, in every style
            view.detail(None, f"result of step {result.position}: {lines} line(s)",
                        result.text, kind=RESULT)
        else:
            view.say(header)
        if result.cut:
            view.say(f"[the plan's results passed {SHOWN_MAX_BYTES} bytes; the rest is not "
                     "shown]")
    view.say(report_line(report, total, deadline, loop_to=loop_to, loop_shown=loop_shown))


def report_line(report: PlanReport, total: int, deadline: int, *, loop_to: str | None = None,
                loop_shown: str = LOOP_SHOWN_WHOLE) -> Outcome:
    """What became of an approved plan, after its steps (outcome-always-visible): completed
    is done; stopped, out of time, not run or failed is not done, and the line says where."""
    where = f"plan {report.plan_id}"
    run = sum(r.status != "not_run" for r in report.steps)
    if report.status == "completed" and loop_to is not None:
        return Outcome(f"plan: {report.plan_id} completed: {run} of {total} step(s); the "
                       f"results go back to {loop_to} in the next turn; {loop_shown}", DONE)
    if report.status == "completed":
        return Outcome(f"plan: {report.plan_id} completed: {run} of {total} step(s); the "
                       "results are only on this screen, nothing was sent to the provider",
                       DONE)
    if report.status == "interrupted":
        return Outcome(f"interrupted: {where} stopped at step {report.stopped_at} of {total}; "
                       "the steps after it were not called, and it is never run again with "
                       "this approval", NOT_DONE)
    if report.status == "timeout":
        return Outcome(f"error: {where} ran out of its {deadline} s deadline at step "
                       f"{report.stopped_at} of {total}; the steps after it were not called",
                       NOT_DONE)
    if report.status == "not_run":
        return Outcome(f"error: {where} was not run: {report.detail}", NOT_DONE)
    stopped = f" at step {report.stopped_at} of {total}" if report.stopped_at else ""
    return Outcome(f"error: {where} failed{stopped}: {report.detail or report.error_code}; the "
                   "steps after it were not called, and nothing is retried", NOT_DONE)
