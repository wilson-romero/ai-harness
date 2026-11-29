"""A run as a step of the agent loop: the seam between the loop and `run_flow` (code-run D11).

The loop knows three kinds of step: a read (by rule, no box), a write (its diff in a box) and,
with this module, a run (its exact words in a box). A run step is never `auto_read` and never
goes through the gateway: the loop hands its arguments to `run_step`, which asks the person
exactly as `/run` does (the same `run_flow.run_command`, the same box, the same rows), and
returns the text that goes back to the provider as that step's result.

What this seam decides, so that the loop does not have to:

- plan mode runs nothing (`plan_mode`, no box);
- a loop runs at most `MAX_RUNS_PER_LOOP` commands (`run_limit`, no box), one at a time;
- the result sent back is the redacted, capped output (`run.render`), and only while sending
  is on for the folder: under `/workspace send off` the person still sees the output and the
  provider gets `session.SEND_OFF` instead;
- the box says the command is the model's proposal, and where its output will go.

Not wired into `loop_flow` in this cut: the loop and the catalogue are being changed by
`agent-by-default` (a plain message becomes the loop that may propose writes). Once that is
merged, the wiring is: `RUN_ENTRY` in the loop's view of the `workspace` server, and a step
`workspace.run` of an approved turn handed to `run_step` (task 6.2 of `code-run`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.mcp.config import ToolEntry
from harness.workspace import run, run_flow
from harness.workspace.paths import Root
from harness.workspace.server import PATH_PATTERN, PATH_MAX_CHARS, Folder
from harness.workspace.session import SEND_OFF
from harness.workspace.write_flow import Asker

MAX_RUNS_PER_LOOP = 5
ARGV_STEP_MAX_ITEMS = 32
ARG_STEP_MAX_CHARS = 256

RUN_ENTRY = ToolEntry.model_validate({
    "operation": "write",
    "description": "run ONE program in the work folder (argv: program and words; no shell, "
                   "no pipes); the person approves it",
    "arguments": {
        "argv": {"type": "lines", "min_items": 1, "max_items": ARGV_STEP_MAX_ITEMS,
                 "max_length": ARG_STEP_MAX_CHARS, "required": True},
        "cwd": {"type": "string", "max_length": PATH_MAX_CHARS, "pattern": PATH_PATTERN,
                "required": False},
        "timeout_s": {"type": "integer", "minimum": 1, "maximum": run.TIMEOUT_MAX_S},
    },
})


@dataclass
class RunBudget:
    """How many commands one loop may still run."""

    limit: int = MAX_RUNS_PER_LOOP
    used: int = 0

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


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
    budget: RunBudget = field(default_factory=RunBudget)
    busy: bool = False
    recheck: Callable[[Root], Root] | None = None
    runner: run_flow.Runner = run.run_bounded


@dataclass(frozen=True)
class StepRun:
    outcome: run_flow.RunOutcome
    result_text: str  # what goes back to the provider as this step's result


def _request(arguments: Mapping[str, Any], *, plan_id: str, position: int,
             sending: bool, provider: str) -> run_flow.RunRequest:
    argv = arguments.get("argv")
    if not isinstance(argv, list):
        argv = ["\x00"]  # refused as invalid text, with its row: never split a string
    timeout_s = arguments.get("timeout_s", run.TIMEOUT_DEFAULT_S)
    return run_flow.RunRequest(
        tuple(argv), cwd=arguments.get("cwd"),
        timeout_s=timeout_s if isinstance(timeout_s, int) else -1, source="model",
        source_label=f"the model's plan {plan_id}, step {position} (a proposal: you decide)",
        output_to=(f"goes back to {provider} as data" if sending
                   else "shown here only: /workspace send off holds it back"))


async def run_step(arguments: Mapping[str, Any], *, plan_id: str, position: int,
                   context: StepContext) -> StepRun:
    """One run step of an approved turn: its box, its run, its rows, its result text."""
    sending = context.sending()
    request = _request(arguments, plan_id=plan_id, position=position, sending=sending,
                       provider=context.provider)
    if not context.plan_mode and not context.budget.take():
        outcome = run_flow.refuse_run(
            context.conn, context.key, request, session_id=context.session_id,
            code="run_limit", detail=f"this loop already ran {context.budget.limit} commands")
        return StepRun(outcome, _result(outcome, sending))
    outcome = await run_flow.run_command(
        context.conn, request, key=context.key, data_dir=context.data_dir,
        session_id=context.session_id, folder=context.folder, environ=context.environ,
        asker=context.asker, busy=context.busy, plan_mode=context.plan_mode,
        recheck=context.recheck, runner=context.runner)
    return StepRun(outcome, _result(outcome, sending))


def _result(outcome: run_flow.RunOutcome, sending: bool) -> str:
    """The step's result for the provider: the harness's line, then the output's lines (each
    after `| `), or why there is none. Never the person's decision as anything but a word."""
    if outcome.status == "completed":
        head = f"run: {outcome.detail}"
        if not sending:
            return f"{head}\n{SEND_OFF} (/workspace send on turns it back on)"
        return f"{head}\n{outcome.shown.text}" if outcome.shown is not None else head
    if outcome.status == "not_approved":
        return f"not run: the person did not approve it ({outcome.code})"
    if outcome.status == "uncertain":
        return f"uncertain: {outcome.detail}"
    return f"refused: {outcome.code}: {outcome.detail}"
