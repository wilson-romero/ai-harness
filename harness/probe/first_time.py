"""`ai-harness login` on a computer without a Copilot measurement: the probe's `login` and
nothing else. The person signs in and presses Enter; no prompt is sent. The provider then works
from built-in values and from controls it finds on the page (`copilot_defaults`); the probe's
measurement stays a developer step (`ai-harness copilot measure`). Every rule of the probe's
`login` applies as it is: a stop on a sign-in or guest page, the same Edge launch and the same
checks on the data folder."""

from __future__ import annotations

import sys

from harness.browser.login import record_ready_path
from harness.probe import copilot_probe as probe

INTRO = "Copilot is not signed in on this computer yet: Edge opens for you to sign in."


def at_a_terminal() -> bool:
    """Both ends are a console: a pipe or CI never opens a browser or waits for Enter."""
    return sys.stdin.isatty() and sys.stdout.isatty()


NO_TERMINAL = ("Copilot is not signed in on this computer, and that needs a person at a "
               "terminal: run `ai-harness login` in one")


def first_time_login(intro: str = INTRO) -> int:
    if not at_a_terminal():
        probe.say(f"error: {NO_TERMINAL}")
        return probe.EXIT_ERROR
    probe.say(intro)
    code = probe.main(["login"])
    if code != probe.EXIT_OK:
        return code
    settings = probe.current_settings()
    login = probe.latest(settings.data_dir / probe.MEASUREMENT_DIR, "login") or {}
    # Signed in: the shape of the path where Copilot was ready, as `copilot login` records it.
    record_ready_path(settings.data_dir, login.get("ready_path") or "/")
    probe.say("Copilot is signed in and ready.")
    return code
