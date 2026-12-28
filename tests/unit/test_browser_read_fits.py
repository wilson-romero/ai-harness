"""A results turn never exceeds what the provider takes (browser-tool fix): every result
budget is the smaller of its own and the room the provider's limit leaves; browser.read comes
in parts with offsets, `mode` `controls` lists the elements only and `browser.find` searches
the kept text. Pure functions and the Mock; no browser, no real provider."""

from __future__ import annotations

import re

import pytest

from harness.browser.page_text import Handles, compose, find
from harness.mcp.loop import (
    Block,
    TurnTooLarge,
    closing_turn,
    fit_block,
    prompt_limit,
    read_page_chars,
    results_block,
    results_turn,
)
from harness.mcp.plan import Plan, read_plan
from harness.mcp.plan_prompt import build_catalogue
from harness.mcp.plan_run import PlanReport, StepResult
from tests.plan_support import plan_reply
from tests.unit.test_browser_tool import config, link, snapshot

NONCE = "0123456789abcdef"
MARKER = "fedcba9876543210"
LIMIT = 8000
CUT = re.compile(r"\[cut: showing characters (\d+)-(\d+) of (\d+); call browser.read with "
                 r"offset (\d+) for the next part")


def _plan(*steps) -> Plan:
    plan = read_plan(plan_reply(*steps, nonce=NONCE), nonce=NONCE, config=config())
    assert isinstance(plan, Plan)
    return plan


def _read(ident: str = "r", **args) -> dict:
    return {"id": ident, "server": "browser", "tool": "read", "args": args}


def _report(plan: Plan, *texts: str) -> PlanReport:
    return PlanReport("p", "completed", tuple(
        StepResult(n, step.id, step.server, step.tool, "completed", text=text,
                   result_bytes=len(text.encode("utf-8")))
        for n, (step, text) in enumerate(zip(plan.steps, texts), start=1)))


def _page(chars: int) -> str:
    lines, n = [], 0
    while sum(len(line) + 1 for line in lines) < chars:
        lines.append(f"Line {n} of a long synthetic page with words to read.")
        n += 1
    return "\n".join(lines)


def _turn_of(catalogue, anchor=None):
    def text_of(block, checked=False):
        return results_turn(block, turn=2, turns=5, marker=MARKER, nonce=NONCE,
                            catalogue=catalogue, anchor=anchor, limit=LIMIT, checked=checked)
    return text_of


# -- 1. fitting ---------------------------------------------------------------------------------


@pytest.mark.parametrize("anchor", [None, 1])  # the rules whole, or only the reminder
def test_a_12_kb_read_still_makes_a_turn_within_a_limit_of_8000(anchor):
    catalogue = build_catalogue(config(), writes=True)
    plan = _plan(_read())
    report = _report(plan, _page(12 * 1024))
    text_of = _turn_of(catalogue, anchor)
    with pytest.raises(TurnTooLarge):  # what happened on the real page: refused
        text_of(results_block(report, plan), checked=True)
    block = fit_block(report, plan, text_of, LIMIT)
    sent = text_of(block, checked=True)
    assert len(sent) <= LIMIT and "Line 0 of a long synthetic page" in sent
    assert "omitidos por el harness para caber en el mensaje" in sent
    assert "offset mayor" in sent and len(sent) > LIMIT - 1500  # the room is used


def test_the_fixed_text_of_a_results_turn_is_measured():
    catalogue = build_catalogue(config(), writes=True)
    whole = _turn_of(catalogue)(Block((), 0, 0))
    reminder = _turn_of(catalogue, 1)(Block((), 0, 0))
    assert 2500 < len(whole) < 4500 and 600 < len(reminder) < 1500
    size = read_page_chars(LIMIT, len(reminder), 1)
    assert 4500 < size < LIMIT - len(reminder)


def test_reads_of_other_tools_that_together_pass_the_limit_are_fitted_too():
    """Three results of 4 KB each pass 8000 characters today; fitted, the turn fits."""
    catalogue = build_catalogue(config(), writes=True)
    plan = _plan(_read("a", selector="#a"), _read("b", selector="#b"),
                 _read("c", selector="#c"))
    report = _report(plan, _page(4096), _page(4096), _page(4096))
    text_of = _turn_of(catalogue)
    assert len(text_of(results_block(report, plan))) > LIMIT
    assert len(text_of(fit_block(report, plan, text_of, LIMIT), checked=True)) <= LIMIT


def test_without_a_limit_the_budgets_are_as_before_and_an_impossible_turn_is_refused():
    catalogue = build_catalogue(config(), writes=True)
    plan = _plan(_read())
    report = _report(plan, _page(11_000))
    assert fit_block(report, plan, _turn_of(catalogue), None).omitted == 0
    with pytest.raises(TurnTooLarge, match="the provider takes at most 500"):
        closing_turn(turns=5, marker=MARKER, block=fit_block(
            report, plan, lambda b: closing_turn(turns=5, marker=MARKER, block=b, limit=500,
                                                 checked=False), 500), limit=500)


