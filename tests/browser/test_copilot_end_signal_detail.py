"""Why an end-signal send of the probe's `speed` step did not settle (copilot-turn-speed,
tasks section 11), on the synthetic chat: each candidate cause measured on the real page
(2026-11-28: sends 5 and 6 waited 300 s on a page that looked finished, and no fast-end rule
was met on them) is imitated by a fixture behaviour, and the summary line of the send has to
name it. `--only` reruns chosen fixed prompts without the variants and writes nothing.

Then the provider in the same situations (finding F2 of section 11): what the probe cannot
settle, the provider may also wait for until its deadline, or answer with the wrong turn.
Those are recorded as strict expected failures, the debt they describe.

The synthetic server is the oracle: it counts every prompt and holds every reply.
"""

from __future__ import annotations

import asyncio
import io
import json
from contextlib import redirect_stderr, redirect_stdout

import pytest

from harness.core.contracts import RequestStatus
from harness.providers.copilot_ui import measurement_path
from tests.browser.test_copilot_probe import clean_env, load_probe
from tests.browser.test_copilot_provider import write_ui
from tests.browser.test_copilot_turn_speed import measured, talk  # noqa: F401 (fixture)
from tests.copilot_app import CANARIES, make_reply

pytestmark = pytest.mark.edge

TAB_REUSE = {"questions": 1, "measured_at": "2026-11-28T00:00:00Z"}
# How long the synthetic page waits after the server's answer before it adds the answer's turn
# (`start_ms`): long against the probe's sampling interval (0.1 s), so a state that lasts
# until then is sampled on any machine.
START_MS = 1000


@pytest.fixture
def only(tmp_path, monkeypatch, copilot_app):
    """The probe on a measured synthetic chat, with short waits: a send settles 1.7 s after
    its reply holds still, gives up on decoration after 4 s and on a quiet turn after 5 s, and
    a send that would wait for its deadline stops at 40 s (so a failing run is short)."""
    probe = load_probe()
    data = tmp_path / "data"
    clean_env(monkeypatch, HARNESS_DATA_DIR=str(data), HARNESS_REQUEST_TIMEOUT_S="40",
              HARNESS_EDGE_PROFILE=str(tmp_path / "edge-profile"))
    write_ui(data, stability_window_ms=1000, tab_reuse=TAB_REUSE)
    for name, value in (("STABLE_WINDOWS_MS", (300, 600, 1200)), ("SETTLE_MS", 500),
                        ("LATE_READ_S", 0.5), ("SEND_DEADLINE_S", 40.0),
                        ("DECORATION_GIVE_UP_S", 4.0), ("QUIET_GIVE_UP_S", 5.0)):
        monkeypatch.setattr(probe, name, value)

    def run(url: str, prompts: str, *, enter: str = "\n") -> tuple[int, str, dict | None]:
        monkeypatch.setenv("HARNESS_COPILOT_URL", url)
        monkeypatch.setattr("sys.stdin", io.StringIO(enter))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = probe.main(["speed", "--only", prompts])
        files = sorted((data / "copilot").glob("probe-speed-only-*.json"))
        return code, out.getvalue(), json.loads(files[-1].read_text(encoding="utf-8")) if files else None

    return probe, data, run


def details(result: dict) -> list[dict]:
    return [send["detail"] for send in result["end_sends"]]


def send_lines(out: str, number: int) -> str:
    """The summary lines of one end send: its line and the indented lines under it."""
    lines = out.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"end send {number} "))
    block = [lines[start]]
    for line in lines[start + 1:]:
        if not line.startswith("  "):
            break
        block.append(line)
    return "\n".join(block)


# -- --only -------------------------------------------------------------------------------------


def test_only_sends_the_chosen_prompts_once_and_writes_nothing(only, copilot_app):
    probe, data, run = only
    before = measurement_path(data).read_bytes()
    code, out, result = run(copilot_app.url(), "5,6")
    assert code == 0, out
    assert copilot_app.prompt_count == 2 == result["sends_used"] == result["sends_planned"]
    assert [p.prompt for p in copilot_app.prompts] == [probe.SPEED_PROMPTS[4], probe.SPEED_PROMPTS[5]]
    assert "at most 2 fixed prompts" in out.split("end signals")[0]  # said before sending
    assert result["complete"] is True and result["write"] == {} and result["arms"] == {}
    assert measurement_path(data).read_bytes() == before  # tab_reuse and the rest untouched
    assert not list((data / "copilot").glob("ui-*.json"))
    assert not list((data / "copilot").glob("probe-speed-[0-9]*.json"))  # never read as a full run
    assert "ui.json: not written (--only" in out
    assert [d["end"] for d in details(result)] == ["settled", "settled"]
    assert [d["prompt"] for d in details(result)] == [5, 6]
    assert "end send 1 (prompt 5, auto): settled" in out
    assert "end send 2 (prompt 6, auto): settled" in out
    for canary in (*CANARIES, "127.0.0.1", "word1"):
        assert canary not in out
        assert canary not in json.dumps(result)


