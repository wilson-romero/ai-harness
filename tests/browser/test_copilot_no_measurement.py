"""Both variants of the page with the same code and nothing to configure: the measured one
(A: app.html at /app, as the synthetic `ui.json` describes it) and the landing shape (B:
app-home.html at /home: Spanish labels, a "Nuevo" entry no rule needs, a send button that
appears only after typing), each with and without a measurement, and a measurement of A while
the page shows B. Without a usable measurement only the person's own questions reach the page:
the controls are found on it and the turns are learned from the first question."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.providers.copilot_defaults import learned_path, load_learned
from harness.providers.copilot_ui import measurement_path
from tests.browser.test_copilot_provider import new_session, prompts_in, session_row, write_ui
from tests.copilot_app import SyntheticCopilot

pytestmark = pytest.mark.edge

# What the probe would measure on variant B.
HOME_UI = {
    "locators": {
        "composer": {"css": ".box"},
        "send_with": "enter",
        "user_turn": {"css": ".mine"},
        "assistant_turn": {"css": ".bubble:not(.mine)"},
    },
    "conversation_ref": {"kind": "path_segment", "index": 2, "prefix": ["chat", "conversation"]},
    "end_signal": {"name": "text_stable", "window_ms": 1000},
}
PAGES = {"A": ("/app", {}), "B": ("/home", {"ui": "home"})}


def _env(app: SyntheticCopilot, tmp_path: Path, data_dir: Path, variant: str) -> dict[str, str]:
    path, params = PAGES[variant]
    return {
        "HARNESS_DATA_DIR": str(data_dir),
        "HARNESS_PROVIDER": "copilot_web",
        "HARNESS_COPILOT_URL": app.url(path, **params),
        "HARNESS_EDGE_PROFILE": str(tmp_path / "edge-profile"),
        "HARNESS_REQUEST_TIMEOUT_S": "60",
        "HARNESS_TEST_HEADLESS": "1",
        "HARNESS_CONCISE_ANSWERS": "off",
    }


def _clean(out: str, err: str) -> None:
    for text in (out, err):
        assert "codegen" not in text and "candidates.json" not in text


@pytest.mark.parametrize("measured", [True, False], ids=["ui.json", "no-ui.json"])
@pytest.mark.parametrize("variant", ["A", "B"])
def test_a_conversation_on_each_variant(cli, copilot_app, tmp_path, data_dir, variant, measured):
    env = _env(copilot_app, tmp_path, data_dir, variant)
    if measured:
        write_ui(data_dir, **(HOME_UI if variant == "B" else {}))
    first = new_session(cli, env)
    code, out, err = cli("ask", first, "primera ZQX-END-1", **env)
    assert code == 0, err
    assert "ZQX-END-1" in out
    assert [p.prompt for p in copilot_app.prompts] == ["primera ZQX-END-1"]  # no test prompt
    _clean(out, err)
    ref = session_row(data_dir, first)[1]
    assert ref  # the conversation was bound from the address

    code, out, err = cli("ask", first, "segunda ZQX-END-2", **env)
    assert code == 0, err
    assert "ZQX-END-2" in out
    assert prompts_in(copilot_app, ref) == ["primera ZQX-END-1", "segunda ZQX-END-2"]

    # A new conversation, with no new-conversation control: the configured address.
    other = new_session(cli, env, "T")
    code, out, err = cli("ask", other, "otra ZQX-END-3", **env)
    assert code == 0, err
    assert "ZQX-END-3" in out
    assert session_row(data_dir, other)[1] not in (None, ref)
    assert copilot_app.prompt_count == 3 and len(copilot_app.conversations) == 2
    _clean(out, err)
    # Learned only without a measurement; a measurement that fits the page is used as it is.
    assert learned_path(data_dir).exists() is not measured
    if not measured:
        learned = load_learned(data_dir)
        assert learned.user_turn and learned.assistant_turn and learned.conversation_ref


def test_a_measurement_of_the_other_variant_falls_back_to_the_page(cli, copilot_app, tmp_path,
                                                                    data_dir):
    """Measured on A, signed in with an account that shows B: the stale locators never make
    the question fail; it finds its controls on the page, quietly."""
    write_ui(data_dir)
    env = _env(copilot_app, tmp_path, data_dir, "B")
    session_id = new_session(cli, env)
    code, out, err = cli("ask", session_id, "cambio ZQX-END-7", **env)
    assert code == 0, err
    assert "ZQX-END-7" in out
    assert [p.prompt for p in copilot_app.prompts] == ["cambio ZQX-END-7"]
    assert err == ""
    assert measurement_path(data_dir).exists()  # the measurement is kept for its own page
