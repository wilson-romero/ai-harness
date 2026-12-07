"""The first run on a computer where Copilot was never signed in: the sign-in and nothing else,
from `ai-harness login` and from the conversation. No question is asked of the person and no
prompt reaches the page. Only the synthetic chat page; a stand-in presses Enter."""

from __future__ import annotations

import argparse

import pytest

from harness.browser.login import login_path
from harness.core.errors import HarnessError
from harness.probe import copilot_probe, first_time
from harness.providers.copilot_ui import measurement_path
from harness.shell import app
from tests.browser.test_copilot_probe import TENANT_CANARY, person_signs_in
from tests.shell_support import ScriptedTerminal

pytestmark = pytest.mark.edge


@pytest.fixture
def first_run(cli, data_dir, tmp_path, copilot_app, monkeypatch):
    copilot_app.require_login = True
    copilot_app.login_auto_ms = 500  # the "person" signs in after a while
    monkeypatch.setattr(copilot_probe, "wait_for_person", person_signs_in)
    monkeypatch.setattr(first_time, "at_a_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("the person was asked"))
    monkeypatch.setenv("HARNESS_COPILOT_URL", copilot_app.url(tenant=TENANT_CANARY))
    monkeypatch.setenv("HARNESS_EDGE_PROFILE", str(tmp_path / "edge-profile"))
    yield cli
    assert copilot_app.prompt_count == 0  # nothing was sent on the person's behalf
    assert not measurement_path(data_dir).exists()


def test_first_login_only_signs_in(first_run, data_dir, capsys):
    code, out, err = first_run("login")
    assert code == 0, out + err
    assert login_path(data_dir).exists()
    for text in (out, err):
        assert "Measure" not in text and "codegen" not in text and "candidates.json" not in text
    assert "Traceback" not in err


def _chat(monkeypatch) -> ScriptedTerminal:
    monkeypatch.delenv("HARNESS_PROVIDER")  # what a person who installed it has: nothing
    monkeypatch.setenv("COLUMNS", "10000")
    terminal = ScriptedTerminal(["/exit"])
    args = argparse.Namespace(session=None, project=None, name=None, plain=True)
    assert app.run_chat(args, terminal) == 0
    return terminal


def test_the_first_conversation_signs_in_then_opens_on_copilot(first_run, data_dir, monkeypatch,
                                                                capsys):
    terminal = _chat(monkeypatch)
    assert "provider: copilot_web" in terminal.shown
    assert app.FIRST_RUN in capsys.readouterr().err
    assert login_path(data_dir).exists()


def test_a_failed_sign_in_stops_and_never_uses_the_mock(first_run, monkeypatch):
    monkeypatch.setattr(first_time, "first_time_login", lambda *a, **k: 1)
    with pytest.raises(HarnessError, match="To try again, run: ai-harness login"):
        _chat(monkeypatch)
