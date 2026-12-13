"""The browser tools without a browser (browser-tool): the read's text and handles from a
page snapshot, the refusals of addresses, the plan's kinds and the result budget."""

from __future__ import annotations

import pytest

from harness.browser.page_text import (
    READ_MAX_CHARS,
    READ_PAGE_CHARS,
    Handles,
    collapse,
    compose,
    shown_url,
)
from harness.browser_tab import BrowserTab, BrowserToolError, check_url, css_selector, typed_text
from harness.browser_server import (
    KEY_WARNING,
    TOOLS,
    box_rows,
    browser_setting,
    key_warns,
    with_browser,
)
from harness.mcp.loop import MAX_LOOP_ACTIONS
from harness.mcp.config import RESERVED_SERVER_NAMES, LoadedConfig
from harness.mcp.loop import STEP_SEND_MAX_BYTES, results_block
from harness.mcp.plan import Plan, Refusal, read_plan
from harness.mcp.plan_prompt import BROWSER_RULE, build_catalogue, loop_rules
from harness.mcp.plan_run import PlanReport, StepResult
from tests.plan_support import plan_reply

NONCE = "0123456789abcdef"


async def _nothing():
    raise AssertionError("no browser in a unit test")


def config(actions: bool = True) -> LoadedConfig:
    return with_browser(LoadedConfig(None), BrowserTab(_nothing), actions=actions)


def snapshot(text: str, elements: list[dict], scope: str = "main") -> dict:
    return {"title": "Fake  Mail\n- Inbox", "url": "https://mail.example.org/inbox?token=x#m1",
            "scope": scope, "text": text, "elements": elements}


def link(name: str, selector: str) -> dict:
    return {"role": "link", "name": name, "value": None, "selector": selector}


# -- the read's text ------------------------------------------------------------------------------


def test_compose_collapses_blanks_and_numbers_the_elements():
    handles = Handles()
    text = compose(snapshot("\n\n  Hello   world \n\n\n\nSecond\tline  \n", [
        link("Inbox", "#a"), {"role": "textbox", "name": "Signature", "value": "",
                              "selector": "#sig"}]), handles)
    assert text.split("\n") == [
        "page: Fake Mail - Inbox — https://mail.example.org/inbox",
        "text of the main region:",
        "Hello world", "", "Second line",
        "interactive elements visible (2); pass the handle (e12) to browser.click or "
        "browser.type:",
        'e1 link "Inbox"', 'e2 textbox "Signature" value=""']
    assert handles.targets["e2"] == {"selector": "#sig", "role": "textbox", "name": "Signature"}


def test_a_selector_keeps_its_handle_between_reads_until_the_page_navigates():
    handles = Handles()
    compose(snapshot("x", [link("A", "#a"), link("B", "#b")]), handles)
    again = compose(snapshot("x", [link("B", "#b"), link("C", "#c")]), handles)
    assert 'e2 link "B"' in again and 'e3 link "C"' in again
    handles.reset()
    assert handles.targets == {}
    after = compose(snapshot("x", [link("B", "#b")]), handles)
    assert 'e4 link "B"' in after  # never a number that meant another element before


def test_a_long_element_list_is_cut_with_a_count():
    elements = [link(f"Message {n}", f"#m{n}") for n in range(200)]
    text = compose(snapshot("x", elements), Handles())
    assert 'e40 link "Message 39"' in text and "e41 " not in text
    assert "[160 more interactive elements not listed;" in text


def test_a_big_page_comes_in_parts_under_the_limit():
    body = "HEAD " + "palabra " * 10_000 + "TAIL"
    text = compose(snapshot(body, [link("Inbox", "#a")]), Handles())
    assert len(text) <= READ_PAGE_CHARS < READ_MAX_CHARS
    assert "HEAD" in text and "TAIL" not in text and 'e1 link "Inbox"' in text
    assert "[cut: showing characters 0-" in text and "call browser.read with offset" in text


def test_the_url_shown_has_no_query_or_fragment():
    assert shown_url("https://mail.example.org/owa/?path=/mail/inbox#x") == \
        "https://mail.example.org/owa/"
    assert shown_url("about:blank") == "about:"
    assert collapse(" a   b \n\n\n c ") == "a b\n\nc"


# -- addresses and texts -------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["file:///etc/hosts", "javascript:alert(1)", "ftp://h/x",
                                 "https:///nohost", "data:text/html,x"])
def test_only_http_and_https_open(url):
    with pytest.raises(BrowserToolError) as refused:
        check_url(url, ())
    assert refused.value.code == "bad_url"


def test_the_providers_chat_origin_never_opens():
    chat = ("copilot.example.org",)
    for url in ("https://COPILOT.example.org/chat?x=1", "http://copilot.example.org:8080/",
                "https://copilot.cloud.microsoft/chat"):  # a known chat host, whatever is set
        with pytest.raises(BrowserToolError) as refused:
            check_url(url, chat)
        assert refused.value.code == "provider_origin"
    assert check_url("https://mail.example.org/", chat) == "https://mail.example.org/"


