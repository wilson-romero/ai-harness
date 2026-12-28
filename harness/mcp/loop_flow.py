"""The agent: a question, a plan, its results back to the model, and again (code-mode A3).

Since agent-by-default (owner decision of 2026-11-29) this is what a plain message does when
the agent applies, `/agent` is its alias, and `/plan` runs it as plan mode (reads only). A
turn's plan of writes of the work folder goes to the writer the caller gave (one box per
file, `write_flow.run_write_plan`); what became of each change goes back in the next turn
(`loop.write_state`), and the bounds of D5 hold: at most `MAX_LOOP_WRITES` changes per loop;
a change the person rejected is never asked again in the same loop, known by its effect (the
file and the bytes it would leave, `write_flow.WriteGuard`), and proposing it again stops the
loop; the rejection after `MAX_LOOP_REJECTIONS` stops the loop too; and a box not answered
(expired, undecided, Ctrl+C) stops the loop.

The loop, turn by turn (a turn is exactly one question to the provider):

1. Turn 1 is a `/plan` question whose harness block says it is a loop (`vuelta 1 de N`).
2. The reply is shown. If the question did not complete whole (uncertain, failed, timed out,
   truncated), the loop stops: it is never read, never resent.
3. No plan: it is the final answer; the loop ends.
4. A plan the reader refuses: its reason is shown and, ONCE per loop, sent back so the model
   can correct it (a turn like any other); a second refusal stops the loop.
5. A valid plan is approved (by the rule `auto_read`, or by the person in the box, per turn)
   and run exactly as `/plan` runs it. Rejected, undecided, expired, interrupted, or stopped
   by the harness itself (the list changed, the plan was altered, its approval cannot be used,
   another process holds it): the loop stops and nothing more is sent. A step that fails
   (denied by the gateway, a tool error, a failed call, its own timeout or the plan's
   deadline) is a result like any other: the failure goes back as data and the model decides.
6. The results go back as data in turn k + 1 (`loop.results_turn`), shown first exactly as
   they are sent. After turn N (`HARNESS_LOOP_MAX_TURNS`), a plan's results (or the reason a
   plan was refused) go in ONE closing turn with no catalogue and no nonce, which asks for a
   summary; its reply is never read for a plan. So a loop makes at most N + 1 questions, and
   each one is a row of `loop_turns` with its turn number and the request it made.
7. Ctrl+C stops the question or the step in course and the loop: nothing more is sent.

A loop runs only for a provider `HARNESS_LOOP_PROVIDERS` allows (every provider when it is
unset, agent-by-default D1; checked by the caller, before anything is recorded). With a
provider whose content is not synthetic, the first turn of a loop that carries results asks
the person first (A3-14, owner decision of 2026-11-28): the approval box (buttons on the full
screen, the typed code elsewhere) shows that turn's exact text, bound to its hash; approved,
the loop goes on without asking again; rejected, undecided or expired, nothing is sent and
the loop stops (`send_not_approved`). A synthetic provider (the Mock) gets only the line.
A turn whose plan has only steps of the work folder (`workspace`, B2-12, owner decision of
2026-11-28: like OpenCode) goes without the box; the work folder's own `/workspace send off`
withholds it instead (`PlanSetting.withhold`).
Inside a loop a read runs by rule only when every argument it declares is bounded (A3-12);
after a loop that sent results, the session's conversation holds them: a notice says so
once, `/status` says it, and the same condition applies to `/plan` in that session (A3-13).
What a loop stores: its row (`loop_runs`) and
one row per turn with the request, the kind of turn, the plan whose results it carried, and
the size and keyed hash of the harness's text of that turn (for turn 1, its block of
instructions; for the others, the whole text sent). Never the text: the question history
keeps only a short label of each turn after the first.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid7

from harness.core.contracts import NOT_SENT, LLMResponse, RequestStatus, SessionStatus
from harness.core.errors import HarnessError
from harness.core.service import SessionService, accepts_events
from harness.mcp import plan_flow
from harness.mcp.audit import args_key
from harness.mcp.loop import (
    CORRECTIONS,
    MAX_LOOP_REJECTIONS,
    MAX_LOOP_ACTIONS,
    MAX_LOOP_WRITES,
    LoopSettings,
    TurnNotClean,
    TurnTooLarge,
    closing_turn,
    correction_turn,
    BROWSER_READS,
    Block,
    fit_block,
    prompt_limit,
    read_page_chars,
    results_turn,
)
from harness.mcp.plan import NoPlan, Refusal, read_plan_reply
from harness.mcp.plan_flow import (
    INSTRUCTIONS,
    SENT,
    PlanRequest,
    PlanSetting,
    PlanView,
    show_reply,
    withdraw_pending_interrupt,
)
from harness.mcp.plan_prompt import (
    build_catalogue,
    loop_instructions,
    rules_reminder,
    shown_loop_instructions,
)
from harness.mcp.rules_memory import KEEPS_THREAD, Decision, every_question, rules_digest
from harness.memory.context import new_nonce
from harness.mcp.plan_run import PLAN_SKILL_NAME
from harness.outcome import NOT_DONE, Outcome
from harness.skills.approvals import Proposal, Terminal, Verdict, decide
from harness.storage import repositories as repo
from harness.storage.database import transaction
from harness.storage.locks import NamedLock
from harness.text.safe_text import safe_line
from harness.workspace import permission
from harness.workspace.write_flow import ALREADY_REJECTED, RunGuard, WriteGuard

AGENT_COMMAND = "/agent"
# A plan that ended so is the harness stopping itself, not something the model can act on:
# the loop stops and nothing more is sent.
STOPPING_CODES = frozenset({"interrupted", "list_changed", "plan_altered", "approval_not_usable",
                            "plan_in_use", "config_error", "abandoned"})
# Where reads by rule also need every argument bounded (A3-12), in the box's words.
IN_A_LOOP = "inside /agent"
IN_THIS_SESSION = ("in this session, whose conversation already holds tool results (/new "
                   "starts a clean one)")
# A3-13: said once after a loop that sent results, and by `/status` while the session holds them.
HOLDS_RESULTS = ("this conversation now holds what the reads returned: the provider sees it "
                 "when it answers the next questions of this session, /plan included, and reads "
                 "by rule here need every argument bounded. /new starts a clean conversation")
SEND_SCOPE = "code-mode.loop-send"
SEND_FORMAT = "ai-harness/loop-send/1"
SEND_BUTTON_QUESTION = ("Approve sends this text now and the later turns of this loop without "
                        "asking again; Reject sends nothing and stops the loop.")


@dataclass(frozen=True)
class TracedStep:
    """memory-capture D3: what the capture of a turn may say of one step that ran: its tool,
    how it ended, and for a write of the work folder its path, for a run its words and its
    call (whose exit code is in `workspace_runs`). Never its result, never a read's
    arguments."""

    server: str
    tool: str
    status: str  # StepResult.status
    path: str | None = None  # workspace write/edit only
    argv: tuple[str, ...] = ()  # workspace run only
    call_id: str | None = None


@dataclass(frozen=True)
class LoopOutcome:
    loop_id: str
    status: str  # completed, stopped, interrupted
    reason: str  # a word of migration 010's closed list (loop_runs)
    turns: int  # questions sent
    # memory-capture D3, D4: the reply shown as the answer (a reply with no plan, or the
    # closing turn's summary), and the steps that ran; for the capture of a completed loop.
    answer: str | None = None
    steps: tuple[TracedStep, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status == "completed"


@dataclass(frozen=True)
class _Turn:
    number: int
    kind: str  # question, results, correction, closing
    nonce: str | None  # None: the closing turn, never read for a plan
    plan_id: str | None = None  # the plan whose results this turn carries


@dataclass(frozen=True)
class Anchor:
    """The last turn of this loop that sent the rules and the catalogue whole, as the session
    was once its reply completed (loop-prompt-economy D2): what a later turn compares with to
    know whether the provider's conversation still holds them."""

    turn: int
    conversation: str | None  # the session's remote reference then (None: provider has none)
    catalogue: str  # the catalogue's text that turn sent
    mode: str  # the session's response mode then


