"""A prompt that never left the page (bugfix copilot-unsent-prompt, design D13 of change
copilot-turn-speed) against the synthetic chat.

Seen once on the real page (2026-11-29, reused tab, fast end, the eighth question of one
conversation right after an answer, a machine under load): the provider typed and pressed, no
question appeared on the page, and it waited the whole deadline to report the request
`uncertain`. The page here reproduces the plausible causes, each with a query parameter:
(a) `busy_after_ms`, sending does nothing for a moment after a reply; (b) `remount_ms`, the
editor typed into is a leftover that is then replaced by an empty one; (c) `deaf`, the editor
keeps the prompt and nothing is ever sent; (d) `user_turn_ms`, the question shows late.

The synthetic server is the oracle: it counts every prompt it receives. Headless Edge,
temporary profile, nothing real.
"""

from __future__ import annotations

import time

import pytest

from harness.core.contracts import RequestStatus
from harness.providers import copilot_web
from tests.browser.test_copilot_turn_speed import measured, talk, user_prompts  # noqa: F401
from tests.copilot_app import make_reply

pytestmark = pytest.mark.edge

ENTER = {"composer": {"css": "#synthetic-composer"}, "send_with": "enter",
         "new_conversation": {"css": "#synthetic-new-chat"},
         "user_turn": {"css": "#synthetic-thread .turn.user"},
         "assistant_turn": {"css": "#synthetic-thread .turn.assistant"},
         "stop": {"role": "button", "name": "Stop synthetic reply", "exact": True},
         "response_done_control": {"css": ".synthetic-copy"},
         "login_indicator": {"css": "#synthetic-login-form"},
         "code_language": {"test_id": "synthetic-code-identity"}}


def setup(data_dir, method: str) -> dict[str, str]:
    """The measurement with reuse and the fast end on, sent by the button or by Enter; the
    page's matching parameters."""
    if method == "enter":
        measured(data_dir, locators=ENTER)
        return {"enter": "1"}
    measured(data_dir)
    return {}


def presses(monkeypatch) -> list[float]:
    calls: list[float] = []
    original = copilot_web._Turn.submit

    async def counting(self, composer):
        calls.append(time.monotonic())
        return await original(self, composer)

    monkeypatch.setattr(copilot_web._Turn, "submit", counting)
    return calls


def row(t, request_id) -> tuple:
    return tuple(t.conn.execute("SELECT status, error_code FROM requests WHERE request_id = ?",
                                (str(request_id),)).fetchone())


def session_status(t, session_id: str) -> str:
    return t.conn.execute("SELECT status FROM sessions WHERE session_id = ?",
                          (session_id,)).fetchone()[0]


async def second_question(t, s):
    """The first question answers; the second follows at once on the same tab, while the page
    is still switching back after the first answer."""
    first = await t.ask(s, "uno ZQX-END-1")
    assert first.status is RequestStatus.COMPLETED, first.detail
    started = time.monotonic()
    second = await t.ask(s, "dos ZQX-END-2")
    return second, time.monotonic() - started


# -- (b) the observed case: the editor typed into is replaced by an empty one -----------------


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_a_prompt_lost_with_a_replaced_editor_is_not_sent_within_seconds(
        talk, copilot_app, data_dir, method):
    """The editor shown after the answer is a leftover: the press does nothing, then the page
    replaces it with an empty one. No question appeared, and the editor typed into still holds
    the prompt: it never left. Reported as not sent within seconds, never `uncertain` after
    the whole deadline, the session stays usable and the next question is answered."""
    page = setup(data_dir, method)
    async with talk(copilot_app.url(remount_ms="3000", **page)) as t:
        s = t.session()
        second, took = await second_question(t, s)
        assert second.status is RequestStatus.FAILED, second.detail
        assert row(t, second.request_id) == ("failed", "not_sent")
        assert "not sent" in second.detail and "you can repeat the message" in second.detail
        assert took < 25, took  # the deadline is 40 s
        assert session_status(t, s) == "active"
        assert t.timings[1].outcome == "not_sent"
        third = await t.ask(s, "tres ZQX-END-3")
    assert third.status is RequestStatus.COMPLETED and third.text == make_reply("tres ZQX-END-3")
    assert t.timings[2].path == "reload"  # a tab that did not answer is never reused
    assert user_prompts(copilot_app, t.remote(s)) == ["uno ZQX-END-1", "tres ZQX-END-3"]


