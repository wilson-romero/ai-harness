"""A run as a step of the agent loop: the seam between the loop and `run_flow` (code-run D11).

The agent knows three kinds of step: a read (by rule, no box), a write (its diff in a box) and
a run (its exact words in a box). A run step is never `auto_read` and never goes through the
gateway (the policy denies it as a write): the loop hands the plan to the writer it was given
(`PlanSetting.run_writes`), which sends a plan of one run here (`run_plan`). `run_step` asks the
person exactly as `/run` does (the same `run_flow.run_command`, the same box, the same rows,
linked to the loop's plan and step), and returns what goes back to the provider.

What this seam decides, so that the loop does not have to:

- plan mode runs nothing (`plan_mode`, no box): its view has no `run` and it has no writer,
  and this layer refuses too;
- a loop runs at most `MAX_RUNS_PER_LOOP` commands (`run_limit`, no box), one per plan;
- a command the person rejected in this loop (the same real program, words and working
  directory) is never asked again: `already_rejected`, no box, and the loop stops;
- a command that names a file the harness never reads (`.env`, keys, `.git/...`) is refused
  before any box (`denied_name_in_argv`, in `run_flow`; independent review of #63, ALTA-1);
- the result sent back is the harness's line and the redacted, capped output (`run.render`),
  and only while sending is on for the folder: under `/workspace send off` the person still
  sees the output and the provider gets `session.SEND_OFF` instead;
- output that looks like it holds a credential (a known form, an assignment to a name that
  says password, secret, token or key, an `Authorization` header, a long base64 block) is
  withheld whole: the provider gets the exit code and the duration, the person sees the
  output here. Best-effort, as every redaction: a credential of no known shape passes;
- the box says the command is the model's proposal, where its output will go, and that a
  command can read what the harness itself never reads.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from harness.mcp.audit import PlanLink
from harness.text.redaction import secret_kinds
from harness.text.safe_text import terminal_safe
from harness.workspace import run, run_flow
from harness.workspace.paths import Root
from harness.workspace.server import (
    RUN_ARG_MAX_CHARS,
    RUN_ARGV_MAX_ITEMS,
    RUN_ENTRY,
    RUN_TIMEOUT_MAX_S,
    Folder,
)
from harness.workspace.session import SEND_OFF
from harness.workspace.write_flow import MAX_RUNS_PER_LOOP, Asker, RunGuard

ARGV_STEP_MAX_ITEMS = RUN_ARGV_MAX_ITEMS
ARG_STEP_MAX_CHARS = RUN_ARG_MAX_CHARS
assert RUN_TIMEOUT_MAX_S == run.TIMEOUT_MAX_S
__all__ = ["RUN_ENTRY", "MAX_RUNS_PER_LOOP", "RunGuard", "StepContext", "run_step", "run_plan"]


# The name the earlier seam used; one budget per loop either way.
RunBudget = RunGuard


@dataclass(frozen=True)
class StepContext:
    conn: Any
    key: bytes
    data_dir: Path
    session_id: Any
    folder: Folder | None
    environ: Mapping[str, str]  # the conversation's environment at start
    asker: Asker
    provider: str  # its name, as shown
    sending: Callable[[], bool]  # `/workspace send` for this folder and provider, now
    plan_mode: bool = False
    budget: RunGuard = field(default_factory=RunGuard)
    busy: bool = False
    recheck: Callable[[Root], Root] | None = None
    runner: run_flow.Runner = run.run_bounded
    link: PlanLink | None = None


@dataclass(frozen=True)
class StepRun:
    outcome: run_flow.RunOutcome
    result_text: str  # what goes back to the provider as this step's result (one text)
    summary: str  # the harness's line of it
    output: str  # its output as it goes back (foreign text), or the withheld marker


def _request(arguments: Mapping[str, Any], *, plan_id: str, position: int,
             sending: bool, provider: str, link: PlanLink | None) -> run_flow.RunRequest:
    argv = arguments.get("argv")
    if not isinstance(argv, (list, tuple)):
        argv = ["\x00"]  # refused as invalid text, with its row: never split a string
    timeout_s = arguments.get("timeout", arguments.get("timeout_s", run.TIMEOUT_DEFAULT_S))
    return run_flow.RunRequest(
        tuple(argv), cwd=arguments.get("cwd"),
        timeout_s=timeout_s if isinstance(timeout_s, int) else -1, source="model",
        source_label=f"the model's plan {plan_id}, step {position} (a proposal: you decide)",
        output_to=(f"its output is sent to {provider} as data in the next turn of this loop"
                   if sending else "its output is shown here only: /workspace send off holds "
                                   f"it back from {provider}")
        + f"; {run_flow.READS_ANYTHING}",  # what a command can read, sent or not (ALTA-1 c)
        link=link)


async def run_step(arguments: Mapping[str, Any], *, plan_id: str, position: int,
                   context: StepContext) -> StepRun:
    """One run step of an approved turn: its box, its run, its rows, its result text."""
    sending = context.sending()
    request = _request(arguments, plan_id=plan_id, position=position, sending=sending,
                       provider=context.provider, link=context.link)
    # Plan mode is refused by `run_command` itself (`plan_mode`, its row, no box); it takes
    # nothing of the budget.
    if not context.plan_mode and not context.budget.take():
        outcome = run_flow.refuse_run(
            context.conn, context.key, request, session_id=context.session_id,
            code="run_limit", detail=f"this loop already ran {context.budget.limit} commands")
        return _step(outcome, sending)
    outcome = await run_flow.run_command(
        context.conn, request, key=context.key, data_dir=context.data_dir,
        session_id=context.session_id, folder=context.folder, environ=context.environ,
        asker=context.asker, busy=context.busy, plan_mode=context.plan_mode,
        recheck=context.recheck, runner=context.runner, guard=context.budget)
    return _step(outcome, sending)


# ALTA-1 b: what makes an output look like it holds a credential. The names: a word of an
# assignment's name (split at `_`, `-`, `.` and camel case) is one of these.
_SECRET_WORDS = frozenset({"password", "passwd", "passphrase", "pass", "secret", "secrets",
                           "token", "tokens", "apikey", "credential", "credentials", "auth",
                           "authorization", "bearer"})
_ASSIGNMENT = re.compile(r"([A-Za-z][A-Za-z0-9_.-]*)[\"']?\s*[:=]\s*\S")
_CAMEL = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")
_BEARER = re.compile(r"\b(?:Bearer|Basic|Token)\s+[A-Za-z0-9._~+/=-]{8,}")
_BASE64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


def _secret_name(name: str) -> bool:
    words = [w.casefold() for part in re.split(r"[_.-]+", name) for w in _CAMEL.findall(part)]
    if any(word in _SECRET_WORDS for word in words):
        return True
    # `AWS_ACCESS_KEY`, `STRIPE_KEY`, `apiKey`: a key with a name in front; `key:` alone is
    # too common (a sort key, a dictionary) to say anything.
    return len(words) > 1 and words[-1] in {"key", "keys"}


def _base64_block(line: str) -> bool:
    """A run of at least 40 base64 characters with capitals, small letters and digits, and few
    slashes: a key's body has one in some sixty characters, a path one in a few."""
    return any(re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and re.search(r"[0-9]", run)
               and run.count("/") * 12 <= len(run) for run in _BASE64.findall(line))


