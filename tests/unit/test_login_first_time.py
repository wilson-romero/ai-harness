"""`ai-harness login` without Edge: which path it takes, the default address and the message
for a missing measurement (change login-first-time)."""

from __future__ import annotations

import argparse
import os
import shutil

import pytest

import harness.browser.login as login_module
from harness import user_settings
from harness.config import Settings
from harness.core.errors import HarnessError
from harness.probe import copilot_probe, first_time
from harness.providers.copilot_ui import MeasurementError, load_measurement, measurement_path
from harness.shell import app
from harness.shell.conversation import MOCK_SAID
from tests.conftest import HARNESS_VARS, NO_COPILOT_URL, REPO_ROOT, TEST_PROVIDER, subprocess_env
from tests.shell_support import ScriptedTerminal

SYNTHETIC_UI = REPO_ROOT / "tests" / "fixtures" / "copilot_ui" / "ui.json"


def test_an_existing_measurement_is_not_redone(cli, data_dir, monkeypatch):
    path = measurement_path(data_dir)
    path.parent.mkdir(parents=True)
    shutil.copy(SYNTHETIC_UI, path)
    signed: list[str] = []

    async def manual_login(settings):
        signed.append(settings.copilot_url)

    monkeypatch.setattr(login_module, "manual_login", manual_login)
    monkeypatch.setattr(first_time, "first_time_login",
                        lambda *a: pytest.fail("measured again"))
    code, out, err = cli("login")
    assert code == 0, err
    assert signed == [NO_COPILOT_URL]  # the default address, when the variable is not set
    assert path.read_bytes() == SYNTHETIC_UI.read_bytes()


def test_no_measurement_starts_the_first_time_setup(cli, monkeypatch):
    monkeypatch.setattr(first_time, "first_time_login", lambda *a: 7)
    assert cli("login")[0] == 7


def test_a_missing_measurement_names_the_command(tmp_path):
    with pytest.raises(MeasurementError, match=r"run `ai-harness login`$"):
        load_measurement(tmp_path)


def test_the_copilot_address_has_a_default_and_the_variable_wins(tmp_path):
    assert user_settings.DEFAULT_COPILOT_URL == NO_COPILOT_URL  # never the real one in a test
    filled = user_settings.effective_environ({}, tmp_path)
    assert filled["HARNESS_COPILOT_URL"] == NO_COPILOT_URL
    mine = user_settings.effective_environ({"HARNESS_COPILOT_URL": "http://x.test/chat"}, tmp_path)
    assert mine["HARNESS_COPILOT_URL"] == "http://x.test/chat"


def test_the_documented_default_is_the_chat_path():
    source = (REPO_ROOT / "harness" / "user_settings.py").read_text(encoding="utf-8")
    assert 'DEFAULT_COPILOT_URL = "https://copilot.cloud.microsoft/chat"' in source


# -- the real model by default; the Mock only when asked for, and never instead ------------------


def test_the_default_provider_is_the_real_one():
    assert Settings.from_env({}).provider == "copilot_web"
    assert Settings.from_env({"HARNESS_PROVIDER": "mock"}).provider == "mock"


def test_the_test_environment_forces_the_mock_and_a_closed_address(tmp_path):
    """The autouse guard: every test and every process it starts asks for the Mock, and a
    test that unsets the provider still reaches only a closed local port."""
    assert os.environ["HARNESS_PROVIDER"] == TEST_PROVIDER == "mock"
    child = subprocess_env(tmp_path)
    assert child["HARNESS_PROVIDER"] == "mock" and child["HARNESS_COPILOT_URL"] == NO_COPILOT_URL
    assert "HARNESS_PROVIDER" not in HARNESS_VARS  # a clearing list keeps the Mock


def _chat_args() -> argparse.Namespace:
    return argparse.Namespace(session=None, project=None, name=None, plain=True)


def test_the_conversation_never_falls_back_to_the_mock(tmp_path, monkeypatch):
    """No measurement and the first-time setup did not end with one: the conversation does
    not open, says how to try again, and no provider is built."""
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("HARNESS_PROVIDER")
    ran: list[int] = []
    monkeypatch.setattr(first_time, "first_time_login", lambda *a, **k: ran.append(1) or 0)
    monkeypatch.setattr(app, "provider_factory", lambda *a: pytest.fail("a provider was built"))
    terminal = ScriptedTerminal(["hola"])
    with pytest.raises(HarnessError, match=r"To try again, run: ai-harness login$"):
        app.run_chat(_chat_args(), terminal)
    assert ran == [1] and terminal.shown == []


def test_a_first_run_without_a_terminal_opens_nothing(cli, monkeypatch):
    monkeypatch.setattr(copilot_probe, "main", lambda *a: pytest.fail("the probe ran"))
    code, _, err = cli("login")  # pytest's input is not a console
    assert code == 1
    assert "needs a person at a terminal: run `ai-harness login` in one" in err


def test_the_mock_says_it_is_synthetic_on_the_opening_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("COLUMNS", "10000")
    terminal = ScriptedTerminal(["/exit"])
    assert app.run_chat(_chat_args(), terminal) == 0
    assert MOCK_SAID in terminal.shown
    assert "nothing leaves this computer" in MOCK_SAID


def test_no_message_a_user_sees_names_developer_tools():
    """The sign-in, the conversation's first run and the provider's own advice speak plainly:
    no recording tool, no file of hand-written locators (those stay in the probe's output)."""
    from harness.providers import copilot_web

    for text in (first_time.INTRO, first_time.NO_TERMINAL, app.FIRST_RUN, app.NOT_READY,
                 copilot_web.NO_EDITOR_ADVICE):
        assert "codegen" not in text and "candidates.json" not in text and "measure" not in text
