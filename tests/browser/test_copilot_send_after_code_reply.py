"""Without a measurement, a conversation whose last reply is a code widget (a read-only code
viewer larger than the editor, with its own 1-pixel textarea): the next question is typed
into the message box, never into the widget, and is sent once. Only the synthetic page."""

from __future__ import annotations

import pytest

from tests.browser.test_copilot_collapsed_turn import _home
from tests.browser.test_copilot_provider import new_session, prompts_in, session_row

pytestmark = pytest.mark.edge


def test_a_question_after_a_code_widget_reply_is_typed_into_the_message_box(
        cli, copilot_app, tmp_path, data_dir):
    env = _home(copilot_app, tmp_path, data_dir, ids="1", clamp="css", code="1")
    session_id = new_session(cli, env)
    first = 'Crea un plan\n{"plan": "ZQX-END-1"}'
    code, out, err = cli("ask", session_id, first, **env)
    assert code == 0, err
    assert out.strip().startswith("```json\n") and "ZQX-END-1" in out

    second = "segunda ZQX-END-2"
    code, out, err = cli("ask", session_id, second, **env)
    assert code == 0, err
    assert "ZQX-END-2" in out
    # Exactly the two questions: the widget's textarea was never typed into (any change to it
    # reaches the server as an extra prompt), and nothing was resent.
    assert [p.prompt for p in copilot_app.prompts] == [first, second]
    assert prompts_in(copilot_app, session_row(data_dir, session_id)[1]) == [first, second]