def credential_lines(text: str) -> int:
    """How many lines of an output look like they hold a credential: a known form (already a
    `[REDACTED:...]` marker, or found again here), an assignment to a secret-looking name, an
    `Authorization`-style value, or a long base64 block. Best-effort, and on purpose wider
    than `redaction` (whose generic heuristics would flag prose): what matches is withheld
    from the provider, never masked in part."""
    count = 0
    for line in text.split("\n"):
        if ("[REDACTED:" in line or secret_kinds(line) or _BEARER.search(line)
                or any(_secret_name(m.group(1)) for m in _ASSIGNMENT.finditer(line))
                or _base64_block(line)):
            count += 1
    return count


def withheld_marker(lines: int) -> str:
    return (f"output withheld: it looked like it contains credentials ({lines} "
            f"line{'' if lines == 1 else 's'}); the person saw it here")


def _step(outcome: run_flow.RunOutcome, sending: bool) -> StepRun:
    summary = _summary(outcome)
    output = ""
    if outcome.status == "completed":
        if not sending:
            output = f"{SEND_OFF} (/workspace send on turns it back on)"
        elif outcome.shown is not None:
            found = credential_lines(outcome.shown.text)
            output = withheld_marker(found) if found else outcome.shown.text
    text = f"{summary}\n{output}" if output else summary
    return StepRun(outcome, text, summary, output)


def _summary(outcome: run_flow.RunOutcome) -> str:
    """The step's harness line for the provider: what ran and how it ended, never the
    person's decision as anything but a word."""
    if outcome.status == "completed":
        return f"run: {outcome.detail}"
    if outcome.status == "not_approved":
        if outcome.code == run_flow.ALREADY_REJECTED:
            return "not run: the person rejected this same command in this loop"
        if outcome.code == "rejected":
            return "not run: the person rejected it in its box"
        return f"not run: the person did not approve it ({outcome.code})"
    if outcome.status == "uncertain":
        return f"uncertain: {outcome.detail}"
    return f"refused: {outcome.code}: {outcome.detail}"


