"""Without a measurement, on the landing variant (app-home.html) when the page virtualises its
list: only the newest turns stay in the page, older ones are removed when a question is added
and put back as new elements when scrolled to. The new question and its reply are told by
identity (not on the page before sending), never by a count or the position of a removed
turn. Also a start-up where the first tab is replaced by another on the same host. Only the
synthetic page."""

from __future__ import annotations

import asyncio

import pytest

from tests.browser.test_copilot_collapsed_turn import _home, harness_prompt
from tests.browser.test_copilot_provider import new_session, prompts_in, session_row
from tests.browser.test_copilot_turn_speed import Talk
from tests.copilot_app import make_reply

pytestmark = pytest.mark.edge


@pytest.mark.parametrize("page", [{"keep": "1"}, {"keep": "2"}, {"keep": "1", "remount": "1"}],
                         ids=["keep-1", "keep-2", "keep-1-remount"])
def test_three_questions_in_a_virtualised_list_each_get_their_one_character_reply(
        cli, copilot_app, tmp_path, data_dir, page):
    params = {"ids": "1", "clamp": "css", "short": "1"} | page
    env = _home(copilot_app, tmp_path, data_dir, **params)
    session_id = new_session(cli, env)
    sent = []
    for n in (1, 2, 3):
        prompt = harness_prompt(n, f"2+2 ZQX-END-{n}")
        assert "4" in prompt  # the reply's one character is also in the question
        code, out, err = cli("ask", session_id, prompt, **env)
        assert code == 0, err
        assert out.strip() == "4"
        sent.append(prompt)
    ref = session_row(data_dir, session_id)[1]
    assert prompts_in(copilot_app, ref) == sent
    assert copilot_app.prompt_count == 3  # none resent


async def test_a_first_tab_replaced_at_start_up_is_used_and_the_question_typed_once(
        copilot_app, data_dir, tmp_path):
    url = copilot_app.url("/home", ui="home", clamp="css", ids="1")
    talk = Talk(data_dir, tmp_path / "edge-profile", url, HARNESS_COPILOT_REUSE_TAB="off")
    replaced: list = []
    started: list = []

    async def sign_in_replaces(first) -> None:
        # As an automatic sign-in at start-up: another tab opens on the same host and the
        # first one closes before anything is typed.
        other = await first.context.new_page()
        replaced.append(other)
        await other.goto(url)
        await first.close()

    def on_page(new_page) -> None:
        if not started:
            started.append(new_page)
            asyncio.get_running_loop().create_task(sign_in_replaces(new_page))

    try:
        async with talk:
            talk.provider._held.context.on("page", on_page)
            session_id = talk.session()
            prompt = "hola ZQX-END-5"
            response = await talk.ask(session_id, prompt)
            assert make_reply(prompt) in response.text
            assert copilot_app.prompt_count == 1  # typed once
            assert talk.page() is replaced[0]
    finally:
        talk.conn.close()