# Why a turn sends the rules and the catalogue whole (loop-prompt-economy D2), in the order
# they are checked. None from `rules_needed`: the turn goes as a delta.
FULL_REASONS = ("correction", "no_anchor", "provider_forgets", "no_conversation",
                "conversation_changed", "session_not_active", "catalogue_changed",
                "mode_changed")
KEEPS_CONVERSATION = "keeps_conversation"  # the provider's attribute that declares it
# What the first turn without a box says of the later ones (finding 3 of the review of #62):
# true for the active output style.
EACH_TURN_WHOLE = "each turn is shown here exactly as it is sent, before it goes"
EACH_TURN_LINE = ("each turn is one line here, with its size, when it goes; /detail N shows "
                  "its exact text once the loop ends (/output explain shows each one whole "
                  "before it goes)")


def rules_needed(anchor: Anchor | None, *, kind: str, keeps: bool, reports_ref: bool,
                 conversation: str | None, active: bool, catalogue: str,
                 mode: str) -> str | None:
    """Whether a turn of `kind` must send the rules and the catalogue whole, and why (a word
    of FULL_REASONS), or None when the provider's conversation is known to hold them since
    `anchor.turn` of this same loop (loop-prompt-economy D2). Fail closed: any doubt sends
    them whole. Only a `results` turn can be a delta; a correction always resends them (the
    closing turn has none to send and never asks)."""
    if kind != "results":
        return "correction"
    if anchor is None:
        return "no_anchor"
    if not keeps:
        return "provider_forgets"  # a provider that does not declare it keeps the thread
    if reports_ref and conversation is None:
        return "no_conversation"  # a provider of remote conversations, with none bound
    if conversation != anchor.conversation:
        return "conversation_changed"
    if not active:
        return "session_not_active"
    if catalogue != anchor.catalogue:
        return "catalogue_changed"  # the list changed (/workspace off, an edited list)
    if mode != anchor.mode:
        return "mode_changed"
    return None


class _Stop(Exception):  # noqa: N818 - a way out of the loop, not an error
    def __init__(self, status: str, reason: str) -> None:
        super().__init__(reason)
        self.status, self.reason = status, reason


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _audit(conn: sqlite3.Connection, event: str, outcome: str, session_id: UUID,
           detail: str) -> None:
    repo.insert_audit(conn, event_type=event, outcome=outcome, actor="cli",
                      session_id=session_id, detail=detail)


