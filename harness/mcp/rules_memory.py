"""Whether a question's first turn sends the rules and the catalogue whole, or a reminder
(rules-once-per-conversation).

Within one loop the rules go once (loop-prompt-economy D2). Across questions, the provider's
chat thread also keeps them: a conversation remembers, per session (one session is one chat
thread of the provider: its remote reference is bound once and never changes), the hash of
the last rules-and-catalogue text that was delivered there and how many questions ago. The
first turn of a new question then carries a short reminder (`plan_prompt.rules_reminder`)
unless any of these holds, and the text goes whole (fail closed):

- the person asked for it: `HARNESS_RULES_EVERY_QUESTION=on` (every question, as before) or
  `/rules full` (the next question);
- the provider does not declare that its thread keeps earlier questions (`KEEPS_THREAD`; the
  Mock does not, unless a test sets it);
- nothing was delivered in this thread by this process (the first question, `/new`, another
  session, a new process);
- the thread is not the one that received it, or there is none bound yet;
- the session is not active;
- the text changed (a tool turned on or off, plan mode, the turns of a permission mode);
- the last delivery was forgotten: a loop whose reply did not complete (failed, uncertain,
  truncated, interrupted), that needed a correction, or whose reply broke the protocol; or a
  plain message in the thread that did not complete;
- `REFRESH_EVERY` questions since the text went whole: long threads drift.

Memory only, per process: nothing is stored.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from harness.core.errors import UsageError

EVERY_QUESTION_ENV = "HARNESS_RULES_EVERY_QUESTION"
REFRESH_EVERY = 8  # the question after 7 reminders sends the text whole again
# The provider's attribute that declares its chat thread keeps earlier questions.
KEEPS_THREAD = "keeps_thread_across_questions"

# Why the first turn sends the text whole, in the order they are checked.
FULL_REASONS = ("every_question", "forced", "provider_forgets", "first_in_thread",
                "no_thread", "thread_changed", "session_not_active", "rules_changed",
                "refresh")


def every_question(environ: Mapping[str, str]) -> bool:
    """`HARNESS_RULES_EVERY_QUESTION`: `on` sends the rules whole with every question (the
    behaviour before this change); unset, blank or `off`, they go once per thread."""
    raw = (environ.get(EVERY_QUESTION_ENV) or "").strip()
    if raw in ("", "off"):
        return False
    if raw == "on":
        return True
    raise UsageError(f"{EVERY_QUESTION_ENV} must be on or off; nothing was sent")


def rules_digest(text: str) -> str:
    """The hash of the rules-and-catalogue text, without the nonce (`shown_loop_instructions`)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class _Delivered:
    thread: str | None  # the session's remote reference after the reply (None: none)
    digest: str
    questions: int = 0  # questions answered with a reminder since the text went whole


@dataclass(frozen=True)
class Decision:
    full: bool
    reason: str | None  # a word of FULL_REASONS when full
    ago: int = 0  # for a reminder: how many questions ago the text went whole

    @property
    def line(self) -> str:
        if self.full:
            return f"rules: full ({self.reason})"
        return f"rules: reminder (full text sent {self.ago} question(s) ago)"


class RulesMemory:
    """What one conversation knows of the rules each chat thread holds."""

    def __init__(self) -> None:
        self._threads: dict[str, _Delivered] = {}
        self._forced = False

    def force_full(self) -> None:
        """`/rules full`: the next question sends the text whole."""
        self._forced = True

    def forget(self, session_id: UUID | str) -> None:
        """The thread's state is not known: its next question sends the text whole."""
        self._threads.pop(str(session_id), None)

    def decide(self, session_id: UUID | str, *, digest: str, thread: str | None, keeps: bool,
               reports_ref: bool, active: bool, every: bool) -> Decision:
        entry = self._threads.get(str(session_id))
        reason = None
        if every:
            reason = "every_question"
        elif self._forced:
            reason = "forced"
        elif not keeps:
            reason = "provider_forgets"
        elif entry is None:
            reason = "first_in_thread"
        elif reports_ref and thread is None:
            reason = "no_thread"
        elif thread != entry.thread:
            reason = "thread_changed"
        elif not active:
            reason = "session_not_active"
        elif digest != entry.digest:
            reason = "rules_changed"
        elif entry.questions + 1 >= REFRESH_EVERY:
            reason = "refresh"
        self._forced = False  # taken by this question, whatever it sends
        if reason is not None:
            self.forget(session_id)  # until this delivery is known to have arrived
            return Decision(True, reason)
        assert entry is not None
        return Decision(False, None, entry.questions + 1)

    def delivered(self, session_id: UUID | str, decision: Decision, *, digest: str,
                  thread: str | None) -> None:
        """The question's loop ended cleanly: the thread holds the text (whole now, or since
        the earlier question a reminder pointed at)."""
        key = str(session_id)
        if decision.full:
            self._threads[key] = _Delivered(thread, digest)
            return
        entry = self._threads.get(key)
        if entry is None or entry.thread != thread or entry.digest != digest:
            self.forget(key)
            return
        entry.questions += 1
