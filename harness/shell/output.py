"""The output style of a conversation (loop-prompt-economy D6): how much of its own work it
shows. Pure data and pure functions: no terminal, no disk.

Display only. A style never changes what is sent, recorded, audited or hashed: the views
ask `shown` what to do with a text the flows have already composed, sent and recorded.
Whatever the style, the answer, every harness line (an error, a warning, a refusal, "nothing
was sent", "nothing was written") and every approval box are shown whole; and whatever is
shown as one line stays one keypress (the full screen) or `/detail N` away.

| what (`plan_flow`)             | concise  | normal   | explain |
|--------------------------------|----------|----------|---------|
| SENT: a loop turn's text       | a line   | folded   | whole   |
| PLAN: a reply with a valid plan| a line   | folded   | whole   |
| RESULT: a step's result        | a line   | whole    | whole   |
| INSTRUCTIONS: the plan block   | -        | -        | whole   |
| a file change's box details    | compact  | compact  | one per line |

`-`: not shown (as before this change; `/context` shows it). Folded degrades to a line in the
plain mode, which cannot fold.
"""

from __future__ import annotations

from collections.abc import Mapping

from harness.mcp.plan_flow import INSTRUCTIONS, PLAN, RESULT, SENT

CONCISE, NORMAL, EXPLAIN = "concise", "normal", "explain"
STYLES: tuple[str, ...] = (CONCISE, NORMAL, EXPLAIN)
DEFAULT_STYLE = CONCISE
OUTPUT_ENV = "HARNESS_OUTPUT"

LINE, FOLDED, WHOLE, HIDDEN = "line", "folded", "whole", "hidden"
SHOWN: dict[str, dict[str, str]] = {
    CONCISE: {SENT: LINE, PLAN: LINE, RESULT: LINE, INSTRUCTIONS: HIDDEN},
    NORMAL: {SENT: FOLDED, PLAN: FOLDED, RESULT: WHOLE, INSTRUCTIONS: HIDDEN},
    EXPLAIN: {SENT: WHOLE, PLAN: WHOLE, RESULT: WHOLE, INSTRUCTIONS: WHOLE},
}
SAID = {
    CONCISE: "the answer, one line per step and the approval boxes; the rest is /detail N",
    NORMAL: "as concise, with what is sent and the plans folded (one keypress opens them)",
    EXPLAIN: "everything whole: every send, the plans, each step and the box's fields",
}


def env_problem(environ: Mapping[str, str]) -> str | None:
    """Why `HARNESS_OUTPUT` is not used, in one line for the start of `chat`, or None (review
    of #62, finding 5: said once at the start, never as a failure later)."""
    raw = (environ.get(OUTPUT_ENV) or "").strip()
    if raw and raw not in STYLES:
        return (f"warning: {OUTPUT_ENV} must be one of {', '.join(STYLES)}; it is not used, "
                f"and the default is {DEFAULT_STYLE}")
    return None


def default_style(environ: Mapping[str, str]) -> str:
    """`HARNESS_OUTPUT` (concise, normal or explain), else concise: unset, blank, or any other
    value, which `env_problem` reports at the start."""
    raw = (environ.get(OUTPUT_ENV) or "").strip()
    return raw if raw in STYLES else DEFAULT_STYLE


def shown(style: str, kind: str) -> str:
    """What a view does with a text of `kind` in `style`: LINE, FOLDED, WHOLE or HIDDEN. An
    unknown style or kind shows it whole: never less than asked."""
    return SHOWN.get(style, SHOWN[EXPLAIN]).get(kind, WHOLE)