# Assembled at run time: no versioned line holds an address with a user part.
AT = "@"


@pytest.mark.parametrize("url", [f"https://user{AT}mail.example.org/",
                                 f"https://u:p{AT}mail.example.org/",
                                 f"https://mail.example.org{AT}evil.example.net/"])
def test_s4_an_address_with_a_user_part_never_opens(url):
    with pytest.raises(BrowserToolError) as refused:
        check_url(url, ())
    assert refused.value.code == "bad_url"


def test_s4_the_open_box_shows_the_host_after_idna_and_when_it_leaves():
    rows = box_rows("open", {"url": "https://bücher.example/x"}, None, None,
                    tab_url="https://mail.example.org/inbox")
    assert "host:    xn--bcher-kva.example (leaves mail.example.org)" in rows
    same = box_rows("open", {"url": "https://mail.example.org/settings"}, None, None,
                    tab_url="https://mail.example.org/inbox")
    assert "host:    mail.example.org" in same


@pytest.mark.parametrize("given", ["button >> nth=0", "xpath=//a", "text=Send", "css=#a",
                                   "internal:role=button", "//button", "nth=0", "id=x"])
def test_m1_only_plain_css_is_a_selector(given):
    with pytest.raises(BrowserToolError) as refused:
        css_selector(given)
    assert refused.value.code == "bad_selector"
    assert css_selector("#f > button:nth-of-type(1)") == "css=#f > button:nth-of-type(1)"
    assert css_selector("a[href='x=1']") == "css=a[href='x=1']"
    assert css_selector("li:first-child a") == "css=li:first-child a"


def test_m3_keys_that_can_send_warn_in_the_box():
    assert all(key_warns(key) for key in ("Enter", "Control+Enter", "Meta+Enter", "a", "7"))
    assert not any(key_warns(key) for key in ("Escape", "Tab", "Control+S", "ArrowDown"))
    rows = box_rows("press", {"key": "Escape"}, None, None)
    assert "focus:   the page itself (no element has the focus)" in rows
    assert KEY_WARNING not in rows


def test_the_loop_caps_browser_actions():
    assert MAX_LOOP_ACTIONS == 20


def test_the_two_character_escape_is_a_line_break_and_the_box_shows_every_line():
    assert typed_text("Sam Example\\nSynthetic Team") == "Sam Example\nSynthetic Team"
    rows = box_rows("type", {"target": "e6", "text": "Sam\\nTeam"}, None, "Settings — x")
    assert rows[-3:] == ["text:    8 characters, 2 line(s), exactly (it replaces what the "
                         "field holds):", "  | Sam", "  | Team"]


def test_the_switch_and_the_reserved_name():
    assert browser_setting({"HARNESS_BROWSER": "on"}) and not browser_setting({})
    assert not browser_setting({"HARNESS_BROWSER": "yes"})
    assert "browser" in RESERVED_SERVER_NAMES


# -- the catalogue and the plan -------------------------------------------------------------------


def test_the_catalogue_offers_the_actions_to_the_agent_only():
    agent = build_catalogue(config(), writes=True)
    assert agent.offered_actions == 4 and agent.offered_writes == 0
    assert BROWSER_RULE in loop_rules(NONCE, agent)
    plan_mode = build_catalogue(config(actions=False), writes=False)
    assert [line.split("(")[0] for line in plan_mode.lines] == ["browser.find", "browser.read"]
    assert BROWSER_RULE not in loop_rules(NONCE, plan_mode)


def _read(*steps) -> Plan | Refusal:
    return read_plan(plan_reply(*steps, nonce=NONCE), nonce=NONCE, config=config())


def _step(ident, tool, **args):
    return {"id": ident, "server": "browser", "tool": tool, "args": args}


def test_a_plan_of_actions_holds_actions_only_and_a_read_runs_by_rule():
    plan = _read(_step("t", "type", target="e6", text="a\\nb"), _step("s", "click", target="e7"))
    assert isinstance(plan, Plan) and plan.acts and plan.writes and not plan.runs
    assert [step.kind for step in plan.steps] == ["action", "action"]
    mixed = _read(_step("r", "read"), _step("c", "click", target="e1"))
    assert isinstance(mixed, Refusal) and mixed.reason == "mixed_plan"
    read = _read(_step("r", "read", selector="pre.signature"))
    assert isinstance(read, Plan) and read.by_rule and read.first_free is None
    newline = _read(_step("t", "type", target="e6", text="a\nb"))
    assert isinstance(newline, Refusal)


def test_a_page_read_has_its_own_budget_in_the_next_turn():
    plan = _read(_step("r", "read"))
    page = "x" * 11_000
    report = PlanReport("p", "completed", (StepResult(1, "r", "browser", "read", "completed",
                                                      text=page, result_bytes=len(page)),))
    block = results_block(report, plan)
    assert block.omitted == 0 and len("".join(block.lines)) > STEP_SEND_MAX_BYTES
    assert TOOLS["read"].auto_read and TOOLS["open"].operation == "write"
