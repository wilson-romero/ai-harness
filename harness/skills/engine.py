"""Running a skill inside a session (skill-engine D7-D14).

A run holds the session lock for the whole invocation of `run` or `resume`, and releases it on
finishing, on pausing for an approval and on any error. Inputs are never stored, only their
SHA-256 and size; step outputs are stored only when the session's provider is synthetic. A step
whose question may have reached the provider is never repeated without an explicit
`--retry-step`, and an effect runs only after its approval is consumed in the same transaction
that marks the step as applying.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import json
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid7

from harness.core.contracts import RequestStatus, Session
from harness.core.errors import HarnessError, InvalidIdentifier, InvalidInput, SessionBusy
from harness.core.service import SessionService, is_valid_unicode
from harness.memory.context import ProjectContext
from harness.providers.base import LLMProvider
from harness.skills.approvals import (
    MAX_CONTENT_BYTES,
    Proposal,
    Terminal,
    TtyTerminal,
    decide,
    normalise_content,
    render_for_terminal,
    valid_target,
)
from harness.skills.checks import check, parse_fields
from harness.skills.config import DEFAULT_APPROVAL_TTL_S
from harness.skills.definition import (
    ApprovalStep,
    LlmStep,
    Skill,
    ValidateStep,
    find_references,
    load_skill,
    validate_skill_name,
)
from harness.skills.effects import (
    Effect,
    EffectBusy,
    EffectContext,
    EffectRefused,
    default_effects,
)
from harness.skills.references import new_nonce, reference_key, render
from harness.storage import repositories as repo
from harness.storage.database import transaction
from harness.storage.locks import SessionLock

MAX_INPUT_BYTES = 64 * 1024
MAX_INPUTS_TOTAL_BYTES = 128 * 1024
MAX_PROMPT_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 128 * 1024
MAX_RUN_TIME_S = 1800
MAX_ATTEMPTS = 3
REDACTION_MARK = "[REDACTED:"
# With a provider whose outputs are not stored, how long an effect's busy exclusive section is
# retried in the same invocation before the approval is revoked (2026-11-25).
BUSY_RETRY_S = 30.0
BUSY_PAUSE_S = 0.2

OPEN_RUN_STATES = ("pending", "running", "awaiting_approval", "uncertain")
FINAL_RUN_STATES = ("completed", "failed", "cancelled")

ContextBuilder = Callable[[str], ProjectContext]


@dataclass(frozen=True)
class RunOutcome:
    run_id: str
    status: str
    output: str | None = None
    message: str | None = None
    applied: tuple[str, ...] = ()  # targets an effect wrote in this invocation


@dataclass
class _Run:
    """What one invocation knows about the run it is advancing."""

    run_id: str
    session: Session
    provider: LLMProvider
    skill: Skill
    inputs: Mapping[str, str]
    outputs: dict[str, str] = field(default_factory=dict)  # this invocation's step outputs
    started: float = 0.0
    applied: list[str] = field(default_factory=list)  # targets applied in this invocation
    source_checked: bool = False  # the early check of applied sources ran (2026-11-25)


@dataclass(frozen=True)
class _Proposed:
    """One `prepare`: the proposal (None, with `error`, if it cannot be approved), where it goes
    and what it came from."""

    proposal: Proposal | None
    effect_ref: str | None
    source: str
    error: str | None = None
    message: str | None = None  # why the effect refused, for the person
    redactions: int = 0


def utc_iso(moment: datetime) -> str:
    """Fixed-width UTC timestamps, so that SQLite compares them as text correctly."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def parse_run_id(raw: str) -> str:
    try:
        value = UUID(raw)
    except (ValueError, AttributeError, TypeError):
        raise InvalidIdentifier(f"{raw!r} is not a valid run identifier") from None
    if str(value) != raw.lower():
        raise InvalidIdentifier(f"{raw!r} is not a valid run identifier")
    return str(value)


def inputs_manifest(inputs: Mapping[str, str]) -> str:
    manifest = {
        name: {
            "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(),
            "bytes": len(value.encode("utf-8")),
        }
        for name, value in inputs.items()
    }
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"))


def _check_unicode(inputs: Mapping[str, str]) -> None:
    """Invalid bytes in argv arrive as lone surrogates: refused before anything (review 8.6)."""
    for name, value in inputs.items():
        if not (is_valid_unicode(name) and is_valid_unicode(value)):
            raise InvalidInput(f"input {name!r} is not valid Unicode text")


# Reserved keys of an effect's binding: the source key fixed when the run was created.
SOURCE_PARTITION = "source.partition"
SOURCE_SHA256 = "source.sha256"


def _bound_source(context: EffectContext) -> tuple[str, str] | None:
    partition = context.binding.get(SOURCE_PARTITION)
    digest = context.binding.get(SOURCE_SHA256)
    return (partition, digest) if partition and digest else None


def step_marker(skill: str, step: str, attempt: int) -> str:
    return f"[skill {skill}/{step} intento {attempt}]"


class _HeldLock:
    """The session lock held by the caller (a conversation): releasing it is the caller's job."""

    def release(self) -> None:
        pass