class _Limited:
    def __init__(self, value):
        self.value = value

    def prompt_limit(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def test_the_provider_limit_is_read_only_when_declared():
    assert prompt_limit(object()) is None
    assert prompt_limit(_Limited(8000)) == 8000
    assert prompt_limit(_Limited(RuntimeError("not measured"))) is None
    assert prompt_limit(_Limited(0)) is None


def test_the_loop_fits_its_turns_to_the_provider_and_goes_on(conn, data_dir, tmp_path):
    from tests.unit.test_agent_default import _loops, _run
    from tests.unit.test_workspace_shell import Recording, turn
    from tests.workspace_support import builder

    folder = builder.build(tmp_path / "base")
    for name in ("a", "b", "c"):
        (folder.root / f"{name}.txt").write_text(_page(6000), encoding="utf-8")
    reads = [{"id": n, "server": "workspace", "tool": "read", "args": {"path": f"{n}.txt"}}
             for n in ("a", "b", "c")]

    class Small(Recording):
        def prompt_limit(self):
            return LIMIT

    import tests.unit.test_agent_default as agent_default

    original = agent_default.Recording
    agent_default.Recording = Small
    try:
        _, provider, _ = _run(conn, data_dir, folder,
                              {turn(1): plan_reply(*reads), turn(2): "Respuesta final."},
                              ["lee los tres ficheros"])
    finally:
        agent_default.Recording = original
    assert len(provider.prompts) == 2 and len(provider.prompts[1]) <= LIMIT
    assert "Line 0 of a long synthetic page" in provider.prompts[1]
    assert _loops(conn) == [("completed", "answer", 2)]


# -- 2. parts, controls and find ----------------------------------------------------------------


def test_offsets_cover_the_whole_text_without_gaps_or_overlaps():
    text = _page(23_000)
    handles = Handles()
    parts, offset = [], 0
    while True:
        part = compose(snapshot(text, [link("Inbox", "#a")]), handles, limit=5200,
                       offset=offset)
        assert len(part) <= 5200
        parts.append(part)
        found = CUT.search(part)
        if found is None:
            break
        assert int(found.group(1)) == offset and int(found.group(3)) == len(text)
        offset = int(found.group(4))
    assert len(parts) >= 5 and 'e1 link "Inbox"' in parts[0]
    assert all("interactive elements" not in part for part in parts[1:])
    shown = "".join(text[a:b] for a, b in
                    (tuple(map(int, CUT.search(p).groups()[:2])) for p in parts[:-1]))
    assert shown + text[offset:] == text
    second = int(CUT.search(parts[0]).group(2))
    assert parts[1].split("\n")[1] == f"text of the main region; from character {second}:"
    past = compose(snapshot(text, []), handles, offset=10**6)
    assert "(nothing from offset 1000000: the text has" in past


def test_controls_lists_the_elements_only():
    elements = [link(f"Option {n}", f"#o{n}") for n in range(200)]
    text = compose(snapshot("Body words", elements), Handles(), mode="controls", limit=3000)
    assert "Body words" not in text and 'e1 link "Option 0"' in text and len(text) <= 3000
    assert "more interactive elements not listed" in text


def test_find_is_literal_case_insensitive_and_gives_offsets():
    handles = Handles()
    text = "Intro\nalpha\nbeta\nLa FIRMA va aqui (a.b)\ngamma\ndelta\nfin"
    compose(snapshot(text, []), handles)
    found = find(handles, "firma")
    assert "1 line(s)" in found and "La FIRMA va aqui" in found
    assert f"at character {text.index('La FIRMA')}" in found
    assert "Intro" not in found and "alpha" in found and "delta" in found
    assert "fin" not in found.split("\n")[-1]
    assert "0 line(s)" in find(handles, "a.c")  # no regular expression
    handles.reset()
    assert find(handles, "firma").startswith("no text is kept")


def test_the_read_takes_bounded_offset_and_mode_and_find_runs_by_rule():
    from harness.browser_server import TOOLS

    read = TOOLS["read"].arguments
    assert read["offset"].maximum > 0 and read["offset"].minimum == 0
    assert read["mode"].values == ["text", "controls"]
    assert TOOLS["find"].auto_read and TOOLS["find"].arguments["text"].max_length == 64
    plan = _plan({"id": "f", "server": "browser", "tool": "find", "args": {"text": "firma"}},
                 _read(offset=5200, mode="text"))
    assert plan.by_rule


def test_the_size_reaches_the_tab():
    from harness.browser_server import size_reads

    loaded = config()
    size_reads(loaded, 3000)
    assert loaded.internal["browser"].tab.read_limit() == 3000
    size_reads(loaded, None)
    assert loaded.internal["browser"].tab.read_limit() == 6000
