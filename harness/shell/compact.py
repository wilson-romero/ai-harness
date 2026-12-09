"""The concise style of the full screen (tui-messages): a turn reads as the question, one
short line per tool step, the answer and a small footer; the harness's long narration of the
same turn goes, word for word, into one folded `details` block of that turn.

Display only, like `output.py`: nothing here changes what is sent, recorded, audited or
hashed. It reads the harness lines the flows already composed and says, for each one, whether
the full screen shows it as it is (KEEP), only in the turn's details (DETAILS), or as a short
line with the whole text in the details (SHORT). Anything it does not recognise is kept as it
is: an error, a warning, a refusal, an approval box and an outcome are never matched here, so
they are never shortened or hidden. The plain shell (`chat --plain`) never uses this.

The short lines are built from harness words and numbers only: a step's target is taken from
the plan's one-line summary, whose paths the plan grammar already bounded (`plan_summary`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

KEEP, DETAILS, SHORT = "keep", "details", "short"
DONE_MARK = "+"  # a step that completed
SENT_MARK = "!"  # something that left the machine

_FOLDED = re.compile(r"; folded: /detail \d+ shows it whole once this command ends$")
_LOOP_TURN = re.compile(r"loop \S+: turn \d+ of \d+: ")
_PLAN_STEPS = re.compile(r"plan: (\d+) steps?: (.*)")
_PLAN_NOTES = re.compile(r"plan: \S+: \d+ (?:of \d+ )?file change\(s\)[ ;]")
_STEP_DONE = re.compile(r"step (\d+) of \d+ \([^)\n]*\): (\w+)\.(\w+) completed in \d+ ms, "
                        r"(\d+) bytes, (\d+) credential\(s\) redacted")
_RESULT_OF = re.compile(r"result of step \d+: \d+ line\(s\)")
_OUTSIDE = re.compile(r"loop \S+: from here on, what the reads return goes to (\S+), a "
                      r"provider outside this machine")
_SENDING = re.compile(r"sending to (\S+): turn \d+ of \d+, (\d+) characters, (\d+) result\(s\)")
_NO_PLAN = re.compile(r"loop \S+: the reply holds no plan; it is the answer")
_ANSWERED = re.compile(r"loop \S+: completed \(answer\) after (\d+) send\(s\) to (\S+)")
_READS_DONE = re.compile(r"plan: \S+ completed: (\d+) of (\d+) step\(s\); the results go back "
                         r"to (\S+) in the next turn; .*")
# A command that ran to its exit with its process group ended (run_flow.outcome_line, DONE):
# anything else (a timeout, Ctrl+C, something left running) never matches and stays whole.
_RAN_EXIT = re.compile(r"ran: (.+): exit (-?\d+) in (\d+(?:\.\d+)?) s; its process group was "
                       r"ended; a program that left the group is not tracked; its output is "
                       r"above \(foreign text\)")
_PLAN_RAN = re.compile(r"plan: \S+: run: exit -?\d+ in \d+(?:\.\d+)? s; its process group was "
                       r"ended; ")
_ONE_COMMAND = re.compile(r"plan: \S+: one command; it is shown with its exact words")
_RUN_OUTPUT = re.compile(r"step \d+ of \d+ \([^)\n]*\): workspace\.run output \(foreign text\)")
# The lines of a decided box's copy kept in its fold, after its title (tui-messages).
BOX_KEPT = {"Edit approval requested": ("file:", "bytes:"),
            "Write approval requested": ("file:", "bytes:"),
            "Run approval requested": ("auto:", "source:")}  # auto: permission-modes
_NARRATION = ("running plan: ", "plan sha256: ",
              "note: this conversation now holds what the reads returned")


@dataclass(frozen=True)
class Route:
    """What the full screen does with one harness text: KEEP it, put it in the DETAILS, or
    show `short` (one line, harness words) with the whole text in the details. `warn`: the
    short line is one to notice (something left the machine, a credential was redacted)."""

    how: str
    short: str = ""
    warn: bool = False


@dataclass
class Compactor:
    """The few facts a turn's short lines need, kept between two harness texts: the targets
    of the plan's steps, and the providers already said to get what the tools read (once per
    session, then only in the details). Pure: the time and the session come from the caller."""

    targets: dict[int, str] = field(default_factory=dict)
    told: set[tuple[str, str]] = field(default_factory=set)
    started: float | None = None
    plan_block: bool = False  # the canonical steps of a plan run by rule come next
    # usage-stats: the provider's name -> `today N` (`today N of LIMIT`), "" when not known;
    # the footer of a completed loop gains it.
    today: Callable[[str], str] | None = None

    def start_turn(self, now: float) -> None:
        self.targets = {}
        self.started = now
        self.plan_block = False

    def foreign(self) -> str:
        """Foreign rows: the canonical steps of a plan run by rule right after its `running
        plan:` line go to the details (the step lines say the same in short); anything else,
        a reply above all, is kept."""
        if self.plan_block:
            self.plan_block = False
            return DETAILS
        return KEEP

    def harness(self, text: str, *, now: float, session: str = "") -> Route:
        self.plan_block = False
        line = text.split("\n", 1)[0]
        if text.startswith(_NARRATION) or _LOOP_TURN.match(line) or _NO_PLAN.fullmatch(line) \
                or _RESULT_OF.match(line) or _PLAN_NOTES.match(line) \
                or _PLAN_RAN.match(line) or _ONE_COMMAND.match(line) \
                or _RUN_OUTPUT.fullmatch(line):
            self.plan_block = text.startswith("running plan: ")
            return Route(DETAILS)
        if (match := _PLAN_STEPS.fullmatch(_FOLDED.sub("", line))) is not None:
            self.targets = dict(enumerate(match.group(2).split("; "), start=1))
            return Route(DETAILS)
        if (match := _STEP_DONE.fullmatch(line)) is not None:
            return self._step(match)
        if (match := _OUTSIDE.match(line)) is not None:
            key = (session, match.group(1))
            if key in self.told:
                return Route(DETAILS)
            self.told.add(key)
            return Route(SHORT, f"{SENT_MARK} reads and command output are sent to "
                                f"{match.group(1)}", warn=True)
        if (match := _SENDING.match(line)) is not None:
            provider, chars, results = match.groups()
            count = int(results)
            what = f"{count} result{'s' if count != 1 else ''}"
            return Route(SHORT, f"{SENT_MARK} sent {what} to {provider} ({chars} characters)")
        if (match := _ANSWERED.fullmatch(line)) is not None:
            sends, provider = match.groups()
            words = [provider, f"{sends} send{'s' if sends != '1' else ''}"]
            if self.started is not None:
                words.append(f"{max(0, round(now - self.started))} s")
            if self.today is not None:
                try:
                    if said := self.today(provider):
                        words.append(said)
                except Exception:  # noqa: BLE001 - display only: the footer stays as it was
                    pass
            return Route(SHORT, " · ".join(words))
        return Route(KEEP)

    def outcome(self, text: str, *, done: bool) -> Route | None:
        """The short words of an outcome, or None to show it as it is. Only a plan of reads
        that completed and a command that ran to its exit are shortened (the badge stays
        `done`; a non-zero exit gets the warning mark); an outcome not done or uncertain, and
        any other approval's outcome, is always shown whole."""
        if not done or "\n" in text:
            return None
        if (match := _READS_DONE.fullmatch(text)) is not None:
            run, total, provider = match.groups()
            return Route(SHORT, f"plan completed: {run} of {total} step(s); the results go "
                                f"to {provider}")
        if (match := _RAN_EXIT.fullmatch(text)) is not None:
            words, code, took = match.groups()
            failed = code != "0"
            mark = SENT_MARK if failed else DONE_MARK
            return Route(SHORT, f"{mark} {words} — exit {code} ({took} s)", warn=failed)
        return None

    def _step(self, match: re.Match[str]) -> Route:
        position, server, tool, size, redacted = match.groups()
        target = self.targets.get(int(position), "")
        prefix = f"{server}.{tool}"
        target = target[len(prefix):].strip() if target.startswith(prefix) else ""
        words = f"{DONE_MARK} {tool}" + (f" {target}" if target else "") + f" ({size} bytes)"
        if redacted != "0":
            return Route(SHORT, f"{words}, {redacted} credential(s) redacted", warn=True)
        return Route(SHORT, words)


def box_preview(lines: list[str]) -> list[int]:
    """The rows of a decided approval box's copy shown while it is folded: its title and at
    most two of its lines (an edit's or a write's `file:` and `bytes:`, a run's `source:`;
    any other box its first two lines). Every other row stays one keypress away."""
    if not lines:
        return []
    labels = BOX_KEPT.get(lines[0].strip())
    if labels is None:
        return list(range(min(3, len(lines))))
    picked = [n for n, line in enumerate(lines[1:], start=1)
              if line.strip().startswith(labels)]
    return [0, *picked[:2]]
