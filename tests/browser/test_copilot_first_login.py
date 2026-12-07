"""`ai-harness login` on a computer without a measurement: sign-in, then the probe's measurement
(change login-first-time). Only the synthetic chat page; a stand-in presses Enter."""

from __future__ import annotations

import pytest

from harness.probe import copilot_probe, first_time
from harness.providers.copilot_ui import load_measurement, measurement_path
from tests.browser.test_copilot_probe import TENANT_CANARY, make_fast, person_signs_in

pytestmark = pytest.mark.edge


@pytest.fixture
def first_login(cli, data_dir, tmp_path, copilot_app, monkeypatch):
    copilot_app.require_login = True
    copilot_app.login_auto_ms = 500  # the "person" signs in after a while
    make_fast(monkeypatch, copilot_probe, CONVERSATIONS=1, SIZES=(2000,))
    async def signs_in_once(context) -> bool:
        pressed = await person_signs_in(context)
        copilot_app.login_auto_ms = None  # nobody signs in on login-state's empty profile
        return pressed

    monkeypatch.setattr(copilot_probe, "wait_for_person", signs_in_once)
    env = {"HARNESS_COPILOT_URL": copilot_app.url(tenant=TENANT_CANARY),
           "HARNESS_EDGE_PROFILE": str(tmp_path / "edge-profile")}

    def run(answer: str) -> tuple[int, str, str]:
        asked: list[str] = []
        monkeypatch.setattr("builtins.input", lambda text: asked.append(text) or answer)
        code, out, err = cli("login", **env)
        assert len(asked) == 1 and f"at most {first_time.sends_at_most()} fixed" in asked[0]
        return code, out, err

    return run


def test_first_login_signs_in_and_measures(first_login, data_dir, copilot_app):
    code, out, err = first_login("y")
    assert code == 0, out + err
    assert load_measurement(data_dir).complete
    assert 0 < copilot_app.prompt_count <= first_time.sends_at_most()
    assert "ai-harness" in err and "Traceback" not in err


def test_declining_the_measurement_writes_none(first_login, data_dir, copilot_app):
    code, out, err = first_login("n")
    assert code == 0, out + err
    assert not measurement_path(data_dir).exists()
    assert copilot_app.prompt_count == 0
    assert "To measure later, run: ai-harness login" in err
