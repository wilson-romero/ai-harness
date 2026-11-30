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

import asyncio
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


# The exact screen text of `not_sent` (owner's decision of 2026-11-30, D13 limit 3).
NOT_SENT_DETAIL = (
    "probably not sent: the page still holds the prompt and shows no question after two key "
    "presses. Look at the Edge window: if your message is not there, repeat it; if it is "
    "there, do not repeat it (its answer stays in Edge)")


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
async def test_a_prompt_lost_with_a_replaced_editor_stays_uncertain_and_ends_early(
        talk, copilot_app, data_dir, monkeypatch, method):
    """The observed shape: the editor shown after the answer is a leftover, the press does
    nothing, then the page replaces it with an empty one. The editor typed into is out of the
    page: nothing more can be proved about it (review of PR #69, finding 1), so the request is
    `uncertain`, never resent, never `not_sent`, and it says so early instead of waiting the
    whole deadline."""
    monkeypatch.setattr(copilot_web, "USER_TURN_WAIT_S", 6.0)
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(remount_ms="3000", **page)) as t:
        s = t.session()
        second, took = await second_question(t, s)
    assert second.status is RequestStatus.UNCERTAIN, second.detail
    assert "no question appeared" in second.detail and "not sent" not in second.detail
    assert took < 25, took  # the deadline is 40 s
    assert len(calls) == 2  # one press per question: a replaced editor is never pressed again
    assert copilot_app.prompt_count == 1


# -- (a) sending does nothing for a moment after a reply ----------------------------------------


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_a_page_that_ignores_both_presses_is_not_sent(talk, copilot_app, data_dir,
                                                           monkeypatch, method):
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(busy_after_ms="12000", **page)) as t:
        s = t.session()
        second, took = await second_question(t, s)
        await asyncio.sleep(max(0.0, 12.5 - took))  # the third question after the busy time
        assert second.status is RequestStatus.FAILED, second.detail
        assert row(t, second.request_id) == ("failed", "not_sent")
        assert second.detail == NOT_SENT_DETAIL, second.detail
        assert session_status(t, s) == "active"
        assert t.timings[1].outcome == "not_sent"
        third = await t.ask(s, "tres ZQX-END-3")
    assert len(calls) == 1 + 2 + 1 and took < 25, (len(calls), took)  # one more, no third
    assert third.status is RequestStatus.COMPLETED and third.text == make_reply("tres ZQX-END-3")
    assert t.timings[2].path == "reload"  # a tab that did not answer is never reused
    assert user_prompts(copilot_app, t.remote(s)) == ["uno ZQX-END-1", "tres ZQX-END-3"]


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


# -- review of PR #69: the prompt did leave, though nothing showed it at once -----------------
# Each is a control of `not_sent`: the server receives the prompt (or the thread changed), so
# the outcome is never `not_sent`, and nothing is ever sent twice.


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_an_editor_replaced_on_send_with_a_late_question_is_answered(
        talk, copilot_app, data_dir, monkeypatch, method):
    """Finding 1: the page sends, puts a new empty editor in place of the one typed into (which
    keeps the prompt, out of the page) and paints the question 6 s later."""
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(remount_on_send="1", user_turn_ms="6000", **page)) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert second.text == make_reply("dos ZQX-END-2")
    assert len(calls) == 2 and copilot_app.prompt_count == 2


@pytest.mark.parametrize("method", ["button", "enter"])
async def test_a_page_that_holds_the_prompt_while_it_sends_is_answered(
        talk, copilot_app, data_dir, monkeypatch, method):
    """Finding 2: the page sends at once but keeps the prompt in the editor for 6 s with the
    send control disabled and the editor read-only: it is working on it, not ignoring it."""
    calls = presses(monkeypatch)
    page = setup(data_dir, method)
    async with talk(copilot_app.url(hold_ms="6000", **page)) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert len(calls) == 2 and copilot_app.prompt_count == 2


async def test_the_clock_starts_again_after_the_second_press(talk, copilot_app, data_dir,
                                                             monkeypatch):
    """The first press is lost; the second is taken, and the page keeps the prompt 1.5 s
    before it paints the question: the second press gets its own 4 s."""
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(busy_after_ms="2500", hold_ms="1500",
                                    hold_mark="none")) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail
    assert len(calls) == 1 + 2 and copilot_app.prompt_count == 2


async def test_a_question_on_the_page_confirms_the_send(talk, copilot_app, data_dir,
                                                       monkeypatch):
    """The question shows at once and the reply starts 8 s later: the question alone proves
    the prompt left, so the doubt rule never ends it."""
    monkeypatch.setattr(copilot_web, "USER_TURN_WAIT_S", 6.0)
    setup(data_dir, "button")
    async with talk(copilot_app.url(start_ms="8000")) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.COMPLETED, second.detail