class SkillEngine:
    def __init__(
        self,
        conn: sqlite3.Connection,
        data_dir: Path,
        sessions: SessionService,
        skills_root: Path | None,
        *,
        default_timeout_s: float,
        effects: Mapping[str, Effect] | None = None,
        terminal: Terminal | None = None,
        clock: Callable[[], datetime] | None = None,
        monotonic: Callable[[], float] | None = None,
        approval_ttl_s: int = DEFAULT_APPROVAL_TTL_S,
        context_builder: ContextBuilder | None = None,
        progress: Callable[[str], None] | None = None,
        run_time_limit_s: float = MAX_RUN_TIME_S,
        busy_retry_s: float = BUSY_RETRY_S,
        held_session: UUID | None = None,
        render_approval: Callable[[Proposal, str, str, int], str] | None = None,
        confirm_rejection: bool = False,
    ) -> None:
        # The conversation asks for the word `reject` after `n` (interactive-shell D8, decided
        # by Wilson on 2026-11-25); `skill run` and `skill resume` keep `n` alone.
        self._confirm_rejection = confirm_rejection
        # How the approval notice is printed: `render_for_terminal` unless a conversation shows
        # it with its own marks (interactive-shell D9, 2026-11-25). What is hashed never depends
        # on it: the hash is the proposal's.
        self._render_approval = render_approval or render_for_terminal
        self._busy_retry_s = busy_retry_s
        self._conn = conn
        self._data_dir = data_dir
        self._sessions = sessions
        self._root = skills_root
        self._default_timeout_s = default_timeout_s
        self._effects = dict(effects) if effects is not None else dict(default_effects())
        self._terminal = terminal or TtyTerminal()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic = monotonic or time.monotonic
        self._ttl_s = approval_ttl_s
        self._context_builder = context_builder
        self._progress = progress or (lambda _message: None)
        self._run_time_limit_s = run_time_limit_s
        # A conversation that already holds this session's lock (interactive-shell D4, D8):
        # its runs use that lock instead of taking a second one, which would be refused.
        self._held_session = held_session

    # -- commands -------------------------------------------------------------------------------

    async def run(self, name: str, raw_session_id: str, inputs: Mapping[str, str]) -> RunOutcome:
        validate_skill_name(name)
        skill = load_skill(self._root, name, self._effects.keys())
        session = self._sessions.require_session(raw_session_id)
        provider = self._sessions.provider_for(session)
        manifest = self._check_inputs(skill, inputs)
        self._check_memory(skill, session)
        if (
            not provider.synthetic_content
            and skill.has_approval()
            and not self._terminal.is_interactive()
        ):
            raise InvalidInput(
                f"skill {name!r} needs an approval and provider {provider.name!r} does not keep "
                "its outputs, so the run could not be resumed later: run it in an interactive "
                "terminal"
            )
        lock = self._lock(session)
        try:
            open_run = self._conn.execute(
                "SELECT run_id, status FROM skill_runs WHERE session_id = ? AND status IN "
                "(?, ?, ?, ?)",
                (str(session.session_id), *OPEN_RUN_STATES),
            ).fetchone()
            if open_run is not None:
                raise InvalidInput(
                    f"session {session.session_id} already has an open run "
                    f"{open_run['run_id']} ({open_run['status']}); finish or cancel it first"
                )
            run_id = str(uuid7())
            now = utc_iso(self._clock())
            bindings = self._bind(skill, session, run_id, now, manifest, inputs)
            try:
                with transaction(self._conn):
                    self._conn.execute(
                        "INSERT INTO skill_runs (run_id, session_id, skill_name, skill_version, "
                        "skill_sha256, status, inputs_manifest, created_at, updated_at, "
                        "effect_bindings) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)",
                        (run_id, str(session.session_id), skill.name, skill.version,
                         skill.sha256, manifest, now, now, bindings),
                    )
                    for position, step in enumerate(skill.workflow.steps):
                        self._insert_step(run_id, step.id, position, step.kind, 1)
                    self._audit("skill.run", "started", session, run_id,
                                f"skill={skill.name};version={skill.version};sha256={skill.sha256}")
            except sqlite3.IntegrityError:
                raise InvalidInput(
                    f"session {session.session_id} already has an open run"
                ) from None
            self._progress(f"run {run_id}: {skill.name} {skill.version}")
            state = _Run(run_id, session, provider, skill, inputs, started=self._monotonic())
            return await self._advance_or_recover(state)
        finally:
            lock.release()

    async def resume(
        self, raw_run_id: str, inputs: Mapping[str, str], retry_step: str | None = None
    ) -> RunOutcome:
        run_id = parse_run_id(raw_run_id)
        row = self._require_run(run_id)
        if row["status"] in FINAL_RUN_STATES:
            raise InvalidInput(f"run {run_id} is {row['status']}; there is nothing to resume")
        skill = self._load_same_skill(row)
        session = self._sessions.require_session(row["session_id"])
        provider = self._sessions.provider_for(session)
        lock = self._lock(session)
        try:
            row = self._require_run(run_id)  # re-read with the lock held
            if row["status"] in FINAL_RUN_STATES:
                raise InvalidInput(f"run {run_id} is {row['status']}; there is nothing to resume")
            if any(s["status"] in ("running", "applying")
                   for s in self._latest_steps(run_id).values()):
                # We hold the lock: whoever left these steps half done is gone.
                with transaction(self._conn):
                    _recover_run(self._conn, run_id, row["session_id"])
            latest = self._latest_steps(run_id)
            self._check_resume_inputs(row, skill, latest, inputs)
            state = _Run(run_id, session, provider, skill, inputs, started=self._monotonic())
            for key, step_row in latest.items():
                if step_row["kind"] == "approval" and step_row["status"] == "uncertain":
                    if retry_step == key:
                        raise InvalidInput(
                            f"step {key!r} of run {run_id} is an approval whose effect may "
                            "have been applied: it is never retried. `skill resume "
                            f"{run_id}` checks whether the effect is in place"
                        )
                    self._reconcile(state, key, step_row)
            latest = self._latest_steps(run_id)
            uncertain = [key for key, step in latest.items() if step["status"] == "uncertain"]
            if uncertain and retry_step is None:
                raise InvalidInput(
                    f"step {uncertain[0]!r} of run {run_id} is uncertain: its question may have "
                    f"reached the provider. Use `skill resume {run_id} --retry-step "
                    f"{uncertain[0]}` to ask again (the question may be duplicated in the "
                    f"conversation) or `skill cancel {run_id}`"
                )
            if retry_step is not None and retry_step not in uncertain:
                raise InvalidInput(
                    f"step {retry_step!r} is not an uncertain step of run {run_id}; nothing changed"
                )
            missing = self._missing_outputs(skill, latest)
            if missing:
                self._finish_run(run_id, session, "failed", "outputs_not_retained")
                return RunOutcome(
                    run_id, "failed",
                    message=f"the outputs of step(s) {', '.join(missing)} were not stored "
                    "(the provider's content is not synthetic); the run cannot continue and "
                    "nothing was applied: start it again with `skill run`",
                )
            if retry_step is not None:
                attempt = latest[retry_step]["attempt"]
                if attempt >= MAX_ATTEMPTS:
                    self._limit(session, run_id, retry_step, "attempts")
                    raise InvalidInput(
                        f"step {retry_step!r} already had {MAX_ATTEMPTS} attempts; "
                        f"cancel the run with `skill cancel {run_id}`"
                    )
                with transaction(self._conn):
                    step = skill.step(retry_step)
                    self._insert_step(run_id, retry_step, latest[retry_step]["position"],
                                      step.kind, attempt + 1)
                    self._audit("skill.step.reconciled", "retry", session, run_id,
                                f"step={retry_step};attempt={attempt + 1}")
            self._set_run(run_id, "running")
            return await self._advance_or_recover(state)
        finally:
            lock.release()

    def cancel(self, raw_run_id: str) -> RunOutcome:
        run_id = parse_run_id(raw_run_id)
        row = self._require_run(run_id)
        session = self._sessions.require_session(row["session_id"])
        lock = SessionLock(self._data_dir, session.session_id)
        if not lock.acquire():
            raise SessionBusy(f"run {run_id} is in progress in another process; nothing changed")
        try:
            row = self._require_run(run_id)
            if row["status"] not in ("pending", "awaiting_approval", "uncertain"):
                raise InvalidInput(f"run {run_id} is {row['status']}; nothing changed")
            report = self._check_effects_before_cancel(row, session)
            now = utc_iso(self._clock())
            with transaction(self._conn):
                for approval in self._conn.execute(
                    "SELECT approval_id, step_key, proposal_hash FROM approvals "
                    "WHERE run_id = ? AND status IN ('pending', 'granted')",
                    (run_id,),
                ).fetchall():
                    self._conn.execute(
                        "UPDATE approvals SET status = 'revoked', decided_at = ? "
                        "WHERE approval_id = ?",
                        (now, approval["approval_id"]),
                    )
                    self._audit("approval.revoked", "cancelled", session, run_id,
                                self._approval_detail(approval))
                self._conn.execute(
                    "UPDATE skill_runs SET status = 'cancelled', error_code = 'cancelled', "
                    "updated_at = ?, finished_at = ? WHERE run_id = ?",
                    (now, now, run_id),
                )
                self._audit("skill.run", "cancelled", session, run_id, None)
            return RunOutcome(run_id, "cancelled", message=report)
        finally:
            lock.release()

    def _check_effects_before_cancel(self, row: sqlite3.Row, session: Session) -> str | None:
        """Reconcile every uncertain approval step before a cancel (2026-11-25, independent
        review): the effect finishes what it can (the decision writer removes its temporary file,
        so that a published note becomes visible) and the person is told, for each step, whether
        its content is in place. A cancel never removes what an effect applied."""
        uncertain = [s for s in self._latest_steps(row["run_id"]).values()
                     if s["kind"] == "approval" and s["status"] == "uncertain"]
        if not uncertain:
            return None
        try:
            skill = self._load_same_skill(row)
        except InvalidInput as exc:
            return (f"the effect of step(s) {', '.join(s['step_key'] for s in uncertain)} could "
                    f"not be checked ({exc}); look at the target by hand")
        state = _Run(row["run_id"], session, self._sessions.provider_for(session), skill, {})
        lines = []
        for step_row in uncertain:
            key = step_row["step_key"]
            step = skill.step(key)
            assert isinstance(step, ApprovalStep)
            ref = step_row["effect_ref"] or "-"
            effect = self._effects[step.effect]
            context = self._effect_context(state, step)
            try:
                result = (effect.reconcile(context, step_row["effect_ref"],
                                           step_row["output_sha256"])
                          if step_row["output_sha256"] else "conflict")
            except EffectRefused as refused:
                result = f"refused:{refused.code}"
                lines.append(f"step {key!r}: could not be checked: {refused}")
            with transaction(self._conn):
                self._audit("skill.step.reconciled", result.split(":")[0], session,
                            row["run_id"], f"step={key};attempt={step_row['attempt']};cancel")
                if result == "applied":  # applied for real, even if the run is cancelled
                    self._record_source(row["run_id"], effect, context, step_row["effect_ref"])
            if result == "applied":
                lines.append(f"step {key!r}: the approved content ({ref}) is in the vault; "
                             "cancelling does not remove it")
            elif result == "absent":
                lines.append(f"step {key!r}: nothing was written")
            elif result == "conflict":
                lines.append(f"step {key!r}: something else with {ref} is in place; check the "
                             "target by hand")
        return "; ".join(lines)

    def status(self, raw_run_id: str) -> dict[str, Any]:
        """Everything about a run except contents; takes no lock."""
        run_id = parse_run_id(raw_run_id)
        row = self._require_run(run_id)
        steps = self._conn.execute(
            "SELECT step_key, kind, attempt, status, error_code FROM skill_steps "
            "WHERE run_id = ? ORDER BY position, attempt",
            (run_id,),
        ).fetchall()
        approval = self._conn.execute(
            "SELECT approval_id, step_key, status, expires_at FROM approvals "  # no hash (8.2)
            "WHERE run_id = ? AND status IN ('pending', 'granted')",
            (run_id,),
        ).fetchone()
        return {"run": dict(row), "steps": [dict(s) for s in steps],
                "approval": dict(approval) if approval else None}

    def final_output(self, raw_run_id: str) -> str | None:
        run_id = parse_run_id(raw_run_id)
        row = self._require_run(run_id)
        skill_output = self._conn.execute(
            "SELECT s.output_text FROM skill_steps s WHERE s.run_id = ? AND s.status = "
            "'completed' AND s.step_key = (SELECT current_step FROM skill_runs WHERE run_id = ?) "
            "ORDER BY attempt DESC LIMIT 1",
            (run_id, run_id),
        ).fetchone()
        if row["status"] != "completed" or skill_output is None:
            return None
        return skill_output["output_text"]

    async def _apply_approval(self, raw_run_id: str, step_key: str, approval_id: str) -> bool:
        """Try to consume a given approval and run its effect, under the session lock.

        Not a command: it exists so that tests can try a second use of an approval, or the
        approval of another run, directly (D12). It takes the session lock like `run` and
        `resume` (review 8.9, 2026-11-24).
        """
        run_id = parse_run_id(raw_run_id)
        row = self._require_run(run_id)
        skill = self._load_same_skill(row)
        session = self._sessions.require_session(row["session_id"])
        provider = self._sessions.provider_for(session)
        lock = self._lock(session)
        try:
            state = _Run(run_id, session, provider, skill, {}, started=self._monotonic())
            step = skill.step(step_key)
            assert isinstance(step, ApprovalStep)
            proposed = self._propose(state, step)
            if proposed.proposal is None:
                return False
            outcome = await self._apply(state, step, approval_id, proposed)
            return outcome is None
        finally:
            lock.release()

    # -- the loop -------------------------------------------------------------------------------

    async def _advance_or_recover(self, state: _Run) -> RunOutcome:
        """`_advance`; if the task is cancelled (Ctrl+C in a conversation, interactive-shell
        2026-11-25), the run is left as `recover_runs` leaves the run of a dead process, now,
        while the lock is still held: an LLM step that was in flight becomes `uncertain`
        (never resent), and the run can be resumed or cancelled. Then the cancellation goes on."""
        try:
            return await self._advance(state)
        except asyncio.CancelledError:
            with transaction(self._conn):
                if _needs_recovery(self._conn, state.run_id):
                    _recover_run(self._conn, state.run_id, str(state.session.session_id))
            raise

    async def _advance(self, state: _Run) -> RunOutcome:
        skill = state.skill
        for step in skill.workflow.steps:
            latest = self._latest_steps(state.run_id)[step.id]
            if latest["status"] == "completed":
                continue
            if self._monotonic() - state.started >= self._run_time_limit_s:
                return self._stop(state, step.id, latest, "limit:run_time", limit="run_time")
            self._conn.execute(
                "UPDATE skill_runs SET current_step = ?, updated_at = ? WHERE run_id = ?",
                (step.id, utc_iso(self._clock()), state.run_id),
            )
            if isinstance(step, LlmStep):
                outcome = self._check_sources(state)
                if outcome is None:
                    outcome = await self._llm(state, step, latest)
            elif isinstance(step, ValidateStep):
                outcome = self._validate(state, step, latest)
            else:
                outcome = await self._approval(state, step, latest)
            if outcome is not None:
                return outcome
        output = self._output(state, skill.workflow.output)
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE skill_runs SET status = 'completed', current_step = ?, updated_at = ?, "
                "finished_at = ? WHERE run_id = ?",
                (skill.workflow.output, utc_iso(self._clock()), utc_iso(self._clock()),
                 state.run_id),
            )
            self._audit("skill.run", "completed", state.session, state.run_id, None)
        return RunOutcome(state.run_id, "completed", output=output, applied=tuple(state.applied))

    async def _llm(self, state: _Run, step: LlmStep, row: sqlite3.Row) -> RunOutcome | None:
        attempt = row["attempt"]
        prompt = render(state.skill.templates[step.template], self._values(state, step),
                        new_nonce())
        if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
            return self._stop(state, step.id, row, "limit:prompt_bytes", limit="prompt_bytes")
        context = None
        if step.memory == "project":
            assert state.session.project_id is not None  # checked before the run
            if self._context_builder is None:
                raise InvalidInput("this step needs the project memory, which is not configured")
            # memory-recall A.15 (D15): `/recall off` may have been set since the run started
            # (a resumed run, another terminal): read the session again, send nothing.
            self._check_recall(self._sessions.require_session(str(state.session.session_id)),
                               state.skill.name)
            context = self._context_builder(state.session.project_id)
        timeout_s = float(step.timeout_s or self._default_timeout_s)
        remaining = self._run_time_limit_s - (self._monotonic() - state.started)
        timeout_s = max(0.001, min(timeout_s, remaining))
        self._set_step(row, "running", started=True)
        self._progress(f"step {step.id} (llm, attempt {attempt})")
        response = await self._sessions.ask_with_lock_held(
            state.session.session_id,
            state.provider,
            prompt,
            context,
            stored_text=step_marker(state.skill.name, step.id, attempt),
            timeout_s=timeout_s,
        )
        self._conn.execute(
            "UPDATE skill_steps SET request_id = ? WHERE step_id = ?",
            (str(response.request_id), row["step_id"]),
        )
        if response.status is RequestStatus.UNCERTAIN:
            with transaction(self._conn):
                self._set_step(row, "uncertain", error_code=response.status.value, finished=True)
                self._set_run(state.run_id, "uncertain", error_code="step_uncertain")
                self._audit("skill.step", "uncertain", state.session, state.run_id,
                            f"step={step.id};attempt={attempt}")
            return RunOutcome(
                state.run_id, "uncertain",
                message=f"step {step.id!r} is uncertain: {response.detail}. Use `skill resume "
                f"{state.run_id} --retry-step {step.id}` or `skill cancel {state.run_id}`",
            )
        if response.status is not RequestStatus.COMPLETED or response.text is None:
            code = f"request_{response.status.value}"
            with transaction(self._conn):
                self._set_step(row, "failed", error_code=code, finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", code)
            return RunOutcome(state.run_id, "failed", message=f"step {step.id!r}: {response.detail}")
        if len(response.text.encode("utf-8")) > MAX_RESPONSE_BYTES:
            return self._stop(state, step.id, row, "limit:response_bytes", limit="response_bytes")
        if response.truncated:  # only part of the answer was read: never a step's output
            return self._stop(state, step.id, row, "limit:response_truncated",
                              limit="response_truncated")
        self._complete(state, step.id, row, response.text)
        return None

    def _validate(self, state: _Run, step: ValidateStep, row: sqlite3.Row) -> RunOutcome | None:
        self._set_step(row, "running", started=True)
        result = check(step, self._output(state, step.of))
        if not result.ok:
            with transaction(self._conn):
                self._set_step(row, "failed", error_code=result.error_code, finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", result.error_code)
            return RunOutcome(state.run_id, "failed",
                              message=f"step {step.id!r} failed: {result.error_code}")
        assert result.output is not None
        self._complete(state, step.id, row, result.output)
        return None

    # -- approval -------------------------------------------------------------------------------

    def _propose(self, state: _Run, step: ApprovalStep) -> _Proposed:
        """The proposal from what is stored (and this invocation's outputs): one `prepare`.

        Everything after this works on the returned proposal: what is shown, hashed, consumed
        and applied is the same object (review 8.3, 2026-11-24).
        """
        effect = self._effects[step.effect]
        source = self._output(state, step.of)
        try:
            prepared = effect.prepare(self._effect_context(state, step), source)
        except EffectRefused as refused:
            return _Proposed(None, None, source, refused.code, str(refused))
        if (prepared.target is not None and not valid_target(prepared.target)) or (
            prepared.destination is not None and not valid_target(prepared.destination)
        ):
            # A target is never cleaned for display: shown, hashed and applied are one string,
            # so one that cannot be shown as it is is refused (review 8.4).
            return _Proposed(None, prepared.effect_ref, source, "invalid_target")
        content = normalise_content(prepared.content)
        if len(content.encode("utf-8")) > MAX_CONTENT_BYTES:
            return _Proposed(None, prepared.effect_ref, source, "limit:proposal_bytes")
        proposal = Proposal(
            scope=effect.scope,
            session_id=str(state.session.session_id),
            run_id=state.run_id,
            step=step.id,
            skill_name=state.skill.name,
            skill_version=state.skill.version,
            skill_sha256=state.skill.sha256,
            target=prepared.target,
            content=content,
            destination=prepared.destination,
        )
        return _Proposed(proposal, prepared.effect_ref, source, redactions=prepared.redactions)

    async def _approval(
        self, state: _Run, step: ApprovalStep, row: sqlite3.Row
    ) -> RunOutcome | None:
        proposed = self._propose(state, step)
        proposal = proposed.proposal
        if proposed.error == "invalid_target":
            with transaction(self._conn):
                self._set_step(row, "failed", error_code="invalid_target", finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", "invalid_target")
            return RunOutcome(state.run_id, "failed",
                              message=f"step {step.id!r}: the effect's target contains invisible "
                              "or non-normalised characters; nothing was asked or applied")
        if proposal is None and proposed.error != "limit:proposal_bytes":
            # The effect refused before anything was asked (a duplicate, an unsafe target).
            code = proposed.error or "effect_refused"
            with transaction(self._conn):
                self._set_step(row, "failed", error_code=code, finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", code)
            return RunOutcome(state.run_id, "failed",
                              message=f"step {step.id!r}: {proposed.message or code}; nothing "
                              "was asked or applied")
        if proposal is None:
            return self._stop(state, step.id, row, "limit:proposal_bytes", limit="proposal_bytes")
        proposal_hash = proposal.sha256
        now = utc_iso(self._clock())
        live = self._live_approval(state.run_id, step.id)
        if live is not None and live["status"] == "pending" and live["expires_at"] <= now:
            with transaction(self._conn):
                self._set_approval(live["approval_id"], "expired", decided_at=now)
                self._audit("approval.expired", "expired", state.session, state.run_id,
                            self._approval_detail(live))
            live = None
        if live is not None and live["proposal_hash"] != proposal_hash:
            return self._revoke(state, step, row, live)
        if live is None:
            approval_id = str(uuid7())
            expires = utc_iso(self._clock() + timedelta(seconds=self._ttl_s))
            with transaction(self._conn):
                self._conn.execute(
                    "INSERT INTO approvals (approval_id, run_id, step_key, scope, proposal_hash, "
                    "status, created_at, expires_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)",
                    (approval_id, state.run_id, step.id, proposal.scope, proposal_hash, now,
                     expires),
                )
                self._set_step(row, "awaiting_approval", started=True)
                self._set_run(state.run_id, "awaiting_approval")
                self._audit("approval.requested", "pending", state.session, state.run_id,
                            f"step={step.id};hash={proposal_hash}")
            live = self._live_approval(state.run_id, step.id)
            assert live is not None
        if live["status"] == "pending":
            waiting = RunOutcome(
                state.run_id, "awaiting_approval",
                # Never the hash or a part of it: the code is shown only next to the content,
                # inside the interactive prompt (review 8.2).
                message=f"step {step.id!r} is waiting for a human approval (approval "
                f"{live['approval_id']}, {live['status']}, expires {live['expires_at']} UTC); "
                f"run `skill resume {state.run_id}` in an interactive terminal",
            )
            if not self._terminal.is_interactive():
                self._set_awaiting(state, row)
                return waiting
            verdict = decide(
                self._terminal,
                self._render_approval(proposal, proposal_hash, live["expires_at"],
                                      proposed.redactions),
                proposal_hash,
                confirm_rejection=self._confirm_rejection,
            )
            decision = verdict.decision
            # How the person decided goes into the audit trail (approval-buttons D1).
            means = f";means={verdict.means}" if verdict.means else ""
            decided = utc_iso(self._clock())
            if decision == "undecided":
                self._set_awaiting(state, row)
                return waiting
            identity = self._terminal.identity()
            if decision == "rejected":
                with transaction(self._conn):
                    self._set_approval(live["approval_id"], "rejected", decided_at=decided,
                                       identity=identity)
                    self._audit("approval.rejected", "rejected", state.session, state.run_id,
                                self._approval_detail(live) + means)
                    self._set_step(row, "failed", error_code="approval_rejected", finished=True)
                    self._finish_run_locked(state.run_id, state.session, "cancelled",
                                            "approval_rejected")
                return RunOutcome(state.run_id, "cancelled", message="the approval was rejected")
            if decided >= live["expires_at"]:
                # The prompt blocks until the person answers; an answer after the expiry is
                # never recorded as `granted` (review 8.8). A new approval is asked on resume.
                with transaction(self._conn):
                    self._set_approval(live["approval_id"], "expired", decided_at=decided)
                    self._audit("approval.expired", "expired", state.session, state.run_id,
                                self._approval_detail(live))
                    self._set_step(row, "awaiting_approval")
                    self._set_run(state.run_id, "awaiting_approval")
                return RunOutcome(
                    state.run_id, "awaiting_approval",
                    message=f"the approval of step {step.id!r} expired before the answer; "
                    f"nothing was applied. Run `skill resume {state.run_id}` to be asked again",
                )
            with transaction(self._conn):
                self._set_approval(live["approval_id"], "granted", decided_at=decided,
                                   identity=identity)
                self._audit("approval.granted", "granted", state.session, state.run_id,
                            self._approval_detail(live) + means)
        return await self._apply(state, step, live["approval_id"], proposed)

    async def _apply(
        self, state: _Run, step: ApprovalStep, approval_id: str,
        proposed: _Proposed,
    ) -> RunOutcome | None:
        proposal = proposed.proposal
        assert proposal is not None
        row = self._latest_steps(state.run_id)[step.id]
        approval = self._conn.execute(
            "SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)
        ).fetchone()
        if approval is None:
            raise InvalidInput(f"approval {approval_id} does not exist")
        own = approval["run_id"] == state.run_id and approval["step_key"] == step.id
        # What the proposal was made from must still be what is stored: a change while the
        # person was reading revokes the approval. No second `prepare`: only the source is read.
        altered = self._output(state, step.of) != proposed.source
        if own and approval["status"] == "granted" and (
            altered or proposal.sha256 != approval["proposal_hash"]
        ):
            return self._revoke(state, step, row, approval)
        effect = self._effects[step.effect]
        effect_context = self._effect_context(state, step)
        deadline = self._monotonic() + self._busy_retry_s
        with contextlib.ExitStack() as held:
            while True:
                try:
                    # Taken before the approval is consumed: if the effect cannot have its turn,
                    # nothing is consumed or applied (architecture-skills-llm).
                    held.enter_context(effect.exclusive(effect_context))
                    break
                except EffectBusy as busy:
                    if not own or row["status"] in ("completed", "failed"):
                        raise
                    if state.provider.synthetic_content:
                        # The outputs are stored: the approval stays `granted` for a resume.
                        self._set_awaiting(state, row)
                        raise EffectBusy(f"{busy}; the approval is still granted: run `skill "
                                         f"resume {state.run_id}` again") from None
                    # A real provider: the outputs exist only in this process, so a later
                    # resume could not use them (2026-11-25, independent review). Wait here, a
                    # bounded time, then revoke: never a granted approval on a finished run.
                    if self._monotonic() >= deadline:
                        return self._give_up_busy(state, step, row, approval, busy)
                    await asyncio.sleep(BUSY_PAUSE_S)
            return self._consume_and_apply(state, step, approval_id, proposed, approval, own,
                                           row, effect, effect_context)

    def _give_up_busy(self, state: _Run, step: ApprovalStep, row: sqlite3.Row,
                      approval: sqlite3.Row, busy: EffectBusy) -> RunOutcome:
        with transaction(self._conn):
            self._set_approval(approval["approval_id"], "revoked",
                               decided_at=utc_iso(self._clock()))
            self._audit("approval.revoked", "busy", state.session, state.run_id,
                        self._approval_detail(approval))
            self._set_step(row, "failed", error_code="effect_busy", finished=True)
            self._finish_run_locked(state.run_id, state.session, "failed", "effect_busy")
        return RunOutcome(
            state.run_id, "failed",
            message=f"step {step.id!r}: {busy} for {self._busy_retry_s:g} s; the approval was "
            "revoked and nothing was applied. This provider's outputs are not stored, so the "
            "run cannot be resumed: start it again with `skill run`",
        )

    def _consume_and_apply(
        self, state: _Run, step: ApprovalStep, approval_id: str, proposed: _Proposed,
        approval: sqlite3.Row, own: bool, row: sqlite3.Row, effect: Effect,
        effect_context: EffectContext,
    ) -> RunOutcome | None:
        proposal = proposed.proposal
        assert proposal is not None
        now = utc_iso(self._clock())
        with transaction(self._conn):
            consumed = self._conn.execute(
                "UPDATE approvals SET status = 'consumed', consumed_at = ? WHERE approval_id = ? "
                "AND status = 'granted' AND proposal_hash = ? AND expires_at > ?",
                (now, approval_id, proposal.sha256, now),
            ).rowcount
            if consumed != 1:
                self._audit("approval.denied", "denied", state.session, state.run_id,
                            self._approval_detail(approval))
                if approval["status"] == "granted" and approval["expires_at"] <= now:
                    self._set_approval(approval_id, "expired")
                    self._audit("approval.expired", "expired", state.session, state.run_id,
                                self._approval_detail(approval))
            else:
                # One transaction: the approval is used, the step is `applying` with what will
                # be applied (its SHA-256, for `reconcile`) and the run is `running`, so that a
                # process that dies from here on is always found by `recover_runs` (review 8.1).
                content = proposal.content.encode("utf-8")
                self._conn.execute(
                    "UPDATE skill_steps SET status = 'applying', prepared_at = ?, effect_ref = ?, "
                    "output_sha256 = ?, output_bytes = ? WHERE step_id = ?",
                    (now, proposed.effect_ref, hashlib.sha256(content).hexdigest(), len(content),
                     row["step_id"]),
                )
                self._set_run(state.run_id, "running")
                self._audit("approval.consumed", "consumed", state.session, state.run_id,
                            self._approval_detail(approval))
        if consumed != 1:
            if own and row["status"] not in ("completed", "failed"):
                # This run's own approval could not be used (expired): ask again on resume.
                self._set_awaiting(state, row)
            return RunOutcome(
                state.run_id, self._require_run(state.run_id)["status"],
                message="the approval could not be used (already used, expired or for another "
                "proposal); nothing was applied",
            )
        try:
            effect.apply(effect_context, proposal)
        except EffectRefused as refused:  # raised only before any side effect: nothing applied
            with transaction(self._conn):
                self._set_step(row, "failed", error_code=refused.code, finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", refused.code)
            return RunOutcome(state.run_id, "failed",
                              message=f"the effect refused: {refused}; nothing was applied")
        except Exception as exc:
            # Anything else may have happened after the side effect (2026-11-25, independent
            # review): the step is `uncertain`, so that `resume` reconciles it; never `failed`,
            # which nobody would look at again, and never applied a second time.
            detail = str(exc) if isinstance(exc, HarnessError) else type(exc).__name__
            with transaction(self._conn):
                self._set_step(row, "uncertain", error_code="effect_uncertain", finished=True)
                self._set_run(state.run_id, "uncertain", error_code="effect_uncertain")
                self._audit("skill.step", "uncertain", state.session, state.run_id,
                            f"step={step.id};attempt={row['attempt']};"
                            f"error={type(exc).__name__}")
            return RunOutcome(
                state.run_id, "uncertain",
                message=f"the effect may have been applied ({detail}); nothing is applied "
                f"twice: `skill resume {state.run_id}` checks the target and finishes the step",
            )
        with transaction(self._conn):
            self._audit("effect.applied", "applied", state.session, state.run_id,
                        f"step={step.id};ref={proposed.effect_ref}")
            self._record_source(state.run_id, effect, effect_context, proposed.effect_ref)
        if proposal.target is not None:
            state.applied.append(proposal.target)
        self._complete(state, step.id, row, proposal.content)
        return None

    def _reconcile(self, state: _Run, key: str, row: sqlite3.Row) -> None:
        """An approval step interrupted after its approval was consumed (review 8.1).

        The effect says whether the content approved (by its SHA-256) is in place:
        - `applied`: the step completes without applying anything again;
        - `absent`: nothing happened; a new attempt of the step asks a person for a new approval;
        - `conflict` (or anything unknown): the step stays `uncertain` and a person must look;
          the resume is refused with an error (exit code 1) and nothing changes.
        """
        step = state.skill.step(key)
        assert isinstance(step, ApprovalStep)
        effect = self._effects[step.effect]
        context = self._effect_context(state, step)
        expected = row["output_sha256"]
        reason = None
        try:
            result = (effect.reconcile(context, row["effect_ref"], expected)
                      if expected is not None else "conflict")
        except EffectRefused as refused:  # the effect cannot answer yet: stays uncertain
            result, reason = "conflict", f"{refused} ({refused.code})"
        detail = f"step={key};attempt={row['attempt']}"
        if result == "applied":
            stored = None
            if state.provider.synthetic_content:
                proposed = self._propose(state, step)
                if proposed.proposal is not None and hashlib.sha256(
                    proposed.proposal.content.encode("utf-8")
                ).hexdigest() == expected:
                    stored = proposed.proposal.content
                    if proposed.proposal.target is not None:
                        state.applied.append(proposed.proposal.target)
            with transaction(self._conn):
                self._conn.execute(
                    "UPDATE skill_steps SET status = 'completed', output_text = ?, "
                    "error_code = NULL, finished_at = ? WHERE step_id = ?",
                    (stored, utc_iso(self._clock()), row["step_id"]),
                )
                if stored is not None:
                    state.outputs[key] = stored
                self._audit("skill.step.reconciled", "applied", state.session, state.run_id,
                            detail)
                self._record_source(state.run_id, effect, context, row["effect_ref"])
            return
        if result == "absent":
            if row["attempt"] >= MAX_ATTEMPTS:
                self._limit(state.session, state.run_id, key, "attempts")
                raise InvalidInput(
                    f"step {key!r} already had {MAX_ATTEMPTS} attempts; cancel the run with "
                    f"`skill cancel {state.run_id}`"
                )
            with transaction(self._conn):
                self._insert_step(state.run_id, key, row["position"], step.kind,
                                  row["attempt"] + 1)
                self._audit("skill.step.reconciled", "absent", state.session, state.run_id,
                            detail)
            return
        with transaction(self._conn):
            self._audit("skill.step.reconciled", "conflict", state.session, state.run_id, detail)
        if reason is not None:
            raise InvalidInput(f"step {key!r} of run {state.run_id} is still uncertain: {reason}; "
                               "nothing was applied again")
        raise InvalidInput(
            f"step {key!r} of run {state.run_id} was interrupted while applying its effect and "
            "the effect cannot tell whether it is in place (conflict): a person must check the "
            f"target. `skill resume {state.run_id}` checks again; `skill cancel {state.run_id}` "
            "checks once more, says what is in place and ends the run without removing anything; "
            "nothing was applied again"
        )

    def _revoke(
        self, state: _Run, step: ApprovalStep, row: sqlite3.Row, approval: sqlite3.Row
    ) -> RunOutcome:
        with transaction(self._conn):
            self._set_approval(approval["approval_id"], "revoked",
                               decided_at=utc_iso(self._clock()))
            self._audit("approval.revoked", "altered", state.session, state.run_id,
                        self._approval_detail(approval))
            self._audit("approval.denied", "denied", state.session, state.run_id,
                        self._approval_detail(approval))
            self._set_step(row, "failed", error_code="approval_altered", finished=True)
            self._finish_run_locked(state.run_id, state.session, "failed", "approval_altered")
        if approval["status"] == "granted":
            message = "the proposal changed after it was approved; nothing applied"
        else:  # still pending: nobody approved it (2026-11-25, independent review)
            message = ("the proposal changed while it was waiting for an approval (not approved "
                       "yet); the request was withdrawn and nothing applied")
        return RunOutcome(state.run_id, "failed", message=message)

    def _set_awaiting(self, state: _Run, row: sqlite3.Row) -> None:
        with transaction(self._conn):
            self._set_step(row, "awaiting_approval")
            self._set_run(state.run_id, "awaiting_approval")

    def _live_approval(self, run_id: str, step_key: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM approvals WHERE run_id = ? AND step_key = ? AND status IN "
            "('pending', 'granted')",
            (run_id, step_key),
        ).fetchone()

    def _set_approval(self, approval_id: str, status: str, *, decided_at: str | None = None,
                      identity: str | None = None) -> None:
        self._conn.execute(
            "UPDATE approvals SET status = ?, decided_at = COALESCE(?, decided_at), "
            "identity = COALESCE(?, identity), channel = CASE WHEN ? IS NULL THEN channel "
            "ELSE 'tty' END WHERE approval_id = ?",
            (status, decided_at, identity, identity, approval_id),
        )

    @staticmethod
    def _approval_detail(approval: sqlite3.Row) -> str:
        return (f"approval={approval['approval_id']};step={approval['step_key']};"
                f"hash={approval['proposal_hash']}")

    def _check_sources(self, state: _Run) -> RunOutcome | None:
        """Before the first model call of this invocation: has an effect of this skill already
        been applied from the same source, and is it still in place? (D8, revised 2026-11-25.)

        Only a refusal is acted on; the title check after the model stays the authority. The
        approval step whose effect refuses fails with its code, before anything is sent."""
        if state.source_checked:
            return None
        state.source_checked = True
        latest = self._latest_steps(state.run_id)
        for step in state.skill.workflow.steps:
            if not isinstance(step, ApprovalStep) or latest[step.id]["status"] == "completed":
                continue
            effect = self._effects[step.effect]
            refusal_of = getattr(effect, "early_refusal", None)
            if refusal_of is None:
                continue
            context = self._effect_context(state, step)
            key = _bound_source(context)
            if key is None:
                continue
            refs = [r[0] for r in self._conn.execute(
                "SELECT effect_ref FROM effect_sources WHERE scope = ? AND partition_key = ? "
                "AND source_sha256 = ? ORDER BY recorded_at, effect_ref",
                (effect.scope, *key),
            )]
            refused = refusal_of(context, refs) if refs else None
            if refused is None:
                continue
            row = latest[step.id]
            with transaction(self._conn):
                self._set_step(row, "failed", error_code=refused.code, finished=True)
                self._finish_run_locked(state.run_id, state.session, "failed", refused.code)
            return RunOutcome(state.run_id, "failed",
                              message=f"step {step.id!r}: {refused}; nothing was sent to the "
                              "provider, asked or applied")
        return None

    def _record_source(self, run_id: str, effect: Effect, context: EffectContext,
                       effect_ref: str | None) -> None:
        """Inside the transaction that records the effect as applied: which source it came
        from, as fixed when the run was created (never from this invocation's inputs, which a
        `resume` may not have). Never for a rejected, abandoned or uncertain step."""
        key = _bound_source(context)
        if key is None or effect_ref is None:
            return
        self._conn.execute(
            "INSERT OR IGNORE INTO effect_sources (scope, partition_key, source_sha256, "
            "effect_ref, run_id, recorded_at) VALUES (?, ?, ?, ?, ?, ?)",
            (effect.scope, *key, effect_ref, run_id, utc_iso(self._clock())),
        )

    def _bind(self, skill: Skill, session: Session, run_id: str, now: str, manifest: str,
              inputs: Mapping[str, str]) -> str:
        """What each effect of the skill fixes for the whole run, as canonical JSON (2026-11-25).

        Asked before the run exists: an effect that refuses (no vault configured, say) leaves
        nothing behind. Values are short strings, never a path or content."""
        bindings: dict[str, dict[str, str]] = {}
        for step in skill.workflow.steps:
            if not isinstance(step, ApprovalStep) or step.effect in bindings:
                continue
            context = EffectContext(
                str(session.session_id), run_id, step.id, skill.name,
                project_slug=session.project_id, run_created_at=now,
                skill_version=skill.version, skill_sha256=skill.sha256,
                inputs=json.loads(manifest),
            )
            effect = self._effects[step.effect]
            bound = {str(k): str(v) for k, v in effect.bind(context).items()}
            # The source key is fixed here, from the inputs of `run`, so that a `resume` without
            # inputs can still record it once the effect is applied (2026-11-25, review 4).
            key_of = getattr(effect, "source_key", None)
            key = (key_of(dataclasses.replace(context, binding=bound), inputs)
                   if key_of is not None else None)
            if key is not None:
                bound[SOURCE_PARTITION], bound[SOURCE_SHA256] = key
            bindings[step.effect] = bound
        return json.dumps(bindings, sort_keys=True, separators=(",", ":"))

    def _effect_context(self, state: _Run, step: ApprovalStep) -> EffectContext:
        run = self._require_run(state.run_id)
        bindings = json.loads(run["effect_bindings"] or "{}")
        notes = self._conn.execute(
            "SELECT DISTINCT rc.note_path, rc.sha256 FROM request_context rc JOIN skill_steps s "
            "ON s.request_id = rc.request_id WHERE s.run_id = ? AND s.status = 'completed' "
            "ORDER BY rc.note_path, rc.sha256",
            (state.run_id,),
        ).fetchall()
        return EffectContext(
            str(state.session.session_id), state.run_id, step.id, state.skill.name,
            project_slug=state.session.project_id,
            run_created_at=run["created_at"],
            skill_version=run["skill_version"],
            skill_sha256=run["skill_sha256"],
            inputs=json.loads(run["inputs_manifest"]),
            memory_notes=tuple((note["note_path"], note["sha256"]) for note in notes),
            binding=bindings.get(step.effect, {}),
            model_marks=self._model_marks(state, step),
        )

    def _model_marks(self, state: _Run, step: ApprovalStep) -> int | None:
        """Literal redaction marks in the raw model output behind the approved text."""
        checked = state.skill.step(step.of)
        if not isinstance(checked, ValidateStep):
            return None
        try:
            return self._output(state, checked.of).count(REDACTION_MARK)
        except InvalidInput:  # a real provider's output from another invocation
            return None

    # -- values and outputs ---------------------------------------------------------------------

    def _output(self, state: _Run, step_key: str) -> str:
        """A completed step's output: the stored one if any, else this invocation's."""
        row = self._latest_steps(state.run_id).get(step_key)
        if row is not None and row["status"] == "completed" and row["output_text"] is not None:
            return row["output_text"]
        if step_key in state.outputs:
            return state.outputs[step_key]
        raise InvalidInput(f"the output of step {step_key!r} is not available")

    def _values(self, state: _Run, step: LlmStep) -> dict[str, Any]:
        references, _ = find_references(state.skill.templates[step.template])
        values: dict[str, Any] = {}
        for reference in references:
            key = reference_key(reference)
            if reference.input is not None:
                values[key] = state.inputs.get(reference.input, "")
            elif reference.field is not None:
                fields = parse_fields(self._output(state, reference.step))
                value = fields.get(reference.field)
                if value is None:
                    values[key] = ""
                elif isinstance(value, (str, list)):
                    values[key] = value
                else:
                    values[key] = json.dumps(value)
            else:
                values[key] = self._output(state, reference.step)
        return values

    def _complete(self, state: _Run, step_key: str, row: sqlite3.Row, output: str) -> None:
        data = output.encode("utf-8")
        stored = output if state.provider.synthetic_content else None
        state.outputs[step_key] = output
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE skill_steps SET status = 'completed', output_sha256 = ?, "
                "output_bytes = ?, output_text = ?, error_code = NULL, finished_at = ? "
                "WHERE step_id = ?",
                (hashlib.sha256(data).hexdigest(), len(data), stored, utc_iso(self._clock()),
                 row["step_id"]),
            )
            self._audit("skill.step", "completed", state.session, state.run_id,
                        f"step={step_key};attempt={row['attempt']};bytes={len(data)}")

    # -- checks before running ------------------------------------------------------------------

    @staticmethod
    def _check_inputs(skill: Skill, inputs: Mapping[str, str]) -> str:
        declared = skill.workflow.inputs
        for name in inputs:
            if name not in declared:
                raise InvalidInput(f"skill {skill.name!r} does not declare an input {name!r}")
        for name, spec in declared.items():
            if spec.required and name not in inputs:
                raise InvalidInput(f"input {name!r} is required")
        _check_unicode(inputs)
        total = 0
        for name, value in inputs.items():
            size = len(value.encode("utf-8"))
            if size > MAX_INPUT_BYTES:
                raise InvalidInput(f"input {name!r} is larger than {MAX_INPUT_BYTES} bytes")
            total += size
        if total > MAX_INPUTS_TOTAL_BYTES:
            raise InvalidInput(f"the inputs are larger than {MAX_INPUTS_TOTAL_BYTES} bytes")
        return inputs_manifest(inputs)

    @classmethod
    def _check_memory(cls, skill: Skill, session: Session) -> None:
        needs = any(isinstance(s, LlmStep) and s.memory == "project" for s in skill.workflow.steps)
        if needs and session.project_id is None:
            raise InvalidInput(
                f"skill {skill.name!r} uses the project memory and session {session.session_id} "
                "has no project; create a session with --project"
            )
        if needs:
            cls._check_recall(session, skill.name)

    @staticmethod
    def _check_recall(session: Session, name: str) -> None:
        """memory-recall A.15 (design D15): with `/recall off` nothing of the vault goes to the
        provider for the session, so a step that sends the project memory is refused before
        anything is sent, rather than sent without the memory it declares."""
        if session.recall == "off":
            raise InvalidInput(
                f"skill {name!r} sends the project memory and /recall off holds for session "
                f"{session.session_id}: nothing was sent; /recall on to run it")

    def _load_same_skill(self, row: sqlite3.Row) -> Skill:
        try:
            skill = load_skill(self._root, row["skill_name"], self._effects.keys())
        except HarnessError as exc:
            raise InvalidInput(
                f"skill {row['skill_name']!r} cannot be loaded any more ({exc}); the run was not "
                f"changed"
            ) from None
        if skill.sha256 != row["skill_sha256"]:
            raise InvalidInput(
                f"skill {skill.name!r} changed on disk: the run used {row['skill_sha256']} and "
                f"the skill is now {skill.sha256}; the run was not changed (cancel it with "
                f"`skill cancel {row['run_id']}`)"
            )
        return skill

    def _check_resume_inputs(
        self, row: sqlite3.Row, skill: Skill, latest: dict[str, sqlite3.Row],
        inputs: Mapping[str, str],
    ) -> None:
        _check_unicode(inputs)
        manifest = json.loads(row["inputs_manifest"])
        for name, value in inputs.items():
            if name not in manifest:
                raise InvalidInput(f"input {name!r} was not part of run {row['run_id']}")
            if hashlib.sha256(value.encode("utf-8")).hexdigest() != manifest[name]["sha256"]:
                raise InvalidInput(
                    f"input {name!r} is not the one the run started with (different SHA-256); "
                    "nothing changed"
                )
        needed: set[str] = set()
        for step in skill.workflow.steps:
            if latest[step.id]["status"] == "completed" or not isinstance(step, LlmStep):
                continue
            references, _ = find_references(skill.templates[step.template])
            needed.update(r.input for r in references if r.input is not None)
        for name in sorted(needed & set(manifest)):
            if name not in inputs:
                raise InvalidInput(
                    f"input {name!r} must be given again with --input or --input-file to resume "
                    "(inputs are never stored)"
                )

    def _missing_outputs(self, skill: Skill, latest: dict[str, sqlite3.Row]) -> list[str]:
        needed: set[str] = set()
        for step in skill.workflow.steps:
            if latest[step.id]["status"] == "completed":
                continue
            if isinstance(step, LlmStep):
                references, _ = find_references(skill.templates[step.template])
                needed.update(r.step for r in references if r.step is not None)
            else:
                needed.add(step.of)
        return sorted(
            key for key in needed
            if latest[key]["status"] == "completed" and latest[key]["output_text"] is None
        )

    # -- storage helpers ------------------------------------------------------------------------

    def _lock(self, session: Session) -> SessionLock | _HeldLock:
        if self._held_session is not None and session.session_id == self._held_session:
            return _HeldLock()
        lock = SessionLock(self._data_dir, session.session_id)
        if not lock.acquire():
            raise SessionBusy(f"session {session.session_id} is busy in another process")
        return lock

    def _require_run(self, run_id: str) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM skill_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise InvalidInput(f"run {run_id} does not exist")
        return row

    def _latest_steps(self, run_id: str) -> dict[str, sqlite3.Row]:
        rows = self._conn.execute(
            "SELECT * FROM skill_steps WHERE run_id = ? ORDER BY position, attempt", (run_id,)
        ).fetchall()
        return {row["step_key"]: row for row in rows}  # the last attempt wins

    def _insert_step(self, run_id: str, key: str, position: int, kind: str, attempt: int) -> None:
        self._conn.execute(
            "INSERT INTO skill_steps (step_id, run_id, step_key, position, kind, attempt, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (str(uuid7()), run_id, key, position, kind, attempt),
        )

    def _set_step(self, row: sqlite3.Row, status: str, *, error_code: str | None = None,
                  started: bool = False, finished: bool = False) -> None:
        now = utc_iso(self._clock())
        self._conn.execute(
            "UPDATE skill_steps SET status = ?, error_code = COALESCE(?, error_code), "
            "started_at = CASE WHEN ? THEN COALESCE(started_at, ?) ELSE started_at END, "
            "finished_at = CASE WHEN ? THEN ? ELSE finished_at END WHERE step_id = ?",
            (status, error_code, started, now, finished, now, row["step_id"]),
        )

    def _set_run(self, run_id: str, status: str, *, error_code: str | None = None) -> None:
        self._conn.execute(
            "UPDATE skill_runs SET status = ?, error_code = COALESCE(?, error_code), "
            "updated_at = ? WHERE run_id = ?",
            (status, error_code, utc_iso(self._clock()), run_id),
        )

    def _finish_run_locked(self, run_id: str, session: Session, status: str, code: str) -> None:
        """Finish the run; an approval still `pending` or `granted` is revoked with it, so that
        no finished run keeps a usable approval (2026-11-25, independent review)."""
        now = utc_iso(self._clock())
        for approval in self._conn.execute(
            "SELECT approval_id, step_key, proposal_hash FROM approvals "
            "WHERE run_id = ? AND status IN ('pending', 'granted')",
            (run_id,),
        ).fetchall():
            self._set_approval(approval["approval_id"], "revoked", decided_at=now)
            self._audit("approval.revoked", "run_finished", session, run_id,
                        self._approval_detail(approval))
        self._conn.execute(
            "UPDATE skill_runs SET status = ?, error_code = ?, updated_at = ?, finished_at = ? "
            "WHERE run_id = ?",
            (status, code, now, now, run_id),
        )
        self._audit("skill.run", status, session, run_id, f"error={code}")

    def _finish_run(self, run_id: str, session: Session, status: str, code: str) -> None:
        with transaction(self._conn):
            self._finish_run_locked(run_id, session, status, code)

    def _stop(self, state: _Run, step_key: str, row: sqlite3.Row, code: str, *,
              limit: str) -> RunOutcome:
        with transaction(self._conn):
            self._set_step(row, "failed", error_code=code, finished=True)
            self._audit("skill.limit", limit, state.session, state.run_id,
                        f"step={step_key};limit={limit}")
            self._finish_run_locked(state.run_id, state.session, "failed", code)
        return RunOutcome(state.run_id, "failed", message=f"step {step_key!r} stopped: {code}")

    def _limit(self, session: Session, run_id: str, step_key: str, limit: str) -> None:
        with transaction(self._conn):
            self._audit("skill.limit", limit, session, run_id, f"step={step_key};limit={limit}")

    def _audit(self, event: str, outcome: str, session: Session, run_id: str,
               detail: str | None) -> None:
        repo.insert_audit(self._conn, event_type=event, outcome=outcome, actor="cli",
                          session_id=session.session_id, run_id=run_id, detail=detail)


# A run left half done: not finished, and running or with a step running or applying.
_HALF_DONE = (
    "r.status NOT IN ('completed', 'failed', 'cancelled') AND (r.status = 'running' OR EXISTS ("
    "SELECT 1 FROM skill_steps s WHERE s.run_id = r.run_id AND s.status IN "
    "('running', 'applying')))"
)


def _needs_recovery(conn: sqlite3.Connection, run_id: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM skill_runs r WHERE r.run_id = ? AND " + _HALF_DONE, (run_id,)
    ).fetchone() is not None


def recover_runs(conn: sqlite3.Connection, data_dir: Path) -> list[str]:
    """Runs left by a dead process (D10). A run whose session is locked is alive.

    A run is looked at when it is `running` or when any of its steps is `running` or `applying`,
    whatever the run's own state says (review 8.1, 2026-11-24): an `applying` step always
    becomes `uncertain`, so that its effect is reconciled and never simply applied again.
    """
    recovered = []
    rows = conn.execute("SELECT run_id, session_id FROM skill_runs r WHERE " + _HALF_DONE).fetchall()
    for run in rows:
        lock = SessionLock(data_dir, UUID(run["session_id"]))
        if not lock.acquire():
            continue
        try:
            with transaction(conn):
                _recover_run(conn, run["run_id"], run["session_id"])
            recovered.append(run["run_id"])
        finally:
            lock.release()
    return recovered


def _recover_run(conn: sqlite3.Connection, run_id: str, session_id: str) -> None:
    """Mark what a dead process left half done; the caller holds the lock and a transaction."""
    steps = conn.execute(
        "SELECT * FROM skill_steps WHERE run_id = ? AND status IN ('running', 'applying')",
        (run_id,),
    ).fetchall()
    uncertain = False
    for step in steps:
        if step["kind"] == "validate":
            new_status = "pending"
        else:
            new_status, uncertain = "uncertain", True
        request_id = step["request_id"]
        if request_id is None and step["kind"] == "llm":
            found = conn.execute(
                "SELECT request_id FROM requests WHERE session_id = ? AND "
                "started_at >= ? ORDER BY started_at DESC LIMIT 1",
                (session_id, step["started_at"] or ""),
            ).fetchone()
            request_id = found["request_id"] if found else None
        conn.execute(
            "UPDATE skill_steps SET status = ?, request_id = ?, error_code = "
            "CASE WHEN ? = 'uncertain' THEN 'interrupted' ELSE error_code END "
            "WHERE step_id = ?",
            (new_status, request_id, new_status, step["step_id"]),
        )
    status = "uncertain" if uncertain else "pending"
    conn.execute(
        "UPDATE skill_runs SET status = ?, error_code = CASE WHEN ? = 'uncertain' "
        "THEN 'interrupted' ELSE error_code END WHERE run_id = ?",
        (status, status, run_id),
    )
    repo.insert_audit(conn, event_type="skill.run", outcome=status, actor="recovery",
                      session_id=UUID(session_id), run_id=run_id, detail="recovered")