def recover_loops(conn: sqlite3.Connection, data_dir: Path,
                  clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """A loop left `running` by a process that is gone (its lock is free) becomes
    `interrupted` (`abandoned`): it is never resumed. A request it had in flight is the
    service's to recover (uncertain, never resent)."""
    running = [row[0] for row in conn.execute(
        "SELECT loop_id FROM loop_runs WHERE status = 'running'").fetchall()]
    recovered = 0
    for loop_id in running:
        lock = NamedLock(data_dir, f"loop-{loop_id}")
        if not lock.acquire():
            continue  # its process still runs it
        try:
            with transaction(conn):
                changed = conn.execute(
                    "UPDATE loop_runs SET status = 'interrupted', stop_reason = 'abandoned', "
                    "finished_at = ? WHERE loop_id = ? AND status = 'running'",
                    (_iso(clock()), loop_id)).rowcount
                if changed:
                    (session_id,) = conn.execute(
                        "SELECT session_id FROM loop_runs WHERE loop_id = ?",
                        (loop_id,)).fetchone()
                    _audit(conn, "loop.finished", "abandoned", UUID(session_id),
                           f"loop={loop_id};status=interrupted")
                recovered += changed
        finally:
            lock.release()
    return recovered


def holds_results(conn: sqlite3.Connection, session_id: UUID) -> bool:
    """Whether a loop of this session sent (or may have sent: the row is written with the
    request) a turn that carried a plan's results (A3-13)."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM loop_turns t JOIN loop_runs r ON r.loop_id = t.loop_id "
        "WHERE r.session_id = ? AND t.plan_id IS NOT NULL)", (str(session_id),)).fetchone()[0] == 1


class _Record:
    """The loop's rows, written as it goes."""

    def __init__(self, conn: sqlite3.Connection, data_dir: Path, loop_id: str,
                 session_id: UUID, provider: str, max_turns: int,
                 clock: Callable[[], datetime]) -> None:
        self.conn, self.loop_id, self.session_id, self.clock = conn, loop_id, session_id, clock
        self.key = args_key(data_dir)
        with transaction(conn):
            conn.execute(
                "INSERT INTO loop_runs (loop_id, session_id, provider, max_turns, turns, "
                "corrections, status, created_at) VALUES (?, ?, ?, ?, 0, 0, 'running', ?)",
                (loop_id, str(session_id), provider[:64], max_turns, _iso(clock())))
            _audit(conn, "loop.started", "running", session_id,
                   f"loop={loop_id};max_turns={max_turns}")

    def link(self, turn: _Turn, text: str) -> Callable[[sqlite3.Connection, UUID], None]:
        """What the service calls in the very transaction that records the request: the
        turn's row, with the size and keyed hash of the text, never the text."""
        data = text.encode("utf-8")
        digest = hmac.new(self.key, data, hashlib.sha256).hexdigest()

        def link(conn: sqlite3.Connection, request_id: UUID) -> None:
            conn.execute(
                "INSERT INTO loop_turns (loop_id, turn, request_id, kind, plan_id, sent_bytes, "
                "sent_hmac, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (self.loop_id, turn.number, str(request_id), turn.kind, turn.plan_id,
                 len(data), digest, _iso(self.clock())))
            conn.execute("UPDATE loop_runs SET turns = ? WHERE loop_id = ?",
                         (turn.number, self.loop_id))

        return link

    def sent_results(self) -> bool:
        return self.conn.execute(
            "SELECT EXISTS (SELECT 1 FROM loop_turns WHERE loop_id = ? AND plan_id IS NOT NULL)",
            (self.loop_id,)).fetchone()[0] == 1

    def consent(self, state: str, means: str | None, approval_hash: str) -> None:
        with transaction(self.conn):
            _audit(self.conn, "loop.send_approval", state, self.session_id,
                   f"loop={self.loop_id};means={means or '-'};hash={approval_hash[:16]}")

    def correction(self) -> None:
        with transaction(self.conn):
            self.conn.execute("UPDATE loop_runs SET corrections = corrections + 1 "
                              "WHERE loop_id = ?", (self.loop_id,))

    def finish(self, status: str, reason: str) -> int:
        with transaction(self.conn):
            self.conn.execute(
                "UPDATE loop_runs SET status = ?, stop_reason = ?, finished_at = ? "
                "WHERE loop_id = ? AND status = 'running'",
                (status, reason, _iso(self.clock()), self.loop_id))
            _audit(self.conn, "loop.finished", reason, self.session_id,
                   f"loop={self.loop_id};status={status}")
            (turns,) = self.conn.execute("SELECT turns FROM loop_runs WHERE loop_id = ?",
                                         (self.loop_id,)).fetchone()
        return int(turns)


async def run_loop(request: PlanRequest, *, service: SessionService, conn, view: PlanView,
                   terminal: Terminal, setting: PlanSetting, loop: LoopSettings,
                   provider_name: str, synthetic: bool,
                   state: Callable[[str], None] = lambda _: None,
                   monotonic: Callable[[], float] = time.monotonic,
                   command: str = AGENT_COMMAND) -> LoopOutcome:
    """The whole of one loop (see the module docstring). `state` gets what the side
    panel shows whenever it changes: the turn and its phase with the loop's elapsed seconds
    (`turn 2 of 5: running step 1 of 2 (3 s)`), and "-" when the loop ends. `command` is what
    the history keeps before the question: `/agent`, `/plan`, or "" for a plain message."""
    recover_loops(conn, setting.data_dir, setting.clock)
    held = holds_results(conn, request.session_id)
    loop_id = str(uuid7())
    lock = NamedLock(setting.data_dir, f"loop-{loop_id}")
    if not lock.acquire():  # never: the id is new; fail closed rather than run unlocked
        raise HarnessError("the loop's lock is held elsewhere; nothing was sent")
    try:
        record = _Record(conn, setting.data_dir, loop_id, request.session_id, provider_name,
                         loop.max_turns, setting.clock)
        runner = _Loop(request, service, conn, view, terminal, setting, loop, provider_name,
                       synthetic, state, record, monotonic, command)
        try:
            await runner.run()
        except _Stop as stop:
            status, reason = stop.status, stop.reason
        except Exception:
            runner.remember_rules(None)
            record.finish("stopped", "error")
            state("-")
            raise
        except BaseException:  # Ctrl+C during a question: nothing more is sent
            runner.remember_rules(None)
            record.finish("interrupted", "interrupted")
            state("-")
            raise
        runner.remember_rules(reason)
        turns = record.finish(status, reason)
        state("-")
        view.say(f"loop {loop_id}: {status} ({reason}) after {turns} send(s) to "
                 f"{provider_name}")
        if record.sent_results() and not held:  # once per session (A3-13)
            view.say(f"note: {HOLDS_RESULTS}")
        return LoopOutcome(loop_id, status, reason, turns, runner.answer, tuple(runner.traced))
    finally:
        lock.release()


