"""What became of an action a person approved or declined (outcome-always-visible).

Every approval of the harness (a run, a file change, an undo, a note to remember, a plan, a
send, a skill's step) ends in one line of the harness that says what happened: done, not done
(declined, refused, not run) or uncertain (with what to check). That line is an `Outcome`: the
same characters as before, so every terminal that prints text prints it unchanged, and it says
which of the three it is, so the full screen draws it as a block of its own, never folded.

Only the harness builds one, from its own state; foreign text is never an `Outcome`, so no
reply, file or command output can be drawn as one. Only the standard library.
"""

from __future__ import annotations

DONE = "done"
NOT_DONE = "not_done"
UNCERTAIN = "uncertain"
STATES = (DONE, NOT_DONE, UNCERTAIN)


class Outcome(str):
    """One or more lines of the harness that say what became of an approval, and which of
    the three states it is. A `str`: printed, joined or compared, it is its text."""

    state: str

    def __new__(cls, text: str, state: str) -> Outcome:
        if state not in STATES:
            raise ValueError(f"unknown outcome state: {state!r}")
        line = super().__new__(cls, text)
        line.state = state
        return line


def of_status(status: str) -> str:
    """The state of the statuses the flows share: `applied`/`completed` done, `uncertain`
    uncertain, anything else (`not_approved`, `refused`) not done."""
    if status in ("applied", "completed"):
        return DONE
    if status == "uncertain":
        return UNCERTAIN
    return NOT_DONE