@pytest.mark.parametrize("variant", [{"insert_on_send": "user"}, {"insert_on_send": "assistant"},
                                     {"hold_ms": "1000", "hold_post": "0"},
                                     {"mangle_on_send": "1"}],
                         ids=["user-turn-added", "assistant-turn-added", "button-off-a-moment",
                              "editor-text-changed"])
async def test_a_page_that_changed_after_the_press_is_never_not_sent(
        talk, copilot_app, data_dir, monkeypatch, variant):
    """Nothing reaches the server, but after the press the page changed something: a turn
    added above, the send control disabled for a moment, the editor's text changed (same
    length). That is doubt for good: `uncertain`, never pressed again, never `not_sent`."""
    monkeypatch.setattr(copilot_web, "USER_TURN_WAIT_S", 6.0)
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(**variant)) as t:
        s = t.session()
        second, _ = await second_question(t, s)
    assert second.status is RequestStatus.UNCERTAIN, second.detail
    assert "not sent" not in (second.detail or "")
    assert len(calls) == 2  # one press per question
    assert copilot_app.prompt_count == 1


# -- review of PR #69, finding 3: spaces a rich editor stores as no-break spaces ---------------

SPACED = ["def f():\n    return 1", " lead", "end ", "two  spaces\tand a tab"]


@pytest.mark.parametrize("prompt", SPACED, ids=["indented", "leading", "trailing", "inner"])
async def test_a_rich_editor_without_pre_wrap_holds_the_prompt_as_typed(talk, data_dir, prompt):
    """A contenteditable without `white-space: pre-wrap` keeps leading, trailing and repeated
    spaces as no-break spaces; the comparison counts them as the spaces they were."""
    setup(data_dir, "button")
    async with talk() as t:
        page = await t.provider._held.context.new_page()
        await page.set_content('<div id="ed" contenteditable="true"></div>')
        editor = page.locator("#ed")
        await editor.fill(prompt)
        assert await editor.evaluate(copilot_web.EDITOR_HOLDS_JS,
                                     copilot_web.editor_text(prompt))
        assert not await editor.evaluate(copilot_web.EDITOR_HOLDS_JS,
                                         copilot_web.editor_text(prompt + "x"))


async def test_indented_prompts_go_through_the_feed_editor(talk, copilot_app, data_dir):
    from tests.browser.test_copilot_provider import FEED_UI

    measured(data_dir, reuse=False, fast=False, **FEED_UI)
    async with talk(copilot_app.url("/feed")) as t:
        s = t.session()
        for n, text in enumerate(SPACED, 1):
            r = await t.ask(s, f"{text} ZQX-END-{n}" if n != 3 else f"ZQX-END-{n} {text}")
            assert r.status is RequestStatus.COMPLETED, (n, r.detail)
    assert copilot_app.prompt_count == len(SPACED)


# -- the documented limit of `not_sent` (D13, limit 3; re-review of PR #69) --------------------


async def test_limit_a_page_that_holds_a_sent_prompt_unmarked_is_called_probably_not_sent(
        talk, copilot_app, data_dir, monkeypatch):
    """Pinned limit: the page sends at once but keeps the prompt in an editable editor, with the
    send control enabled, ignores presses and shows nothing for 10 s. Nothing on the page tells
    it from a lost press, so at 8 s it is reported `not_sent` though the server has it. The
    owner kept the timing (2026-11-30); the message never claims certainty and says to look in
    Edge before repeating."""
    calls = presses(monkeypatch)
    setup(data_dir, "button")
    async with talk(copilot_app.url(hold_ms="10000", hold_mark="none", hold_ignore="1")) as t:
        s = t.session()
        second, took = await second_question(t, s)
        assert second.status is RequestStatus.FAILED, second.detail
        assert row(t, second.request_id) == ("failed", "not_sent")
    assert second.detail == NOT_SENT_DETAIL
    assert took < 15, took
    assert len(calls) == 1 + 2
    assert copilot_app.prompt_count == 2  # the server did get it: the limit


@pytest.mark.xfail(strict=True, reason=(
    "known duplicate, the same on develop (tasks 17.3): a page that sends, keeps the prompt in "
    "an editable editor with nothing marked and takes a second press sends it twice; nothing "
    "on the page tells it from a lost press"))
async def test_limit_a_page_that_takes_a_second_press_while_it_holds_gets_the_prompt_once(
        talk, copilot_app, data_dir):
    setup(data_dir, "button")
    async with talk(copilot_app.url(hold_ms="6000", hold_mark="none", hold_ignore="0")) as t:
        s = t.session()
        await second_question(t, s)
    assert copilot_app.prompt_count == 2
