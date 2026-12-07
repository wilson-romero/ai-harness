"""`ai-harness login` without Edge: which path it takes, the default address and the message
for a missing measurement (change login-first-time)."""

from __future__ import annotations

import shutil

import pytest

import harness.browser.login as login_module
from harness import user_settings
from harness.probe import first_time
from harness.providers.copilot_ui import MeasurementError, load_measurement, measurement_path
from tests.conftest import NO_COPILOT_URL, REPO_ROOT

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