def _counter(turn: _Turn, loop: LoopSettings) -> str:
    if turn.kind == "closing":
        return f"closing turn ({turn.number} of at most {loop.max_turns + 1} sends)"
    return f"turn {turn.number} of {loop.max_turns}"


class _Loop:
    def __init__(self, request: PlanRequest, service: SessionService, conn, view: PlanView,
                 terminal: Terminal, setting: PlanSetting, loop: LoopSettings,
                 provider_name: str, synthetic: bool, state: Callable[[str], None],
                 record: _Record, monotonic: Callable[[], float] = time.monotonic,
                 command: str = AGENT_COMMAND) -> None:
        self.request, self.service, self.conn, self.view = request, service, conn, view
        self.terminal, self.loop = terminal, loop
        self.monotonic, self.started = monotonic, monotonic()
        self.turn: _Turn | None = None
        # Each step of a plan says it starts (from the executor's thread, through the
        # conversation's loop): the panel shows `running step k of n`.
        self.setting = dataclasses.replace(setting, progress=self._step, bounded_only=IN_A_LOOP,
                                           outside=not synthetic,
                                           write_guard=WriteGuard(),
                                           run_guard=(RunGuard() if loop.max_runs is None
                                                      else RunGuard(limit=loop.max_runs)))
        self.provider_name, self.state, self.record = provider_name, state, record
        # A synthetic provider's content never leaves the machine: it gets the line only. Any
        # other is asked once, in the box, before the first turn that carries results (A3-14).
        self.synthetic, self.consented = synthetic, False
        self.warned = False
        self.corrections = 0
        self.command = command
        # agent-by-default D3, D5: the writes are offered only with a writer; each box asked
        # counts against MAX_LOOP_WRITES, and a change the person rejected is not asked again.
        self.writes = setting.run_writes is not None
        self.writes_asked = 0
        self.actions_asked = 0  # browser-tool: bounded by MAX_LOOP_ACTIONS
        self.rejections = 0
        self.rejected: set[tuple[str, bytes]] = set()
        self.config = setting.load_config()
        self.catalogue = build_catalogue(self.config, writes=self.writes)
        # loop-prompt-economy D2: the turn in flight that sent the rules whole (its number and
        # the catalogue it sent), and the last such turn whose reply completed.
        self.full_sent: tuple[int, str] | None = None
        self.anchor: Anchor | None = None
        self.rules_note = ""
        # memory-recall D5: the preferences turn 1 sends; the later turns only name them.
        self.preferences = request.recall.sent_preferences if request.recall is not None else 0
        # D14: the line that takes back a section of earlier questions goes in the same place.
        self.retraction = request.recall.retraction if request.recall is not None else None
        # memory-capture D3: the answer shown and the steps that ran, for the turn's capture.
        self.answer: str | None = None
        self.traced: list[TracedStep] = []
        # rules-once-per-conversation: what turn 1 sent of the rules, and whether the model
        # broke the protocol in this loop (a refused plan, or a json block with no nonce).
        self.rules_decision: Decision | None = None
        self.rules_digest = ""
        self.protocol_broken = False

    def _phase(self, turn: _Turn, what: str) -> None:
        """The side panel's line: the turn, what is happening, and the loop's seconds."""
        self.turn = turn
        elapsed = int(self.monotonic() - self.started)
        self.state(f"{_counter(turn, self.loop)}: {what} ({elapsed} s)")

    def _step(self, position: int, total: int) -> None:
        if self.turn is not None:
            self._phase(self.turn, f"running step {position} of {total}")

    @property
    def tag(self) -> str:
        return f"loop {self.record.loop_id}"

    async def run(self) -> None:
        turn = _Turn(1, "question", new_nonce())
        assert turn.nonce is not None
        decision = self._rules_decision()
        if decision is None or decision.full:
            instructions = loop_instructions(turn.nonce, self.catalogue,
                                             turns=self.loop.max_turns,
                                             plan_mode=self.setting.plan_mode)
            what = "with the rules and the catalogue"
        else:
            instructions = rules_reminder(turn.nonce, self.catalogue, turns=self.loop.max_turns,
                                          plan_mode=self.setting.plan_mode)
            what = "with a reminder of the rules and the tools' names"
        rules_line = f"; {decision.line}" if decision is not None else ""
        catalogue = self.catalogue
        reads = (len(catalogue.lines) - catalogue.offered_writes - catalogue.offered_runs
                 - catalogue.offered_actions)
        mode = self.setting.permission  # permission-modes
        change_box = ("written without a box, permission mode " + mode
                      if permission.writes_unasked(mode) else "each change asks you in its own box")
        run_box = ("without a box unless the harness counts it as dangerous, permission mode "
                   "auto" if permission.runs_unasked(mode)
                   else "each command asks you in its own box")
        writes = (f" and {catalogue.offered_writes} write tool(s) of the work folder "
                  f"({change_box})" if catalogue.offered_writes else "")
        if catalogue.offered_runs:  # code-run D11
            writes += f" and {catalogue.offered_runs} run tool ({run_box})"
        if catalogue.offered_actions:  # browser-tool: a box each, in every permission mode
            writes += (f" and {catalogue.offered_actions} browser action tool(s) (each action "
                       "asks you in its own box, in every permission mode)")
        mode = "plan mode, nothing is written; " if self.setting.plan_mode else ""
        self.view.say(f"{self.tag}: {_counter(turn, self.loop)}: {mode}the question, with the "
                      f"catalogue of {reads} read tool(s){writes}; at most "
                      f"{self.loop.max_turns} turns and one closing turn "
                      f"(HARNESS_LOOP_MAX_TURNS){rules_line}. Ctrl+C stops the loop")
        self.view.detail(
            f"{self.tag}: {_counter(turn, self.loop)}: the harness's instructions, sent "
            "before the question (the memory block, if any, and the question follow; /context "
            "shows them)", f"instructions: {len(instructions)} characters, {what}{rules_line}",
            instructions, kind=INSTRUCTIONS)
        text = instructions
        self.full_sent = (turn.number, self.catalogue.text)
        while True:
            response = await self._ask(turn, text)
            nxt = await self._next(turn, response)
            self._withhold(nxt[1])  # a `_Stop` when the results may not leave: nothing is sent
            text = self._compose(nxt)
            if nxt[1] is not None and not self.synthetic and not self.consented \
                    and self._asks_the_box(nxt[1]):
                self._consent(nxt[0], text)  # a `_Stop` when not approved: nothing is sent
            elif not self.warned and not self.synthetic:
                self.view.say(f"{self.tag}: from here on, what the reads return goes to "
                              f"{self.provider_name}, a provider outside this machine; "
                              + (EACH_TURN_WHOLE if self.setting.sends_whole
                                 else EACH_TURN_LINE))
            self.warned = True
            self._show_sent(nxt[0], nxt[1], text)
            turn = nxt[0]

    def _show_sent(self, turn: _Turn, report, text: str) -> None:
        """loop-prompt-economy D3, D6 and finding 3 of the review of #62. A turn is shown
        whole before it goes when the style shows every send whole, or when the person
        consented to it in the send box (results of a server other than the work folder, to
        a provider outside this machine): a style never reduces what a consent covers. Any
        other turn is one line that says where it goes, its size and how to see it; the exact
        text is what is sent either way."""
        counter = _counter(turn, self.loop)
        consented = report is not None and not self.synthetic and self._asks_the_box(report)
        header = (f"{self.tag}: {counter}: sending {len(text)} characters to "
                  f"{self.provider_name}{self.rules_note}; exactly this text, nothing else:")
        if consented or self.setting.sends_whole:
            self.view.result(header, text)
            return
        results = len(report.steps) if report is not None else 0
        self.view.detail(
            None, f"sending to {self.provider_name}: {counter}, {len(text)} characters, "
            f"{results} result(s){self.rules_note}", text, kind=SENT)

    def _asks_the_box(self, report) -> bool:
        """Whether this turn's results need the send box (A3-14): yes unless every step of
        the plan is of a server whose results go without it (`unboxed_servers`: the work
        folder's reads, B2-12). A plan with no step at all asks too: nothing proves it."""
        unboxed = self.setting.unboxed_servers
        return not report.steps or any(step.server not in unboxed for step in report.steps)

    def _withhold(self, report) -> None:
        """workspace-tools B2-12: with a provider outside the machine, results that hold text
        of a work folder whose sending is off (`/workspace send off`) are never sent; the loop
        stops before the turn is composed. Checked again at every turn."""
        if report is None or self.synthetic or self.setting.withhold is None:
            return
        why = self.setting.withhold(report)
        if why is not None:
            self.view.say(f"{self.tag}: {why}; nothing was sent and the loop stops")
            raise _Stop("stopped", "send_not_approved")

    def _consent(self, turn: _Turn, text: str) -> None:
        """The first turn of this loop that carries results, to a provider outside the
        machine: the box with its exact text, bound to its hash (A3-14). The text is a fixed
        point of what the box shows (`loop.sendable`, checked when it was composed), so the
        content approved is the content sent, byte for byte."""
        request = self.request
        proposal = Proposal(
            scope=SEND_SCOPE, session_id=str(request.session_id), run_id=self.record.loop_id,
            step=str(turn.number), skill_name=PLAN_SKILL_NAME, skill_version=SEND_FORMAT,
            skill_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            target=self.provider_name, content=text)
        approval_hash = proposal.sha256
        asked = self.setting.clock()
        expires = _iso(asked + timedelta(seconds=self.setting.ttl_s))
        self._phase(turn, "the results wait for your approval to be sent")
        header = [
            "Send approval requested",
            f"  loop:     {self.record.loop_id}, {_counter(turn, self.loop)}",
            f"  to:       {self.provider_name}, a provider outside this machine",
            f"  sends:    exactly the text below ({len(text)} characters), with what the "
            "reads returned as data",
            "  after:    approved once, the later turns of this loop are sent without asking "
            "again; each one is shown whole before it goes" + (
                "" if self.setting.sends_whole else
                " when it carries results of a server other than the work folder (one line "
                "otherwise, /detail N once the loop ends)"),
            f"  hash:     {approval_hash}",
            f"  expires:  {expires} (UTC)",
        ]
        shown = self.view.approval(header, text.split("\n"))
        if self.terminal.is_interactive():
            verdict = decide(self.terminal, shown, approval_hash,
                             confirm_rejection=self.setting.confirm_rejection,
                             button_question=SEND_BUTTON_QUESTION)
        else:
            verdict = Verdict("undecided")
        if withdraw_pending_interrupt():
            verdict = Verdict("undecided")  # whatever was typed after the Ctrl+C grants nothing
        state: str = verdict.decision
        if state == "granted" and self.setting.clock() > asked + timedelta(
                seconds=self.setting.ttl_s):
            state = "expired"  # answered after the approval expired: it grants nothing
        self.record.consent(state, verdict.means, approval_hash)
        if state != "granted":
            self.view.say(Outcome(f"{self.tag}: the results were not approved to be sent "
                                  f"({state}); nothing was sent and the loop stops", NOT_DONE))
            raise _Stop("stopped", "send_not_approved")
        self.consented = True
        self.view.say(f"{self.tag}: approved; this turn goes to {self.provider_name} as shown, "
                      "and the later ones of this loop without asking again")

    async def _ask(self, turn: _Turn, text: str) -> LLMResponse:
        counter = _counter(turn, self.loop)
        self._phase(turn, f"sending {len(text)} characters and waiting for the reply")
        request = self.request
        async with self.view.waiting():
            if turn.kind == "question":
                return await self.service.ask_plan(
                    request.session_id, request.provider, request.question, text,
                    request.context, attachment=request.attachment,
                    stored_text=f"{self.command} {request.question}".lstrip(),
                    link=self.record.link(turn, text), recall=request.recall)
            return await self.service.ask_loop_turn(
                request.session_id, request.provider, text,
                stored_text=f"{self.command or AGENT_COMMAND} {self.tag}: {counter} "
                            f"({turn.kind})",
                link=self.record.link(turn, text))

    async def _next(self, turn: _Turn, response: LLMResponse):
        """What the reply leads to: the next turn and what it carries, or a `_Stop`."""
        view = self.view
        for warning in response.warnings:
            view.say(f"warning: {warning}")
        if response.status is not RequestStatus.COMPLETED or response.text is None:
            detail = safe_line(response.detail or "").text
            from harness.usage import limit_hint  # usage-stats: the quota may be the cause

            hint = limit_hint(self.conn, self.provider_name)
            if response.error_code == NOT_SENT:  # copilot-turn-speed D13: retry-safe
                view.say(f"error: request {response.request_id} ended as {response.status}: "
                         f"{detail}; the loop stops; repeating the command starts the whole "
                         "loop again from turn 1")
                view.say(hint)
                raise _Stop("stopped", "reply_not_completed")
            view.say(f"error: request {response.request_id} ended as {response.status}: "
                     f"{detail}; it is never read or resent, and the loop stops")
            view.say(hint)
            raise _Stop("stopped", "reply_not_completed")
        self._anchored(turn)
        if response.truncated or turn.kind == "closing":
            view.reply(response.text)  # never read for a plan: shown whole
        if response.truncated:
            view.say("warning: the reply was read only in part; it is never read for a plan, "
                     "and the loop stops")
            raise _Stop("stopped", "reply_truncated")
        if turn.kind == "closing":
            view.say(f"{self.tag}: the closing turn's reply is the summary; it is never read "
                     "for a plan")
            self.answer = response.text
            raise _Stop("completed", "cap")
        assert turn.nonce is not None
        reading = read_plan_reply(response, nonce=turn.nonce, config=self.config)
        if (isinstance(reading, Refusal) and reading.reason != "nonce_mismatch"
                and turn.nonce not in response.text):
            # A3-15: a reply where this turn's nonce appears nowhere holds no plan of this
            # turn: a final answer may show JSON. Nothing runs either way; this ends the loop
            # as an answer instead of sending a correction. A block that names another nonce
            # (`nonce_mismatch`: a stale plan, or one a result tried to forge) stays a refusal.
            reading = NoPlan()
            self.protocol_broken = True  # a json block without this turn's nonce
        # loop-prompt-economy D4: a valid plan's reply is folded under its one-line summary;
        # anything else (an answer, a refused plan) is shown whole, as before.
        show_reply(view, response.text, reading)
        last = turn.number >= self.loop.max_turns
        if isinstance(reading, NoPlan):
            view.say(f"{self.tag}: the reply holds no plan; it is the answer")
            self.answer = response.text
            raise _Stop("completed", "answer")
        if isinstance(reading, Refusal):
            self.protocol_broken = True
            step = f" (step {reading.step})" if reading.step else ""
            view.say(f"warning: plan refused: {reading.reason}{step}: {reading.detail}; "
                     "nothing was run")
            if last:
                return _Turn(turn.number + 1, "closing", None), None, None, reading
            if self.corrections >= CORRECTIONS:
                view.say(f"{self.tag}: a second refused plan stops the loop; nothing more is "
                         "sent")
                raise _Stop("stopped", "refused")
            self.corrections += 1
            self.record.correction()
            view.say(f"{self.tag}: the reason goes back once so the model can correct its "
                     "plan; another refusal stops the loop")
            return _Turn(turn.number + 1, "correction", new_nonce()), None, None, reading
        self._phase(turn, f"plan of {len(reading.steps)} step(s): approval")
        if reading.writes:
            self._check_writes(reading)  # a `_Stop` past the bound or on a repeat: no box
        self._size_reads(turn, reading)
        outcome = await plan_flow.approve_and_run(
            reading, self.request, response.request_id, self.config, self.conn, view,
            self.terminal, self.setting)
        if outcome.kind == "interrupted":
            raise _Stop("interrupted", "interrupted")
        if outcome.kind != "ran" or outcome.report is None:
            view.say(f"{self.tag}: the plan was not approved; the loop stops and nothing more "
                     "is sent")
            raise _Stop("stopped", "not_approved")
        report = outcome.report
        self._trace(reading, report)
        if report.status == "interrupted":
            raise _Stop("interrupted", "interrupted")
        if report.status == "not_run" or report.error_code in STOPPING_CODES:
            view.say(f"{self.tag}: the harness stopped the plan "
                     f"({report.error_code or report.status}); the loop stops and nothing "
                     "more is sent")
            raise _Stop("stopped", "plan_stopped")
        if reading.writes:
            self._written(reading, report)  # a `_Stop` when a box was not answered
        kind = "closing" if last else "results"
        nonce = None if last else new_nonce()
        return _Turn(turn.number + 1, kind, nonce, report.plan_id), report, reading, None

    def _size_reads(self, turn: _Turn, plan) -> None:
        """browser-tool: before a plan with browser reads runs, the size of each read, so that
        the next turn fits the provider's message: its limit less the fixed text of that turn
        (measured with no results), shared by the plan's steps. `fit_block` still cuts what
        an estimate let through."""
        from harness.browser_server import size_reads

        if not any((step.server, step.tool) in BROWSER_READS for step in plan.steps):
            return
        limit = prompt_limit(self.request.provider)
        if limit is None:
            size_reads(self.config, None)
            return
        anchor = None
        if self._rules_reason("results") is None and self.anchor is not None:
            anchor = self.anchor.turn
        fixed = results_turn(Block((), 0, 0), turn=turn.number + 1, turns=self.loop.max_turns,
                             marker=new_nonce(), nonce=new_nonce(), catalogue=self.catalogue,
                             anchor=anchor, preferences=self.preferences,
                             retraction=self.retraction, checked=False)
        size_reads(self.config, read_page_chars(limit, len(fixed), len(plan.steps)))

    def _trace(self, plan, report) -> None:
        """memory-capture D3: each step that ran, by its tool and how it ended; a write's path
        and a run's words only, never a result or a read's arguments."""
        by_position = {result.position: result for result in report.steps}
        for position, step in enumerate(plan.steps, start=1):
            result = by_position.get(position)
            if result is None or result.status == "not_run":
                continue
            path = argv = None
            if step.server == "workspace" and step.tool in ("write", "edit"):
                value = step.arguments.get("path")
                path = value if isinstance(value, str) else None
            if step.server == "workspace" and step.tool == "run":
                value = step.arguments.get("argv")
                argv = tuple(str(word) for word in value) if isinstance(
                    value, (list, tuple)) else None
            self.traced.append(TracedStep(step.server, step.tool, result.status, path,
                                          argv or (), result.call_id))

    def _anchored(self, turn: _Turn) -> None:
        """The reply of `turn` completed: if that turn sent the rules whole, it is the anchor
        now, with the session as it is after its reply (loop-prompt-economy D2)."""
        if self.full_sent is None or self.full_sent[0] != turn.number:
            return
        session = repo.get_session(self.conn, self.request.session_id)
        assert session is not None
        self.anchor = Anchor(turn.number, session.remote_ref, self.full_sent[1],
                             str(session.response_mode))
        self.full_sent = None

    def _rules_decision(self) -> Decision | None:
        """rules-once-per-conversation: whether turn 1 sends the rules whole or a reminder;
        None without the conversation's memory, or with a provider whose thread does not keep
        earlier questions (the Mock): the rules go whole, said as before."""
        memory = self.setting.rules_memory
        provider = self.request.provider
        keeps = getattr(provider, KEEPS_THREAD, False) is True
        if memory is None or not keeps:
            return None
        session = repo.get_session(self.conn, self.request.session_id)
        assert session is not None
        self.rules_digest = rules_digest(shown_loop_instructions(
            self.catalogue, turns=self.loop.max_turns, plan_mode=self.setting.plan_mode))
        self.rules_decision = memory.decide(
            self.request.session_id, digest=self.rules_digest, thread=session.remote_ref,
            keeps=keeps, reports_ref=accepts_events(provider),
            active=session.status is SessionStatus.ACTIVE,
            every=every_question(self.setting.environ))
        return self.rules_decision

    # The ends of a loop after which the thread's state is not known: its next question sends
    # the rules whole (a reply that did not complete, a refused plan, Ctrl+C, an error).
    UNKNOWN_THREAD = frozenset({"reply_not_completed", "reply_truncated", "refused", "error",
                                "interrupted"})

    def remember_rules(self, reason: str | None) -> None:
        """After the loop: the thread holds the rules turn 1 sent (or pointed at) when its
        reply completed and nothing in the loop broke the protocol; else it is forgotten."""
        memory, decision = self.setting.rules_memory, self.rules_decision
        if memory is None or decision is None:
            return
        anchored = self.anchor is not None and self.anchor.turn == 1
        if (reason is None or reason in self.UNKNOWN_THREAD or self.protocol_broken
                or self.corrections or not anchored):
            memory.forget(self.request.session_id)
            return
        assert self.anchor is not None
        memory.delivered(self.request.session_id, decision, digest=self.rules_digest,
                         thread=self.anchor.conversation)

    def _rules_reason(self, kind: str) -> str | None:
        """`rules_needed` for the next turn, with the session and the provider as they are."""
        session = repo.get_session(self.conn, self.request.session_id)
        assert session is not None
        provider = self.request.provider
        return rules_needed(
            self.anchor, kind=kind, keeps=getattr(provider, KEEPS_CONVERSATION, False) is True,
            reports_ref=accepts_events(provider), conversation=session.remote_ref,
            active=session.status is SessionStatus.ACTIVE, catalogue=self.catalogue.text,
            mode=str(session.response_mode))

    def _check_writes(self, plan) -> None:
        """agent-by-default D5, before any box of a plan of writes opens: the loop's bound of
        boxes, and no second box for a change the person already rejected in this loop."""
        bound = MAX_LOOP_WRITES if self.loop.max_writes is None else self.loop.max_writes
        if not plan.runs and not plan.acts and self.writes_asked + len(plan.steps) > bound:
            self.view.say(f"{self.tag}: this plan would ask {len(plan.steps)} more file "
                          f"change(s) and a loop asks at most {bound}; nothing was "
                          "asked or written, and the loop stops")
            raise _Stop("stopped", "plan_stopped")
        if plan.acts and self.actions_asked + len(plan.steps) > MAX_LOOP_ACTIONS:
            self.view.say(f"{self.tag}: this plan would ask {len(plan.steps)} more browser "
                          f"action(s) and a loop asks at most {MAX_LOOP_ACTIONS}; nothing was "
                          "asked or done, and the loop stops")
            raise _Stop("stopped", "plan_stopped")
        if any((step.tool, step.canonical_arguments) in self.rejected for step in plan.steps):
            what = ("a command you rejected in this loop; it is not asked again, nothing was "
                    "run" if plan.runs else "a change you rejected in this loop; it is not "
                    "asked again, nothing was written")
            self.view.say(f"{self.tag}: the model proposed again {what}, and the loop stops")
            raise _Stop("stopped", "not_approved")

    def _written(self, plan, report) -> None:
        """After a plan of writes: count its changes, keep what the person rejected, and stop
        the loop when a box was not answered (expired, undecided): only a person's answer
        goes back to the model."""
        by_position = {result.position: result for result in report.steps}
        for position, step in enumerate(plan.steps, start=1):
            result = by_position.get(position)
            if result is None or result.status == "not_run":
                continue
            if not plan.runs and not plan.acts:  # runs and browser actions: not file changes
                self.writes_asked += 1  # every change tried counts, asked or refused before
            if plan.acts:
                self.actions_asked += 1
            if result.status == "denied" and result.error_code == ALREADY_REJECTED:
                what = ("a command you rejected in this loop (the same program, words and "
                        "folder); it is not asked again, nothing was run" if plan.runs else
                        "a change you rejected in this loop (the same file with the same "
                        "result); it is not asked again, nothing was written")
                self.view.say(f"{self.tag}: the model proposed again {what}, and the loop stops")
                raise _Stop("stopped", "not_approved")
            if result.status == "denied" and result.error_code == "rejected":
                self.rejected.add((step.tool, step.canonical_arguments))
                self.rejections += 1
                if self.rejections > MAX_LOOP_REJECTIONS:
                    self.view.say(f"{self.tag}: you rejected {self.rejections} changes in this "
                                  f"loop; after {MAX_LOOP_REJECTIONS} the next rejection ends "
                                  "it: nothing more is asked or sent, and the loop stops (file "
                                  "changes and commands count together)")
                    raise _Stop("stopped", "not_approved")
            elif result.status == "denied":
                what = "the command was not answered" if plan.runs else \
                    "the change was not answered"
                done = "nothing was run" if plan.runs else "nothing was written"
                self.view.say(f"{self.tag}: {what} ({result.error_code}); {done}, and the loop "
                              "stops")
                raise _Stop("stopped", "not_approved")

    def _compose(self, nxt) -> str:
        turn, report, plan, refusal = nxt
        self.rules_note = ""
        self.full_sent = None
        try:
            if turn.kind != "closing":
                self.config = self.setting.load_config()  # the catalogue as the list is now
                self.catalogue = build_catalogue(self.config, writes=self.writes)
            if turn.kind == "correction":
                self.full_sent = (turn.number, self.catalogue.text)
                self.rules_note = " with the rules and the catalogue whole (correction)"
                return correction_turn(refusal, turn=turn.number, turns=self.loop.max_turns,
                                       nonce=turn.nonce, catalogue=self.catalogue,
                                       preferences=self.preferences,
                                       retraction=self.retraction,
                                       limit=prompt_limit(self.request.provider))
            limit = prompt_limit(self.request.provider)
            marker = new_nonce()
            if turn.kind == "closing":
                def closing(block, checked=False):
                    return closing_turn(turns=self.loop.max_turns, marker=marker, block=block,
                                        refusal=refusal, preferences=self.preferences,
                                        retraction=self.retraction, limit=limit,
                                        checked=checked)

                block = (fit_block(report, plan, closing, limit) if report is not None
                         else None)
                while block is not None and any(marker in line for line in block.lines):
                    marker = new_nonce()  # 64 random bits: never, in practice
                return closing(block, checked=True)
            why = self._rules_reason(turn.kind)
            anchor = None
            if why is None:
                assert self.anchor is not None
                anchor = self.anchor.turn
                self.rules_note = (f"; the rules and the catalogue are those of turn {anchor}, "
                                   "not sent again")
            else:
                self.full_sent = (turn.number, self.catalogue.text)
                self.rules_note = f" with the rules and the catalogue whole ({why})"

            def results(block, checked=False):
                return results_turn(block, turn=turn.number, turns=self.loop.max_turns,
                                    marker=marker, nonce=turn.nonce, catalogue=self.catalogue,
                                    anchor=anchor, preferences=self.preferences,
                                    retraction=self.retraction, limit=limit,
                                    checked=checked)

            block = fit_block(report, plan, results, limit)
            while any(marker in line for line in block.lines):
                marker = new_nonce()  # 64 random bits: never, in practice
            return results(block, checked=True)
        except TurnTooLarge as exc:
            self.view.say(f"error: {exc}")
            raise _Stop("stopped", "turn_too_large") from None
        except TurnNotClean as exc:
            self.view.say(f"error: {exc}")
            raise _Stop("stopped", "turn_not_clean") from None


def last_loop(conn: sqlite3.Connection, session_id: UUID) -> str:
    """What `/status` and the side panel say of the session's last loop: harness words only."""
    row = conn.execute(
        "SELECT status, stop_reason, turns, max_turns, created_at, finished_at FROM loop_runs "
        "WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (str(session_id),)).fetchone()
    if row is None:
        return "-"
    status, reason, turns, cap, created, finished = row
    if status == "running":
        return f"running, turn {turns} of {cap}"
    if reason == "abandoned":  # found after its process was gone: no duration to tell
        return f"{status} ({reason}), {turns} send(s)"
    try:
        took = (datetime.fromisoformat(finished) - datetime.fromisoformat(created))
        seconds = f", done in {max(0, int(took.total_seconds()))} s"
    except (TypeError, ValueError):
        seconds = ""
    return f"{status} ({reason}), {turns} send(s){seconds}"