def test_only_without_the_persons_enter_sends_nothing(only, copilot_app):
    probe, data, run = only
    code, out, result = run(copilot_app.url(), "5,6", enter="")
    assert code != 0 and copilot_app.prompt_count == 0
    assert "at most 2 fixed prompts" in out and "not confirmed: nothing was sent" in out


# -- the candidate causes, named ---------------------------------------------------------------


def test_a_counter_after_the_marker_ends_the_send_as_decoration(only, copilot_app):
    """Text after the marker that changes every 300 ms: the turn never holds still for the
    longest window, so the send never settles. It ends 4 s after the content up to the marker
    stopped changing, and says that the change is after the marker, in which element, and
    that the provider's read changes too (so no rule can be met)."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(tick_ms="300"), "1")
    assert code == 0, out
    (d,) = details(result)
    assert d["end"] == "decoration" and d["end_ms"] < 15000
    assert d["where"] == "after the marker" and d["marker"]["read_turn"] is True
    assert d["changed"]["path"] == "span" and d["changed"]["control"] is False
    assert d["end_ms"] - d["reply_last_change_ms"] < 1000  # the provider reads the counter
    assert d["end_ms"] - d["content_last_change_ms"] >= 4000
    assert d["rules"]["stop_hidden+500"] == "done, but the provider's text never held still"
    assert all(not r["met"] for r in result["end_sends"][0]["rules"].values())
    block = send_lines(out, 1)
    assert "decoration at" in block and "after the marker" in block and "span" in block
    assert "stop_hidden: done, but the provider's text never held still" in block


def test_without_the_cheaper_end_the_counter_page_waits_for_the_deadline(only, copilot_app,
                                                                         monkeypatch):
    """Control, and the owner's observation reproduced (2026-11-28, send 5): a page that looks
    finished, a send that never settles, and the probe waiting until its deadline."""
    probe, data, run = only
    monkeypatch.setattr(probe, "DECORATION_GIVE_UP_S", 1000.0)
    monkeypatch.setattr(probe, "SEND_DEADLINE_S", 12.0)
    code, out, result = run(copilot_app.url(tick_ms="300"), "1")
    (d,) = details(result)
    assert d["end"] == "deadline" and d["end_ms"] >= 12000
    assert d["where"] == "after the marker"
    assert "end send 1 (prompt 1, auto): deadline at" in out


def test_a_ticking_control_is_named_and_the_rules_stay_honest(only, copilot_app):
    """The same counter as the label of a button: the provider skips controls, so its read
    holds still and the rules are met and not early; the probe's own read of the turn, which
    includes control labels, is what never settled."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(tick_ms="300", tick_in="control"), "1")
    assert code == 0, out
    (d,) = details(result)
    assert d["end"] == "decoration"
    assert d["changed"]["path"] == "button" and d["changed"]["control"] is True
    assert d["end_ms"] - d["reply_last_change_ms"] >= 4000  # the provider's read held still
    rule = result["end_sends"][0]["rules"]["stop_hidden+500"]
    assert rule["met"] is True and rule["early"] is False
    assert "control yes" in send_lines(out, 1)


