"""What the probe's `speed` step says about one end-signal send (copilot-turn-speed, tasks
section 11): why it did not settle, which signal stayed in which state, what kept changing,
and the cheaper end of a send whose content stopped changing. Pure functions on sampled
sequences; no browser.
"""

from __future__ import annotations

import argparse
import json

import pytest

from harness.providers.copilot_ui import Locators
from tests.browser.test_copilot_probe import load_probe
from tests.conftest import REPO_ROOT

SYNTHETIC = REPO_ROOT / "tests" / "fixtures" / "copilot_ui" / "ui.json"


@pytest.fixture(scope="module")
def probe():
    return load_probe()


def locators() -> Locators:
    return Locators.model_validate(json.loads(SYNTHETIC.read_text(encoding="utf-8"))["locators"])


def sample(probe, t, *, text="", marker="END", stop=False, reply=None, turns=1, done=None,
           busy=None, send_ready=None, changed=None, turn=True):
    """One sample built as `sample_send` builds it: hashes and lengths, never the text."""
    content = probe.content_up_to(text, marker)
    reply = text if reply is None else reply
    return probe.Sample(
        t_ms=t, turn=turn, digest=probe.text_hash(text) if turn else None,
        content_digest=probe.text_hash(content) if turn else None,
        has_text=bool(text.strip()), has_marker=marker in text, stop_visible=stop,
        send_ready=(not stop) if send_ready is None else send_ready, done=done, busy=busy,
        reply_digest=probe.text_hash(reply) if turn else None, turns=turns,
        text_len=len(text), content_len=len(content), reply_len=len(reply), changed=changed)


def ticking(probe, *, until_s, every_ms=500, reply_ticks=True, start=None):
    """A reply that ends at 1 s, then a counter after the marker that ticks forever."""
    out = [sample(probe, 0, stop=True, text="a"), sample(probe, 500, stop=True, text="a b")]
    for n, t in enumerate(range(1000, int(until_s * 1000) + 1, every_ms)):
        text = f"a b END tick{n}"
        out.append(sample(probe, t, text=text, reply=text if reply_ticks else "a b END",
                          changed="span" if n else None))
    return out


# -- --only: the chosen end-signal prompts, nothing else ---------------------------------------


def test_only_takes_numbers_of_the_fixed_prompts(probe):
    assert probe.only_arg("5,6") == (4, 5)
    assert probe.only_arg("6, 5,6") == (5, 4)  # the order given, each once
    for bad in ("", "0", "7", "a", "5;6", "-1", "5,,6"):
        with pytest.raises(argparse.ArgumentTypeError):
            probe.only_arg(bad)
    args = probe.build_parser().parse_args(["speed", "--only", "5,6"])
    assert args.only == (4, 5)


def test_a_prompt_of_its_own_is_still_refused(probe):
    """`--only` chooses among the fixed prompts by number; any text is refused."""
    with pytest.raises(SystemExit):
        probe.build_parser().parse_args(["speed", "--only", "Responde con OK"])
    with pytest.raises(SystemExit):
        probe.build_parser().parse_args(["speed", "--only", "5", "extra prompt"])


def test_the_sends_of_an_only_run(probe):
    assert probe.only_sends((4, 5), rounds=1) == 2
    assert probe.only_sends((4, 5), rounds=2) == 4
    assert probe.only_sends((0,), rounds=1) == 1


def test_an_only_run_never_writes_ui_json(probe):
    """A diagnostic run measures fewer sends than a rule needs: it never proposes one, and
    never removes what a full run wrote."""
    result = {"only": [5, 6], "end_sends": [{}, {}], "end_sends_planned": 2,
              "fast_end_candidate": {"signal": "stop_hidden", "confirm_ms": 500}, "arms": {}}
    probe.finish_speed(result)
    assert result["write"] == {} and result["complete"] is True and result["missing"] == []
    result = {"only": [5, 6], "end_sends": [{}], "end_sends_planned": 2, "arms": {}}
    probe.finish_speed(result)
    assert result["complete"] is False and result["missing"] == ["end_sends"]  # control


# -- the cheaper end of a send ------------------------------------------------------------------


def test_decoration_after_the_marker_ends_the_send(probe, monkeypatch):
    monkeypatch.setattr(probe, "DECORATION_GIVE_UP_S", 3.0)
    early = ticking(probe, until_s=3.5)
    assert probe.gave_up(early, confirmed=True) is None  # content stable 2.5 s: not yet
    late = ticking(probe, until_s=4.5)
    assert probe.gave_up(late, confirmed=True) == "decoration"


