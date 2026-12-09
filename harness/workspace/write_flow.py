"""One box per file change, for the CLI and for `/plan` (workspace-write D1, D5, D8).

`run_change` is the whole of one `write` or `edit`: prepare it (nothing written), show its
exact diff under the harness's header, ask the person (`approvals.decide`: the buttons on the
full screen, the typed code elsewhere), and only on a grant answered before the expiry apply
it. Every outcome leaves its rows (`audit.record_write`); a write being applied holds its call
lock, so that a process that dies mid-write leaves a row the next write marks `uncertain`.

`run_write_plan` runs the steps of a plan of writes in order, one box each, and stops at the
first one that is not applied. It is what `PlanSetting.run_writes` points to in the
conversation, for the agent only (a plain message or `/agent`, agent-by-default D3): what
became of each change goes back to the model in the loop's next turn. A Ctrl+C at a box ends
the plan as `interrupted`, which stops the loop.
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from harness.mcp.audit import PlanLink, call_lock, forget_lock, new_call_id
from harness.outcome import UNCERTAIN, Outcome, of_status
from harness.skills.approvals import Terminal, Verdict, decide
from harness.text.safe_text import terminal_safe
from harness.workspace import permission, undo
from harness.workspace.audit import WriteCall, finish_write, record_write, recover_writes
from harness.workspace.codes import OK, WorkspaceRefused
from harness.workspace.paths import Root
from harness.workspace.write import (
    Change,
    Reads,
    WriteUncertain,
    apply_change,
    change_hash,
    prepare_edit,
    prepare_write,
)

WRITE_BUTTON_QUESTION = ("Approve writes this one file now, exactly as the diff shows; Reject "
                         "writes nothing.")
# loop-prompt-economy D5: one short line, above the diff, never folded.
# One line, above the diff and right under the file (review of #62, findings 4 and 5): the
# meaning of the warning before loop-prompt-economy, a virtual environment's Python included.
WARNING = ("written with your account, with no sandbox; make, npm, pytest or a virtual "
           "environment's Python may run it later")


@dataclass(frozen=True)
class WriteOutcome:
    status: str  # applied, refused, not_approved, uncertain
    code: str  # ok, the refusal's code, the decision (rejected, expired, undecided), uncertain
    detail: str
    call_id: str
    sha256: str | None = None


@dataclass
class WriteGuard:
    """agent-by-default D5 (independent review of #60, ALTA-1): what one loop's writes must
    not ask again. A change is known by its effect, the file it writes and the SHA-256 of the
    bytes it would leave there, not by the words of its step: an edit with one more line of
    context, or a `write` of the same text, is the same change."""

    rejected: set[tuple[str, str]] = field(default_factory=set)

    def blocks(self, change: Change) -> bool:
        return (change.relative, change.new_sha256) in self.rejected

    def reject(self, change: Change) -> None:
        self.rejected.add((change.relative, change.new_sha256))


ALREADY_REJECTED = "already_rejected"
MAX_RUNS_PER_LOOP = 5


@dataclass
class RunGuard:
    """code-run D11, the run's own `WriteGuard`: one loop's commands, how many it may still
    start (`MAX_RUNS_PER_LOOP`, `run_limit` past it), and the ones the person rejected, known
    by what would run (the real program, the exact words and the working directory), not by
    the words of the step. Here, not in `run_step`, so that the loop holds one without loading
    the MCP SDK."""

    limit: int = MAX_RUNS_PER_LOOP
    used: int = 0
    rejected: set[tuple[str, tuple[str, ...], str]] = field(default_factory=set)

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True

    @staticmethod
    def _key(command) -> tuple[str, tuple[str, ...], str]:
        # Independent review of #63, BAJA-4: the program as it resolves (`python`, `python3`
        # and `./venv/bin/python` may be one file), the words after it, the folder it runs in.
        return (str(command.program.real), tuple(command.argv[1:]),
                str(command.cwd.resolve()))

    def blocks(self, command) -> bool:
        return self._key(command) in self.rejected

    def reject(self, command) -> None:
        self.rejected.add(self._key(command))


@dataclass(frozen=True)
class Asker:
    """How a box is shown and decided, the same for the CLI and the conversation."""

    terminal: Terminal
    # (header, content rows, details) -> the text decided; the details go below the content
    show: Callable[[list[str], list[str], list[str]], str]
    say: Callable[[str], None]
    ttl_s: int
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    confirm_rejection: bool = False
    interrupted: Callable[[], bool] = lambda: False  # Ctrl+C while the box was open
    explain: bool = False  # loop-prompt-economy D6: every technical field on its own line
    # permission-modes: the person's mode for the agent's plans (`permission.MODES`). Only
    # the plan writers (`run_write_plan`, `run_step.run_plan`) pass it; `/undo`, `/remember`,
    # `/run` and the CLI keep `ask` and so always show their box.
    permission: str = "ask"


def prepare(root: Root, tool: str, arguments: Mapping[str, Any], reads: Reads) -> Change:
    if tool == "write":
        return prepare_write(root, arguments["path"], list(arguments["lines"]))
    return prepare_edit(root, arguments["path"], list(arguments["old_lines"]),
                        list(arguments["new_lines"]), reads)


SHOWN_NOTE = ("the diff above is exactly what is written; an old line's invisible characters "
              "show as <U+XXXX>")


@dataclass(frozen=True)
class Notice:
    """The harness's lines of a file change's box (loop-prompt-economy D5): `head` above the
    diff (the file, the kind of change, its size, the warning), `details` below it (the
    folder, the format, the source, the hash, the expiry). Never a line of the file: those
    are the box's content rows, and the approval hash binds them, not this layout."""

    head: list[str]
    details: list[str]
    explained: list[str]  # the same fields, one per line (the output style `explain`, D6)

    @property
    def lines(self) -> list[str]:
        return [*self.head, *self.details]

    def below(self, explain: bool) -> list[str]:
        return self.explained if explain else self.details


def details_lines(*, where: str, folder: str, format_line: str, source: str, shown: str,
                  approval_hash: str, expires: str) -> tuple[list[str], list[str]]:
    """The technical fields below the diff, compact and one per line: the hash last but one
    either way, next to the question that asks for its first characters in the plain mode."""
    place = f"{terminal_safe(where)} (keyed hash {folder[:16]})"
    compact = [
        f"  details:  folder {place}; {format_line}",
        f"  source:   {source}; {shown}",
        f"  hash:     {approval_hash}",
        f"  expires:  {expires} (UTC)",
    ]
    explained = [
        f"  folder:   {place}",
        f"  format:   {format_line}",
        f"  source:   {source}",
        f"  shown:    {shown}",
        f"  hash:     {approval_hash}",
        f"  expires:  {expires} (UTC)",
    ]
    return compact, explained


def header_lines(change: Change, *, where: str, folder: str, source: str, approval_hash: str,
                 expires: str) -> Notice:
    """The harness's notice of a write or an edit (see `Notice`)."""
    old = len(change.old_raw) if change.old_raw is not None else 0
    what = ("a new file (it does not exist)" if change.kind == "create"
            else "an edit of a file read in this session")
    mode = (f"{change.mode:o} (setuid, setgid and sticky are not kept)"
            if change.mode is not None else "new (666 less the umask)")
    before = (change.old_raw is None or change.old_raw == b""
              or change.old_raw.endswith(b"\n"))
    final = ("yes" if change.final_newline else "no") if change.kind == "create" else (
        f"{'yes' if before else 'no'} -> {'yes' if change.final_newline else 'no'}")
    head = [
        f"{'Write' if change.kind == 'create' else 'Edit'} approval requested",
        f"  file:     {terminal_safe(change.relative)}: {what}",
        f"  warning:  {WARNING}",
        f"  bytes:    {old} -> {len(change.new_raw)}; lines +{change.added} -{change.removed}",
    ]
    format_line = (f"newline {change.newline}, bom {'yes' if change.bom else 'no'}, final "
                   f"newline {final}, mode {mode}")
    return Notice(head, *details_lines(where=where, folder=folder, format_line=format_line,
                                       source=source, shown=SHOWN_NOTE,
                                       approval_hash=approval_hash, expires=expires))


def ask(asker: Asker, notice: Notice, rows: list[str], approval_hash: str,
        asked: datetime, *, button_question: str = WRITE_BUTTON_QUESTION,
        always: str | None = None) -> tuple[str, str | None]:
    """Show one box and decide it: (`granted`, `rejected`, `expired` or `undecided`, and the
    means of a decision). Only a grant answered before `asked + ttl_s`, on an interactive
    terminal and with no Ctrl+C while the box was open, is `granted`. The writes and `/undo`
    (workspace-undo D2) decide through here, so there is one guard to keep."""
    # The content rows and the warning are the same in every style; only where the technical
    # fields sit below the diff changes (loop-prompt-economy D5, D6).
    shown = asker.show(notice.head, rows, notice.below(asker.explain))
    if asker.terminal.is_interactive():
        verdict = decide(asker.terminal, shown, approval_hash,
                         confirm_rejection=asker.confirm_rejection,
                         button_question=button_question, always=always)
    else:
        asker.terminal.show(shown)  # seen, never approved: no code can be typed here
        verdict = Verdict("undecided")
    if asker.interrupted():
        verdict = Verdict("undecided")  # whatever was typed after the Ctrl+C grants nothing
    state = verdict.decision
    if state == "granted" and asker.clock() > asked + timedelta(seconds=asker.ttl_s):
        state = "expired"  # answered after the approval expired: it grants nothing
    if state == "granted" and verdict.always and always is not None:
        state = "always"  # permission-modes: granted, and the caller saves the pattern
    return state, (verdict.means if state != "undecided" else None)


def run_change(tool: str, arguments: Mapping[str, Any], call: WriteCall, *, conn, key: bytes,
               data_dir: Path, root: Root, folder: str, reads: Reads, session: str,
               source: str, asker: Asker, guard: WriteGuard | None = None) -> WriteOutcome:
    """One file change, from its arguments to its rows (see the module docstring). An error
    the harness did not foresee (review of `1adfc1f`, finding 3) never ends the conversation:
    before the publication it leaves a `refused`/`write_failed` row and nothing written; while
    applying, `_apply` closes its rows as `uncertain`."""
    try:
        return _run_change(tool, arguments, call, conn=conn, key=key, data_dir=data_dir,
                           root=root, folder=folder, reads=reads, session=session,
                           source=source, asker=asker, guard=guard)
    except Exception as exc:  # noqa: BLE001 - recorded, never re-raised into the conversation
        kind = "create" if tool == "write" else "edit"
        detail = f"an unexpected error ({type(exc).__name__})"  # the line adds the rest
        try:
            call_id = record_write(conn, key, call, kind=kind, code="write_failed",
                                   state="refused")
        except Exception:  # noqa: BLE001 - the database itself failed: say so, no row
            call_id = ""
        return WriteOutcome("refused", "write_failed", detail, call_id)


def _run_change(tool: str, arguments: Mapping[str, Any], call: WriteCall, *, conn, key: bytes,
                data_dir: Path, root: Root, folder: str, reads: Reads, session: str,
                source: str, asker: Asker, guard: WriteGuard | None = None) -> WriteOutcome:
    recover_writes(conn, data_dir)
    kind = "create" if tool == "write" else "edit"
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    try:
        change = prepare(root, tool, arguments, reads)
    except WorkspaceRefused as refused:
        call_id = record_write(conn, key, call, kind=kind, code=refused.code, state="refused",
                               duration_ms=took())
        return WriteOutcome("refused", refused.code, refused.detail, call_id)
    sizes = {"old_bytes": len(change.old_raw) if change.old_raw is not None else None,
             "new_bytes": len(change.new_raw), "diff_bytes": change.diff_bytes}
    if guard is not None and guard.blocks(change):
        # Not asked: the person already rejected this effect in this loop. The row says it was
        # never asked (`not_asked`) and nothing was written.
        call_id = record_write(conn, key, call, kind=kind, code=OK, state="not_approved",
                               approval="not_asked", duration_ms=took(), **sizes)
        return WriteOutcome("not_approved", ALREADY_REJECTED, "the person rejected this same "
                            "change in this loop; it is not asked again", call_id)
    approval_hash = change_hash(change, session=session, source=source, folder=folder)
    unasked = permission.writes_unasked(asker.permission)
    if unasked:
        # permission-modes: the person's mode grants it, with no box. Everything else is the
        # box path's: the same preparation above, the same rows, publication and undo copy.
        state, means = "granted", None
        asker.say(f"{asker.permission}: writing without a box: {terminal_safe(change.relative)}"
                  f" ({'new file' if change.kind == 'create' else 'edit'}, +{change.added} "
                  f"-{change.removed} lines)")
    else:
        asked = asker.clock()
        expires = (asked + timedelta(seconds=asker.ttl_s)).astimezone(UTC).isoformat()
        header = header_lines(change, where=str(root.path), folder=folder, source=source,
                              approval_hash=approval_hash, expires=expires)
        state, means = ask(asker, header, list(change.diff), approval_hash, asked)
    if state == "rejected" and guard is not None:
        guard.reject(change)
    if state != "granted":
        # The box was shown and the harness refused nothing: the code is `ok`, and what the
        # person decided is the `approval` column.
        call_id = record_write(conn, key, call, kind=kind, code=OK, state="not_approved",
                               approval=state, means=means, approval_hash=approval_hash,
                               duration_ms=took(), **sizes)
        return WriteOutcome("not_approved", state, "nothing was written", call_id)
    call_id = new_call_id()
    lock = call_lock(data_dir, call_id)
    lock.acquire()
    try:
        record_write(conn, key, call, kind=kind, code="uncertain", state="applying",
                     approval="granted", means=means, approval_hash=approval_hash,
                     duration_ms=took(), call_id=call_id, **sizes)
        if unasked:
            record_unasked(conn, call_id, session=session, mode=asker.permission, tool=tool)
        try:
            outcome = _apply(change, root, conn, call_id, data_dir, folder, reads, took)
            if unasked and outcome.status == "applied":
                outcome = dataclasses.replace(outcome, detail=f"{outcome.detail}, "
                                              + permission.UNASKED.format(mode=asker.permission))
            return outcome
        except Exception as exc:  # noqa: BLE001 - review of #56, finding 1 (see `_apply`)
            return WriteOutcome("uncertain", "uncertain", after_publishing(exc), call_id)
    finally:
        lock.release()
        forget_lock(data_dir, call_id)


UNASKED_EVENT = "workspace.unasked"


def record_unasked(conn, call_id: str, *, session: str, mode: str, tool: str) -> None:
    """permission-modes: the audit row that says a call was granted by the person's mode, not
    in a box (its `workspace_writes`/`workspace_runs` row says `granted` with no means). Only
    identifiers and fixed words, as every audit detail."""
    from uuid import UUID as _UUID

    from harness.storage import repositories as repo
    from harness.storage.database import transaction

    assert mode in permission.MODES and tool in ("write", "edit", "run")
    try:
        session_id = _UUID(session)
    except ValueError:
        session_id = None
    with transaction(conn):
        repo.insert_audit(conn, event_type=UNASKED_EVENT, outcome=mode, actor="cli",
                          session_id=session_id, detail=f"call={call_id};tool={tool};mode={mode}")


def after_publishing(exc: BaseException) -> str:
    """What is said of an error once the publication has begun: the file may have changed,
    so never "nothing was written" (review of #56, finding 1). Its rows may stay `applying`:
    the next write or `/undo` marks them `uncertain` (`recover_writes`, `recover_undos`)."""
    return (f"an error once writing had begun ({type(exc).__name__}): the file may or may not "
            "have changed and its audit may be incomplete")


def _apply(change: Change, root: Root, conn, call_id: str, data_dir: Path, folder: str,
           reads: Reads, took: Callable[[], int]) -> WriteOutcome:
    """Publish an approved change and close its rows. Any error that leaves here (the
    database cannot close the rows, the read record fails) is turned into `uncertain` by the
    caller: the file may already be written."""
    try:
        applied = apply_change(root, change, lambda c: undo.keep(data_dir, call_id, c, folder))
    except WorkspaceRefused as refused:
        finish_write(conn, call_id, code=refused.code, state="refused", duration_ms=took())
        return WriteOutcome("refused", refused.code, refused.detail, call_id)
    except WriteUncertain as uncertain:
        finish_write(conn, call_id, code="uncertain", state="uncertain", duration_ms=took())
        return WriteOutcome("uncertain", "uncertain", uncertain.detail, call_id)
    except Exception as exc:  # noqa: BLE001 - mid-write: the file may or may not have changed
        finish_write(conn, call_id, code="uncertain", state="uncertain", duration_ms=took())
        return WriteOutcome("uncertain", "uncertain",
                            f"an unexpected error ({type(exc).__name__})", call_id)
    finish_write(conn, call_id, code=OK, state="applied", duration_ms=took())
    reads.record(change.relative, applied.sha256, applied.device, applied.inode)
    return WriteOutcome("applied", OK, f"{applied.size} bytes", call_id, applied.sha256)


def outcome_line(where: str, outcome: WriteOutcome) -> Outcome:
    """What the harness says of one change: never file text."""
    state = of_status(outcome.status)
    if outcome.status == "applied":
        return Outcome(f"written: {where}, sha256 {outcome.sha256[:12]}, {outcome.detail}",
                       state)
    if outcome.status == "not_approved":
        return Outcome(f"not written: {where}: {outcome.code}; nothing was written", state)
    if outcome.status == "uncertain":
        return Outcome(f"uncertain: {where}: {outcome.detail}; it is never written again on "
                       "its own; check the file", state)
    return Outcome(f"refused: {where}: {outcome.code}: {outcome.detail}; nothing was written",
                   state)


# -- a plan of writes (`/plan`) -------------------------------------------------------------------


def run_write_plan(plan, request, request_id: UUID, config, conn, view, terminal, setting, *,
                   folder_state, key: bytes, folder: str):
    """The steps of a plan of writes, in order, one box each (D1)."""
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

    plan_id = new_plan_id()
    proposal = plan_proposal(plan, session_id=request.session_id, request_id=request_id,
                             plan_id=plan_id)
    record_plan(conn, plan_id=plan_id, session_id=request.session_id, request_id=request_id,
                plan=plan, approval_hash=proposal.sha256, deadline=deadline_s(plan, config),
                now=setting.clock(), ttl_s=setting.ttl_s)
    _plan_started(conn, plan_id, setting.clock())
    total = len(plan.steps)
    if permission.writes_unasked(setting.permission):
        view.say(f"plan: {plan_id}: {total} file change(s); permission mode "
                 f"{setting.permission}: each one is written without a box, in order, with "
                 "one line of its size; the first one not written stops the plan")
    else:
        view.say(f"plan: {plan_id}: {total} file change(s); each one is shown as its exact "
                 "diff and asked on its own, in order; the first one not written stops the plan")
    cut: list[bool] = []

    def interrupted() -> bool:  # agent-by-default D5: a Ctrl+C at a box stops the loop too
        hit = withdraw_pending_interrupt()
        if hit:
            cut.append(True)
        return hit

    asker = Asker(terminal=terminal, show=view.approval, say=view.say, ttl_s=setting.ttl_s,
                  clock=setting.clock, confirm_rejection=setting.confirm_rejection,
                  interrupted=interrupted, explain=setting.explain,
                  permission=setting.permission)
    results: list[StepResult] = []
    skipped: list[int] = []
    stopped: WriteOutcome | None = None
    stopped_at: int | None = None
    for position, step in enumerate(plan.steps, start=1):
        where = f"step {position} of {total} ({step.id}): workspace.{step.tool} " \
                f"{terminal_safe(str(step.arguments.get('path', '')))}"
        if stopped is not None:
            results.append(StepResult(position, step.id, step.server, step.tool, "not_run",
                                      detail="an earlier change was not written"))
            skipped.append(position)
            continue
        if permission.writes_unasked(setting.permission) and (cut or interrupted()):
            # Independent review of #104: with no box to answer, a Ctrl+C is checked before
            # each change; this one and the rest are not written, and the loop stops.
            results.append(StepResult(position, step.id, step.server, step.tool, "not_run",
                                      detail="stopped by Ctrl+C before it was written"))
            skipped.append(position)
            continue
        call = WriteCall(step.tool, step.canonical_arguments, step.arguments.get("path"),
                         PlanLink(plan_id, position))
        if folder_state.suspended or entry_sha256(setting.load_config(), step.server,
                                                  step.tool) != step.entry_sha256:
            code = "workspace_changed" if folder_state.suspended else "list_changed"
            call_id = record_write(conn, key, call, kind="create" if step.tool == "write"
                                   else "edit", code=code, state="refused")
            outcome = WriteOutcome("refused", code, "the work folder or its tools changed "
                                   "since the plan was read", call_id)
        else:
            outcome = run_change(step.tool, step.arguments, call, conn=conn, key=key,
                                 data_dir=setting.data_dir, root=folder_state.root,
                                 folder=folder, reads=folder_state.reads,
                                 session=str(request.session_id),
                                 source=f"plan {plan_id}, step {position}", asker=asker,
                                 guard=setting.write_guard)
        view.say(outcome_line(where, outcome))
        results.append(StepResult(
            position, step.id, step.server, step.tool,
            {"applied": "completed", "not_approved": "denied"}.get(outcome.status, "failed"),
            error_code=None if outcome.status == "applied" else outcome.code,
            detail=outcome.detail, call_id=outcome.call_id))
        if outcome.status != "applied":
            stopped, stopped_at = outcome, position
    if skipped:
        # outcome-always-visible, review of #87: one plain line for the steps an earlier one
        # stopped (never asked, never written), so that the outcome that stopped the plan is
        # not pushed off the screen by one block per step.
        steps = (f"step {skipped[0]}" if len(skipped) == 1
                 else f"steps {skipped[0]}-{skipped[-1]}")
        view.say(f"plan: {plan_id}: {steps} of {total} not run ({len(skipped)} file "
                 f"change(s)): an earlier change was not written")
    status = "completed" if stopped is None else "failed"
    error = None if stopped is None else (stopped.code if stopped.status == "not_approved"
                                          else "tool_error")
    if error == ALREADY_REJECTED:
        error = "rejected"  # the person's own rejection, of this same change, earlier
    if cut:
        status, error = "interrupted", "interrupted"
    finish_plan(conn, plan_id, setting.clock(), status, stopped_at, error, say=view.say)
    written = sum(r.status == "completed" for r in results)
    sent = ("nothing was sent to the provider" if setting.loop_to is None or cut else
            f"what became of each change goes back to {setting.loop_to} in the next turn")
    view.say(f"plan: {plan_id}: {written} of {total} file change(s) written; {sent}")
    return PlanOutcome("ran", PlanReport(plan_id, status, tuple(results), stopped_at, error,
                                         stopped.detail if stopped is not None else ""))


def _plan_started(conn, plan_id: str, now: datetime) -> None:
    """The plan's row: approved per file (each box is in `workspace_writes`), running."""
    from harness.storage.database import transaction

    with transaction(conn):
        conn.execute("UPDATE plan_runs SET approval = 'granted', identity = 'per-file', "
                     "decided_at = ?, status = 'running', started_at = ? WHERE plan_id = ? "
                     "AND approval = 'pending'", (now.isoformat(), now.isoformat(), plan_id))


def finish_plan(conn, plan_id: str, now: datetime, status: str, stopped_at: int | None,
                error: str | None, *, say: Callable[[str], None]) -> bool:
    """Close the plan's row after its steps (independent review of #63, BAJA-6). Each step
    already closed its own rows; a database failure here never ends the conversation: it is
    said, and the plan's row is left as it was (`running`)."""
    try:
        _plan_finished(conn, plan_id, now, status, stopped_at, error)
    except Exception as exc:  # noqa: BLE001 - the steps' own rows are right: say it, go on
        say(Outcome(f"uncertain: the plan's own row could not be closed ({type(exc).__name__}); "
                    "what each step did is in its own rows", UNCERTAIN))
        return False
    return True


def _plan_finished(conn, plan_id: str, now: datetime, status: str, stopped_at: int | None,
                   error: str | None) -> None:
    from harness.storage.database import transaction

    with transaction(conn):
        conn.execute("UPDATE plan_runs SET status = ?, stopped_at = ?, error_code = ?, "
                     "finished_at = ? WHERE plan_id = ?",
                     (status, stopped_at, error, now.isoformat(), plan_id))