def test_a_status_card_before_the_reply_is_named(only, copilot_app):
    """An element that matches the assistant turn shows before the reply (a "searching"
    card): the probe reads it, it never holds the marker, and the send ends as quiet instead
    of waiting for its deadline. The line says another new turn holds the marker, and that
    the provider would read the same card."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(status_turn="1"), "6")
    assert code == 0, out
    (d,) = details(result)
    assert d["end"] == "quiet" and d["end_ms"] < 20000
    assert d["marker"] == {"read_turn": False, "other_turns": 1, "other_hyphens": False}
    assert d["turns"]["before"] == 0 and d["turns"]["end"] == 2
    assert d["read_offset"] == 0  # the first turn after the user turn, as the provider
    assert d["where"] == "no marker in the read turn"
    assert d["rules"]["stop_hidden+500"] == "fired, but no marker in the read turn at the end"
    block = send_lines(out, 1)
    assert "marker in the read turn: no (other new turns with it: 1" in block
    assert "turns 0 -> 2" in block and "reply index vs turns before: +0" in block


def test_a_list_that_unmounts_old_turns_while_replying_is_still_read(only, copilot_app):
    """A list that keeps two questions and answers in the page: on the third send the count of
    assistant turns never grows past the count before it (it even dips for a moment). The
    probe finds the reply as the provider does, as the first answer after the new user turn,
    so it reads it, and the line says the count did not grow (bugfix/probe-long-prompts: it
    used to read the turn at the old count, found none and ended as quiet).

    The dip lasts from the submit to the new answer's turn: `START_MS`, far longer than the
    probe's sampling interval. Without it the dip lasted one local round trip, shorter than
    the first sample on a slow machine (Windows runs 14 and 15: `min 2`)."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(keep_pairs="2", start_ms=str(START_MS)), "1,2,3")
    assert code == 0, out
    third = details(result)[2]
    assert third["end"] == "settled", send_lines(out, 3)
    assert third["turns"] == {"before": 2, "end": 2, "min": 1, "max": 2}
    assert third["read_turn"] is True and third["marker"]["read_turn"] is True
    assert third["read_offset"] == -1  # the reply, one before the old count
    assert "turns 2 -> 2 (min 1, max 2)" in send_lines(out, 3)
    rule = result["end_sends"][2]["rules"]["stop_hidden+500"]
    assert rule["met"] is True and rule["early"] is False


@pytest.mark.parametrize("unmount_at, most", [("reply", 4), ("end", 5)])
def test_late_in_a_long_conversation_the_probe_reads_the_providers_turn(only, copilot_app,
                                                                        unmount_at, most):
    """The shape of the owner's run C (2026-11-29): the six fixed prompts in one conversation
    of a page that keeps four questions and answers. Sends 5 and 6 showed "turns 4 -> 4 (min
    4, max 4 / max 5); no new turn was read; provider reads -1" and ended quiet. Here the
    oldest pair goes in the same task that adds the new answer (the count never changes) or
    once the reply ended (one more until then); either way the probe reads the provider's
    turn, every send settles with its marker, and the rules are judged on it."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(keep_pairs="4", unmount_at=unmount_at),
                            "1,2,3,4,5,6")
    assert code == 0, out
    assert copilot_app.prompt_count == 6
    assert len({p.conversation for p in copilot_app.prompts}) == 1  # one conversation
    fifth, sixth = details(result)[4:]
    for number, d in ((5, fifth), (6, sixth)):
        assert d["end"] == "settled", send_lines(out, number)
        assert d["marker"]["read_turn"] is True and d["read_turn"] is True
        assert (d["turns"]["before"], d["turns"]["end"], d["turns"]["min"]) == (4, 4, 4)
        assert d["turns"]["max"] == most
        assert d["read_offset"] == -1
        assert "no new turn was read" not in send_lines(out, number)
    for send in result["end_sends"]:
        rule = send["rules"]["stop_hidden+500"]
        assert rule["met"] is True and rule["early"] is False, send["detail"]


def test_a_reply_that_moves_between_locating_and_reading_it_is_not_waited_for(
        only, copilot_app, monkeypatch):
    """Review of b69f6bf, finding 2: the reply is found, then read a few calls later. If the
    page removes the oldest pair in between, the index found points to nothing (or to another
    turn). The window between the two is widened here to 300 ms; every read is still of the
    reply, none waits for an element that is gone, and every send settles with its marker."""
    probe, data, run = only
    real = probe.reply_turn

    async def slow(*args):
        found = await real(*args)
        await asyncio.sleep(0.3)  # the page goes on between locating and reading
        return found

    monkeypatch.setattr(probe, "reply_turn", slow)
    code, out, result = run(copilot_app.url(keep_pairs="4", unmount_at="end", chunk_ms="120"),
                            "1,2,3,4,5,6")
    assert code == 0, out
    for number, d in enumerate(details(result), start=1):
        assert d["end"] == "settled", send_lines(out, number)
        assert d["end_ms"] < 20000, send_lines(out, number)
        assert d["marker"]["read_turn"] is True
    assert not any(s["late_changed"] for s in result["end_sends"])


def test_a_reply_outside_the_assistant_turns_says_what_follows_the_user_turn(only, copilot_app):
    """The reply streams into an element the assistant-turn locator does not match: no new
    turn is read (nor would the provider read one). The send ends quiet and its lines show
    what follows the new user turn, as tag names, plain roles, attribute names and counts
    only, so the next real run explains itself. No text of the page is printed."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(reply_outside="1"), "1")
    assert code == 0, out
    (d,) = details(result)
    assert d["end"] == "quiet" and d["read_turn"] is False
    structure = d["structure"]
    assert structure["new_user_turn"] is True
    assert (structure["user_turns"], structure["assistant_turns"]) == (1, 0)
    # At the user turn's own level, the reply; further up, the editor and the buttons.
    (after,) = [e for e in structure["after_user"] if e["level"] == 0]
    assert after["name"] == "div"
    assert after["attrs"] == ["aria-busy", "class"]
    assert after["chars"] > 0 and after["assistant_turns"] == 0
    block = send_lines(out, 1)
    assert "no new turn: user turns 1 (new one found: yes), assistant turns 0" in block
    assert "after the user turn, level 0: div {aria-busy, class}" in block
    for canary in (*CANARIES, "127.0.0.1", "word1", "synthetic-answer", "ZQX-END-1"):
        assert canary not in out
        assert canary not in json.dumps(result)


