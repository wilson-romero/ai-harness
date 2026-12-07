"""`ai-harness login` on a computer without a Copilot measurement: the probe's `login`, then,
if the person agrees, its `measure` and `login-state`, which write `ui.json` in the same data
folder. Every rule of the probe applies as it is: only its fixed synthetic prompts, a stop on a
sign-in or guest page, the same Edge launch and the same checks on the data folder."""

from __future__ import annotations

import sys
from collections.abc import Callable

from harness.probe import copilot_probe as probe

YES = frozenset({"y", "yes", "s", "si", "sí"})
INTRO = "No Copilot measurement on this computer yet: first sign in, then measure."


def sends_at_most() -> int:
    """Fixed prompts `measure` may send: discovery (2, only when the controls are not known
    yet), the timed sends and one per prompt size."""
    return 2 + probe.CONVERSATIONS * len(probe.PROMPTS) + len(probe.SIZES)


def at_a_terminal() -> bool:
    """Both ends are a console: a pipe or CI never opens a browser or waits for Enter."""
    return sys.stdin.isatty() and sys.stdout.isatty()


NO_TERMINAL = ("Copilot is not signed in or measured on this computer, and that needs a person "
               "at a terminal: run `ai-harness login` in one")


def first_time_login(ask: Callable[[str], str] | None = None, intro: str = INTRO) -> int:
    if not at_a_terminal():
        probe.say(f"error: {NO_TERMINAL}")
        return probe.EXIT_ERROR
    ask = ask or input  # a plain yes or no at the terminal
    probe.say(intro)
    code = probe.main(["login"])
    if code != probe.EXIT_OK:
        return code
    planned = sends_at_most()
    try:
        answer = ask(f"Measure Copilot now? It sends at most {planned} fixed test prompts to "
                     "Copilot and takes a few minutes. [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in YES:
        probe.say("Not measured; the sign-in is saved. To measure later, run: ai-harness login")
        return probe.EXIT_OK
    code = probe.main(["measure"])
    if code != probe.EXIT_OK:
        return code
    code = probe.main(["login-state"])  # an empty profile: what an expired login looks like
    if code == probe.EXIT_OK:
        probe.say("Copilot is measured and ready.")
    return code