# -- (a) sending does nothing for a moment after a reply ----------------------------------------


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_a_page_that_ignores_both_presses_is_not_sent(talk, copilot_app, data_dir,
                                                           monkeypatch, method):
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(busy_after_ms="12000", **page)) as t:
        s = t.session()
        second, took = await second_question(t, s)
    assert second.status is RequestStatus.FAILED and "not sent" in (second.detail or "")
    assert len(calls) == 1 + 2 and took < 25, (len(calls), took)  # one press, one more, no third
    assert copilot_app.prompt_count == 1


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_a_press_lost_for_a_moment_is_repeated_once_and_said(talk, copilot_app, data_dir,
                                                                  monkeypatch, method):
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(busy_after_ms="2500", **page)) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert second.text == make_reply("dos ZQX-END-2")
    assert len(calls) == 1 + 2
    assert any("pressed once more" in w for w in second.warnings), second.warnings
    assert user_prompts(copilot_app, t.remote(s)) == ["uno ZQX-END-1", "dos ZQX-END-2"]


async def test_a_send_control_marked_disabled_is_waited_for_before_pressing(
        talk, copilot_app, data_dir, monkeypatch):
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(busy_after_ms="2500", busy_mark="disabled")) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert len(calls) == 2  # one press per question: the page said when it was ready
    assert not any("pressed once more" in w for w in second.warnings)


async def test_an_editor_replaced_before_the_press_is_filled_again(talk, copilot_app, data_dir,
                                                                    monkeypatch):
    """The page marks the send control disabled while it switches back, then replaces the
    editor: nothing has been sent yet, so the prompt is typed again into the new editor and
    sent once."""
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(remount_ms="2000", busy_mark="disabled")) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert second.text == make_reply("dos ZQX-END-2") and len(calls) == 2
    assert user_prompts(copilot_app, t.remote(s)) == ["uno ZQX-END-1", "dos ZQX-END-2"]


# -- (d) a question that shows late is never taken for a lost one -------------------------------


async def test_a_question_that_shows_late_is_answered_and_never_pressed_again(
        talk, copilot_app, data_dir, monkeypatch):
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(user_turn_ms="6000")) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert len(calls) == 2 and copilot_app.prompt_count == 2


async def test_an_emptied_editor_without_a_question_stays_uncertain_and_ends_early(
        talk, copilot_app, data_dir, monkeypatch):
    """Control of the not-sent rule: the editor empties at once but the question never shows
    in time. The prompt did reach the server here, so this can never be `not sent`: it stays
    `uncertain` and is not resent, and it no longer waits the whole deadline."""
    monkeypatch.setattr(copilot_web, "USER_TURN_WAIT_S", 6.0)
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(user_turn_ms="60000"),
                    HARNESS_REQUEST_TIMEOUT_S="120") as t:
        s = t.session()
        first = await t.ask(s, "uno ZQX-END-1")
        assert first.status is RequestStatus.COMPLETED, first.detail
        started = time.monotonic()
        second = await t.ask(s, "dos ZQX-END-2")
        took = time.monotonic() - started
    assert second.status is RequestStatus.UNCERTAIN, second.detail
    assert "no question appeared" in second.detail and "was not resent" in second.detail
    assert took < 40, took  # the deadline is 120 s
    assert len(calls) == 2  # one press per question, never a second for this one
    assert copilot_app.prompt_count == 2  # it did reach the server
