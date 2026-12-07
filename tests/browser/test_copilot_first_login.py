"""The first run on a computer without a measurement: sign-in, then the probe's measurement,
from `ai-harness login` and from the conversation (change login-first-time). Only the synthetic
chat page; a stand-in presses Enter and answers the yes/no."""

from __future__ import annotations

import argparse

import pytest

from harness.core.errors import HarnessError
from harness.probe import copilot_probe, first_time
from harness.providers.copilot_ui import load_measurement, measurement_path
from harness.shell import app
from tests.browser.test_copilot_probe import TENANT_CANARY, make_fast, person_signs_in
from tests.shell_support import ScriptedTerminal

pytestmark = pytest.mark.edge


@pytest.fixture
def first_run(cli, data_dir, tmp_path, copilot_app, monkeypatch):
    copilot_app.require_login = True
    copilot_app.login_auto_ms = 500  # the "person" signs in after a while
    make_fast(monkeypatch, copilot_probe, CONVERSATIONS=1, SIZES=(2000,))

    async def signs_in_once(context) -> bool:
        pressed = await person_signs_in(context)
        copilot_app.login_auto_ms = None  # nobody signs in on login-state's empty profile
        return pressed

    monkeypatch.setattr(copilot_probe, "wait_for_person", signs_in_once)
    monkeypatch.setattr(first_time, "at_a_terminal", lambda: True)
    monkeypatch.setenv("HARNESS_COPILOT_URL", copilot_app.url(tenant=TENANT_CANARY))
    monkeypatch.setenv("HARNESS_EDGE_PROFILE", str(tmp_path / "edge-profile"))
    asked: list[str] = []

    def answer(text: str) -> None:
        monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or text)

    yield cli, answer
    assert len(asked) == 1 and f"at most {first_time.sends_at_most()} fixed" in asked[0]


def test_first_login_signs_in_and_measures(first_run, data_dir, copilot_app):
    cli, answer = first_run
    answer("y")
    code, out, err = cli("login")
    assert code == 0, out + err
    assert load_measurement(data_dir).complete
    assert 0 < copilot_app.prompt_count <= first_time.sends_at_most()
    assert "Traceback" not in err


def test_declining_the_measurement_writes_none(first_run, data_dir, copilot_app):
    cli, answer = first_run
    answer("n")
    code, out, err = cli("login")
    assert code == 0, out + err
    assert not measurement_path(data_dir).exists()
    assert copilot_app.prompt_count == 0
    assert "To measure later, run: ai-harness login" in err


def _chat(monkeypatch) -> ScriptedTerminal:
    monkeypatch.delenv("HARNESS_PROVIDER")  # what a person who installed it has: nothing
    monkeypatch.setenv("COLUMNS", "10000")
    terminal = ScriptedTerminal(["/exit"])
    args = argparse.Namespace(session=None, project=None, name=None, plain=True)
    assert app.run_chat(args, terminal) == 0
    return terminal


def test_the_first_conversation_measures_then_opens_on_copilot(first_run, data_dir, monkeypatch,
                                                                capsys):
    first_run[1]("y")
    terminal = _chat(monkeypatch)
    assert load_measurement(data_dir).complete
    assert "provider: copilot_web" in terminal.shown
    assert app.FIRST_RUN in capsys.readouterr().err


def test_a_declined_first_conversation_stops_and_never_uses_the_mock(first_run, data_dir,
                                                                     monkeypatch, copilot_app):
    first_run[1]("n")
    with pytest.raises(HarnessError, match="To try again, run: ai-harness login"):
        _chat(monkeypatch)
    assert not measurement_path(data_dir).exists() and copilot_app.prompt_count == 0