# -- a plan of one run, for the loop (`PlanSetting.run_writes`) ---------------------------------


async def run_plan(plan, request, request_id: UUID, config, conn, view, terminal, setting, *,
                   context: Callable[..., StepContext]):
    """The loop's plan of one command (code-run D11): its row, its box, its run, and its
    report, shaped as a write plan's so that the loop counts rejections the same way
    (`error_code` `rejected`, `already_rejected`, or an unanswered box that stops it).
    `context(asker=, link=, plan_mode=, budget=)` binds the conversation's folder to it."""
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
    from harness.workspace.write_flow import _plan_started, finish_plan

    assert plan.runs and len(plan.steps) == 1  # `mixed_plan` holds every other shape
    step = plan.steps[0]
    plan_id = new_plan_id()
    proposal = plan_proposal(plan, session_id=request.session_id, request_id=request_id,
                             plan_id=plan_id)
    record_plan(conn, plan_id=plan_id, session_id=request.session_id, request_id=request_id,
                plan=plan, approval_hash=proposal.sha256, deadline=deadline_s(plan, config),
                now=setting.clock(), ttl_s=setting.ttl_s)
    _plan_started(conn, plan_id, setting.clock())
    view.say(f"plan: {plan_id}: one command; it is shown with its exact words and asked in "
             "its own box, like /run")
    cut: list[bool] = []

    def interrupted() -> bool:  # a Ctrl+C at the box stops the loop too
        hit = withdraw_pending_interrupt()
        if hit:
            cut.append(True)
        return hit

    asker = Asker(terminal=terminal, show=view.approval, say=view.say, ttl_s=setting.ttl_s,
                  clock=setting.clock, confirm_rejection=setting.confirm_rejection,
                  interrupted=interrupted)
    ctx = context(asker=asker, link=PlanLink(plan_id, 1), plan_mode=setting.plan_mode,
                  budget=setting.run_guard if setting.run_guard is not None else RunGuard())
    if entry_sha256(setting.load_config(), step.server, step.tool) != step.entry_sha256:
        outcome = run_flow.refuse_run(
            conn, ctx.key, run_flow.RunRequest(tuple(step.arguments.get("argv") or ()),
                                               source="model", link=ctx.link),
            session_id=request.session_id, code="workspace_changed",
            detail="the work folder or its tools changed since the plan was read")
        ran = _step(outcome, ctx.sending())
    else:
        ran = await run_step(step.arguments, plan_id=plan_id, position=1, context=ctx)
    outcome = ran.outcome
    view.say(run_flow.outcome_line(outcome))
    if outcome.shown is not None:
        view.result(f"step 1 of 1 ({step.id}): workspace.run output (foreign text)",
                    outcome.shown.text)
    if outcome.status == "completed":
        status, error = "completed", None
    elif outcome.status == "not_approved":
        status, error = "denied", outcome.code
    else:
        status, error = "failed", outcome.code
    result = StepResult(1, step.id, step.server, step.tool, status, error_code=error,
                        detail=ran.summary, text=ran.output, call_id=outcome.call_id,
                        result_bytes=len(ran.output.encode("utf-8")),
                        redactions=outcome.shown.redactions if outcome.shown else 0)
    plan_status, plan_error = ("completed", None) if status == "completed" else (
        "failed", "rejected" if error == run_flow.ALREADY_REJECTED else (
            error if status == "denied" else "tool_error"))
    if cut or outcome.code == "interrupted":
        plan_status, plan_error = "interrupted", "interrupted"
    finish_plan(conn, plan_id, setting.clock(), plan_status,
                None if plan_status == "completed" else 1, plan_error, say=view.say)
    if plan_status == "interrupted" or setting.loop_to is None:
        sent = "nothing more is sent"
    elif not ctx.sending() and setting.outside:
        # BAJA-1: the loop stops before composing its next turn (B2-12), so nothing goes back.
        sent = (f"nothing of it is sent: /workspace send off holds it back from "
                f"{setting.loop_to}, and the loop stops before its next turn")
    else:
        sent = f"how it ended goes back to {setting.loop_to} in the next turn"
    view.say(f"plan: {plan_id}: {terminal_safe(ran.summary)[:200]}; {sent}")
    return PlanOutcome("ran", PlanReport(plan_id, plan_status, (result,),
                                         None if plan_status == "completed" else 1, plan_error,
                                         "" if status == "completed" else ran.summary))