def test_a_done_control_that_never_shows_and_a_stop_that_stays_are_named(only, copilot_app):
    """The answer's turn comes `START_MS` after the submit, so the first samples have no turn
    and the done control is unreadable there. Without that wait the turn was already there at
    the first sample on a slow machine: the control was absent in every sample, never changed,
    and its last change was None (Windows runs 14 and 15)."""
    probe, data, run = only
    code, out, result = run(copilot_app.url(nodone="1", stop_stays="1", start_ms=str(START_MS)),
                            "5")
    assert code == 0, out
    (d,) = details(result)
    assert d["end"] == "settled"
    assert d["signals"]["stop_visible"]["final"] is True
    # Unreadable until the turn exists, then absent for good: its last change is that moment.
    assert d["signals"]["done"]["final"] is False
    assert START_MS <= d["signals"]["done"]["last_change_ms"] < START_MS + 2000
    assert d["rules"]["stop_hidden+500"] == "busy, never done after"
    assert d["rules"]["done_control+500"] == "busy, never done after"
    block = send_lines(out, 1)
    assert "stop visible yes (last change" in block and "done control no (last change" in block
    assert "done_control: busy, never done after" in block


# -- finding F2: the provider in the same situations --------------------------------------------


async def ask(talk, data_dir, url: str, **env: str):  # noqa: F811 (talk is the fixture)
    measured(data_dir, reuse=False)
    async with talk(url, **env) as t:
        return await t.ask(t.session(), "fin ZQX-END-1"), t


@pytest.mark.xfail(strict=True, reason="debt F2a (tasks 11.6): the provider takes the first "
                   "assistant turn after the new user turn, so a card shown before the reply "
                   "is returned as the answer")
async def test_finding_a_card_before_the_reply_is_not_returned_as_the_answer(
        talk, copilot_app, data_dir):  # noqa: F811
    r, _ = await ask(talk, data_dir, copilot_app.url(status_turn="1"))
    assert r.status is RequestStatus.COMPLETED and r.text == make_reply("fin ZQX-END-1")


@pytest.mark.xfail(strict=True, reason="debt F2b (tasks 11.6): text after the reply that keeps "
                   "changing keeps the stability window and the fast end from ever holding, "
                   "so a finished reply ends uncertain at HARNESS_REQUEST_TIMEOUT_S")
async def test_finding_a_counter_after_the_reply_does_not_hold_the_answer(
        talk, copilot_app, data_dir):  # noqa: F811
    r, _ = await ask(talk, data_dir, copilot_app.url(tick_ms="300"), HARNESS_REQUEST_TIMEOUT_S="12")
    assert r.status is RequestStatus.COMPLETED, r.detail


async def test_a_ticking_control_after_the_reply_does_not_hold_the_answer(
        talk, copilot_app, data_dir):  # noqa: F811
    """Control of F2b: the provider skips controls, so a counter in a button is not waited
    for (the probe's own read of the turn includes it, and is what did not settle)."""
    r, t = await ask(talk, data_dir, copilot_app.url(tick_ms="300", tick_in="control"))
    assert r.status is RequestStatus.COMPLETED and r.text == make_reply("fin ZQX-END-1")
    assert copilot_app.prompt_count == 1