def test_a_reply_that_simply_stopped_is_left_to_settle(probe, monkeypatch):
    """Control: nothing after the marker changes, so this is `settled`'s case, never called
    decoration, however long the content has been stable."""
    monkeypatch.setattr(probe, "DECORATION_GIVE_UP_S", 3.0)
    quiet = [sample(probe, 0, stop=True, text="a")] + [
        sample(probe, t, text="a b END") for t in range(1000, 6001, 500)]
    assert probe.gave_up(quiet, confirmed=True) is None


def test_content_still_changing_is_never_decoration(probe, monkeypatch):
    monkeypatch.setattr(probe, "DECORATION_GIVE_UP_S", 3.0)
    growing = [sample(probe, t, text="b" * (t // 500) + " END") for t in range(0, 6001, 500)]
    assert probe.gave_up(growing, confirmed=True) is None


def test_a_quiet_turn_without_the_marker_ends_the_send(probe, monkeypatch):
    monkeypatch.setattr(probe, "QUIET_GIVE_UP_S", 4.0)
    still = [sample(probe, 0, stop=True, text="card")] + [
        sample(probe, t, text="card") for t in range(500, 5001, 500)]
    assert probe.gave_up(still, confirmed=True) == "quiet"
    assert probe.gave_up(still, confirmed=False) is None  # never left the editor: not quiet
    assert probe.gave_up(still[:-3], confirmed=True) is None  # not long enough


def test_a_turn_without_the_marker_that_still_grows_or_is_busy_is_not_quiet(probe, monkeypatch):
    monkeypatch.setattr(probe, "QUIET_GIVE_UP_S", 4.0)
    growing = [sample(probe, t, text="x" * (1 + t // 500)) for t in range(0, 6001, 500)]
    assert probe.gave_up(growing, confirmed=True) is None
    busy = [sample(probe, t, text="card", stop=True) for t in range(0, 6001, 500)]
    assert probe.gave_up(busy, confirmed=True) is None
    region = [sample(probe, t, text="card", busy="true") for t in range(0, 6001, 500)]
    assert probe.gave_up(region, confirmed=True) is None


def test_ending_on_decoration_leaves_early_semantics_alone(probe, monkeypatch):
    """The rule analysis of a send that ended on decoration is the one of the same samples:
    a counter the provider also reads keeps every rule from being met (never early, never
    valid), and one it does not read leaves the rules met."""
    monkeypatch.setattr(probe, "DECORATION_GIVE_UP_S", 3.0)
    read = probe.analyse_fast(ticking(probe, until_s=4.5), locators())
    assert all(not r["met"] and not r["early"] for r in read["rules"].values())
    unread = probe.analyse_fast(ticking(probe, until_s=4.5, reply_ticks=False), locators())
    assert unread["rules"]["stop_hidden+500"]["met"] is True
    assert unread["rules"]["stop_hidden+500"]["early"] is False


# -- what one send says ---------------------------------------------------------------------------


def test_the_detail_names_what_kept_changing_after_the_marker(probe):
    samples = ticking(probe, until_s=12)
    samples[-1].ended = "deadline"
    detail = probe.end_detail(samples, locators(), prompt=5, mode="auto", before=1)
    assert detail["end"] == "deadline" and detail["end_ms"] == 12000
    assert detail["where"] == "after the marker"
    assert detail["text_last_change_ms"] == 12000
    assert detail["content_last_change_ms"] == 1000
    assert detail["reply_last_change_ms"] == 12000
    assert detail["changes_last_10s"] >= 19
    assert detail["changed"] == {"path": "span", "control": False, "live": False, "at_ms": 12000}
    assert detail["marker"]["read_turn"] is True
    assert detail["signals"]["stop_visible"] == {"final": False, "last_change_ms": 1000}
    assert detail["signals"]["done"] == {"final": None, "last_change_ms": None}
    assert detail["turns"] == {"before": 1, "end": 1, "min": 1, "max": 1}
    assert detail["rules"]["stop_hidden+500"] == "done, but the provider's text never held still"


def test_the_detail_of_a_turn_without_the_marker(probe):
    samples = [sample(probe, 0, stop=True, text="", turns=1, turn=False),
               sample(probe, 500, stop=True, text="card", turns=3),
               sample(probe, 1000, text="card", turns=3), sample(probe, 1600, text="card", turns=3)]
    samples[-1].ended = "quiet"
    samples[-1].marker_elsewhere = 1
    detail = probe.end_detail(samples, locators(), prompt=6, mode="auto", before=1)
    assert detail["where"] == "no marker in the read turn"
    assert detail["marker"] == {"read_turn": False, "other_turns": 1, "other_hyphens": False}
    assert detail["turns"] == {"before": 1, "end": 3, "min": 1, "max": 3}
    assert detail["rules"]["stop_hidden+500"] == "fired, but no marker in the read turn at the end"


@pytest.mark.parametrize("steps, why", [
    ([(0, False), (500, False), (1000, False)], "never busy with the reply on the page"),
    ([(0, True), (500, True), (1000, True)], "busy, never done after"),
    ([(0, True), (500, False), (1800, False)], "met"),
])
def test_each_rule_says_why_it_was_or_was_not_met(probe, steps, why):
    samples = [sample(probe, t, stop=stop, text="a END") for t, stop in steps]
    truth = probe.stable_since(samples, "reply_digest")
    assert probe.fast_why(samples, "stop_hidden", 500, truth) == why


def test_a_signal_that_can_never_be_read_says_so(probe):
    samples = [sample(probe, t, text="a END") for t in (0, 500, 1000)]  # done is None
    assert probe.fast_why(samples, "done_control", 500, 0.0) == "never readable"


def test_an_early_rule_says_why(probe):
    s = [sample(probe, 0, stop=True, text="a END"), sample(probe, 100, text="a END"),
         sample(probe, 700, text="a END"), sample(probe, 900, stop=True, text="a END"),
         sample(probe, 1000, text="a END"), sample(probe, 5000, text="a END")]
    analysis = probe.analyse_fast(s, locators())
    assert analysis["rules"]["stop_hidden+500"]["early"] is True
    assert probe.early_why(s, "stop_hidden", 500, analysis["truth_ms"], None) == \
        "busy again after it fired"


@pytest.mark.parametrize("raw, kept", [
    ("div/section[region]/span", "div/section[region]/span"),
    ("(the turn itself)", "(the turn itself)"),
    ("cib-message/x", "cib-message/x"),
    ("div/span Hello", "<unsafe>"),
    ("div/span[Hola]", "<unsafe>"),
    ("div/span[hola]", "<unsafe>"),  # a role the page made up: not of the ARIA list
    ("div/section[log]/span[status]", "div/section[log]/span[status]"),
    ("/".join(["div"] * 9), "<unsafe>"),
    (None, None),
    (42, "<unsafe>"),
])
def test_only_a_structural_path_from_the_page_is_kept(probe, raw, kept):
    assert probe.safe_path(raw) == kept


def test_the_summary_says_why_each_send_did_not_settle_and_holds_no_text(probe):
    samples = ticking(probe, until_s=12)
    samples[-1].ended = "decoration"
    detail = probe.end_detail(samples, locators(), prompt=5, mode="auto", before=1)
    result = {"end_sends": [{"detail": detail}], "end_sends_planned": 1, "only": [5],
              "sends_used": 1, "sends_planned": 1, "fast_rules": {}, "arms": {}}
    text = "\n".join(probe.speed_lines(result))
    assert "end send 1 (prompt 5, auto): decoration at 12.0 s" in text
    assert "after the marker" in text and "span" in text
    assert "stop_hidden: done, but the provider's text never held still" in text
    assert "phase (ms" not in text  # an --only run has no variants to tabulate
    for word in ("tick0", "tick21", "a b END"):
        assert word not in text


# -- the turn the probe reads is the provider's (bugfix/probe-long-prompts) ---------------------


def test_the_probe_finds_the_reply_with_the_providers_own_code(probe):
    """What the probe judges is what the provider reads: the reply is found by the provider's
    function (the first answer after the new user turn), not by a copy or by a count."""
    from harness.providers import copilot_web

    assert probe.reply_turn is copilot_web.reply_turn
    assert not hasattr(probe, "NEW_USER_JS") and not hasattr(probe, "ANSWER_AFTER_JS")
    assert not hasattr(probe, "provider_turn")  # the old second search, now the same one
    # Every read of the reply goes to its element, never to an index (review of b69f6bf).
    assert probe.reply_element is copilot_web.reply_element
    assert probe.holds_control is copilot_web.holds_control


def test_the_long_prompts_go_in_a_conversation_of_their_own(probe):
    """Each round: prompts 1 to 4 in one new conversation, 5 and 6 in another (run C,
    2026-11-29: as the 5th and 6th turns of one conversation they were never read). The
    sends of the smallest run that still writes stay 10."""
    assert probe.END_CONVERSATIONS == ((0, 1, 2, 3), (4, 5))
    flat = [i for group in probe.END_CONVERSATIONS for i in group]
    assert sorted(flat) == list(range(len(probe.SPEED_PROMPTS)))
    assert probe.speed_sends(2, rounds=1, headless=False) == 10
    assert probe.speed_sends(2, rounds=1, headless=False, deep=True) == 12


@pytest.mark.parametrize("raw, kept", [
    ({"level": 0, "name": "div", "attrs": ["aria-busy", "class"], "elements": 2, "chars": 40,
      "assistant_turns": 0},
     {"level": 0, "name": "div", "attrs": ["aria-busy", "class"], "elements": 2, "chars": 40,
      "assistant_turns": 0}),
    ({"level": 2, "name": "section[region]", "attrs": ["data-testid"], "elements": 9,
      "chars": 0, "assistant_turns": 3},
     {"level": 2, "name": "section[region]", "attrs": ["data-testid"], "elements": 9,
      "chars": 0, "assistant_turns": 3}),
    ({"level": 0, "name": "div Hello", "attrs": [], "elements": 1, "chars": 1,
      "assistant_turns": 0},
     {"level": 0, "name": "<unsafe>", "attrs": [], "elements": 1, "chars": 1,
      "assistant_turns": 0}),
    ({"level": 0, "name": "div", "attrs": ["class", "data-x=1", "Title", "a" * 60],
      "elements": 1, "chars": 1, "assistant_turns": 0},
     {"level": 0, "name": "div", "attrs": ["class", "<unsafe>"], "elements": 1, "chars": 1,
      "assistant_turns": 0}),
    ({"level": "0", "name": "div", "attrs": "class", "elements": -1, "chars": 1.5,
      "assistant_turns": None},
     {"level": None, "name": "div", "attrs": ["<unsafe>"], "elements": None, "chars": None,
      "assistant_turns": None}),
    ({"level": 0, "name": "div[madeup]", "attrs": [], "elements": 1, "chars": 1,
      "assistant_turns": 0},
     {"level": 0, "name": "<unsafe>", "attrs": [], "elements": 1, "chars": 1,
      "assistant_turns": 0}),
    ("div", None),
])
def test_only_names_and_counts_of_what_follows_the_user_turn_are_kept(probe, raw, kept):
    assert probe.safe_entry(raw) == kept


def test_a_structure_from_the_page_is_cut_and_checked(probe):
    raw = {"user_turns": 4, "assistant_turns": 4, "new_user_turn": True,
           "after_user": [{"level": 0, "name": "div", "attrs": [], "elements": 1, "chars": 1,
                           "assistant_turns": 0}] * 50, "extra": "text of the page"}
    kept = probe.safe_structure(raw)
    assert set(kept) == {"user_turns", "assistant_turns", "new_user_turn", "after_user"}
    assert len(kept["after_user"]) == probe.STRUCTURE_ENTRIES
    assert probe.safe_structure("text") is None and probe.safe_structure(None) is None
    assert probe.safe_structure({"user_turns": "x", "new_user_turn": "yes"}) == {
        "user_turns": None, "assistant_turns": None, "new_user_turn": None, "after_user": []}


def test_a_send_that_read_no_turn_prints_what_follows_the_user_turn(probe):
    samples = [sample(probe, t, text="", turns=4, turn=False) for t in (0, 500, 1000)]
    samples[-1].ended = "quiet"
    detail = probe.end_detail(samples, locators(), prompt=5, mode="auto", before=4)
    detail["structure"] = probe.safe_structure({
        "user_turns": 4, "assistant_turns": 4, "new_user_turn": True,
        "after_user": [{"level": 0, "name": "div", "attrs": ["aria-busy", "class"],
                        "elements": 3, "chars": 812, "assistant_turns": 0},
                       {"level": 1, "name": "aside[complementary]", "attrs": [],
                        "elements": 12, "chars": 95, "assistant_turns": 0}]})
    text = "\n".join(probe.send_detail_lines(5, detail))
    assert "no new turn was read" in text
    assert "no new turn: user turns 4 (new one found: yes), assistant turns 4" in text
    assert ("after the user turn, level 0: div {aria-busy, class}: 3 elements, 812 chars, "
            "assistant turns in it 0") in text
    assert "level 1: aside[complementary] {}: 12 elements, 95 chars" in text
    del detail["structure"]  # a send that read its turn has none, and prints none
    assert "no new turn:" not in "\n".join(probe.send_detail_lines(5, detail))
