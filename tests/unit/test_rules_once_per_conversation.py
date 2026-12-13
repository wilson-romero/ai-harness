"""rules-once-per-conversation: the agent's rules and catalogue go whole once per chat thread;
a later question's first turn carries a short reminder, unless any doubt sends them whole.

Everything is synthetic: the scripted Mock (a provider of remote conversations, as Copilot
is, declared to keep its thread only where a test says so), the synthetic MCP server and
`tmp_path`. Nothing real is opened or read."""

from __future__ import annotations

import asyncio

import pytest

from harness.mcp.plan_prompt import (
    build_catalogue,
    rules_reminder,
    shown_loop_instructions,
    tool_names,
)
from harness.mcp.rules_memory import (
    EVERY_QUESTION_ENV,
    REFRESH_EVERY,
    RulesMemory,
    every_question,
    rules_digest,
)
from harness.core.errors import UsageError
from harness.providers.copilot_web import CopilotWebProvider
from harness.providers.mock import MockProvider
from tests.mcp_support import hang_guard  # noqa: F401
from tests.plan_support import ALPHA, McpList, plan_reply
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.unit.test_loop_prompt_economy import CATALOGUE_HEAD, RULES, Conversing
from tests.unit.test_shell_agent import AUTO, mcp  # noqa: F401 - the fixture `mcp`

ON = {"HARNESS_LOOP_PROVIDERS": "mock"}
REMINDER_HEAD = "siguen valiendo las reglas del plan"


class Thread(Conversing):
    """A provider of remote conversations whose thread keeps earlier questions."""

    keeps_thread_across_questions = True


def _q(n: int) -> str:
    return f"/agent pregunta {n}"


class Watching(ScriptedTerminal):
    """Runs `hook` once the n-th loop has ended, before the next line is read."""

    def __init__(self, lines, approvals, *, ends: int = 0, hook=None) -> None:
        super().__init__(lines, approvals)
        self.ends, self.hook, self.seen = ends, hook, 0

    def show(self, text: str) -> None:
        super().show(text)
        if self.hook is not None and " after " in text and " send(s) to " in text:
            self.seen += 1
            if self.seen == self.ends:
                self.hook()


def _run(conn, data_dir, mcp_list, provider, lines, environ=ON, *,  # noqa: F811
         ends: int = 0, hook=None):
    terminal = Watching(list(lines), [], ends=ends, hook=hook)
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(environ), mcp_config=mcp_list.load)
    asyncio.run(conversation.run())
    return terminal


def _full(prompt: str) -> bool:
    return RULES in prompt and CATALOGUE_HEAD in prompt and REMINDER_HEAD not in prompt


def _reminder(prompt: str) -> bool:
    return REMINDER_HEAD in prompt and RULES not in prompt and CATALOGUE_HEAD not in prompt


def _kinds(provider) -> list[str]:
    return ["full" if _full(p) else "reminder" if _reminder(p) else "?"
            for p in provider.prompts]


# -- the reminder ----------------------------------------------------------------------------------


def test_the_second_question_in_the_same_thread_sends_the_reminder_and_is_much_smaller(
        conn, data_dir, mcp):  # noqa: F811
    provider = Thread({})
    terminal = _run(conn, data_dir, mcp, provider, [_q(1), _q(2)])
    first, second = provider.prompts
    assert _full(first) and _reminder(second)
    assert len(second) * 3 < len(first)
    assert "synthetic.get_project_metadata" in second  # the tools by name
    assert "synthetic.get_project_metadata(" not in second  # never their arguments
    assert "rules: full (first_in_thread)" in terminal.text
    assert "rules: reminder (full text sent 1 question(s) ago)" in terminal.text


def test_a_plan_still_runs_from_a_reminder_with_its_own_nonce(conn, data_dir, mcp):  # noqa: F811
    provider = Thread({"pregunta 2": plan_reply(ALPHA), "vuelta 2 de": "Respuesta final."})
    _run(conn, data_dir, mcp, provider, [_q(1), _q(2)])
    assert _kinds(provider)[:2] == ["full", "reminder"]
    assert len(provider.prompts) == 3 and "Demo Alpha" in provider.prompts[2]
    assert len(mcp.calls()) == 1


def test_the_reminder_is_short_and_names_the_tools(tmp_path):
    catalogue = build_catalogue(McpList(tmp_path / "mcp", tools=AUTO).load())
    text = rules_reminder("0123456789abcdef", catalogue, turns=5)
    fixed = text.replace(", ".join(tool_names(catalogue)), "")
    assert len(fixed) < 330 and '"nonce": "0123456789abcdef"' in text
    assert "texto normal sin json" in text and "bloque json" in text
    assert "modo plan" in rules_reminder("0123456789abcdef", catalogue, turns=5, plan_mode=True)


# -- every trigger sends the text whole again ------------------------------------------------------


def _other_thread(conn):
    conn.execute("UPDATE sessions SET remote_ref = 'conv-b'")
    conn.commit()


def _described(mcp_list):  # noqa: F811
    tools = {**AUTO, "echo_argv": {**AUTO["echo_argv"], "description": "otra descripcion"}}
    return lambda: mcp_list.write(tools=tools)


@pytest.mark.parametrize(("case", "reason"), [
    ("new", "first_in_thread"),
    ("thread", "thread_changed"),
    ("catalogue", "rules_changed"),
    ("plan_mode", "rules_changed"),
    ("permission", "rules_changed"),
    ("failed", "first_in_thread"),
    ("protocol", "first_in_thread"),
    ("forced", "forced"),
])
def test_each_trigger_sends_the_rules_whole_again(conn, data_dir, mcp, case, reason):  # noqa: F811
    hooks: dict = {}
    between = None
    responses: dict = {}
    options: dict = {}
    lines = [_q(1), _q(2), _q(3)]
    if case == "new":
        lines = [_q(1), _q(2), "/new", _q(3)]
    elif case == "thread":
        between = lambda: _other_thread(conn)  # noqa: E731 - once question 2's loop ended
    elif case == "catalogue":
        hooks = {2: _described(mcp)}
    elif case == "plan_mode":
        lines = [_q(1), _q(2), "/plan pregunta 3"]
    elif case == "permission":
        lines = [_q(1), _q(2), "/permissions edits", _q(3)]
    elif case == "failed":
        options = {"fail": 2}
    elif case == "protocol":
        responses = {"pregunta 2": plan_reply(ALPHA, nonce="0" * 16)}
    elif case == "forced":
        lines = [_q(1), _q(2), "/rules full", _q(3)]
    provider = Thread(responses, hooks=hooks, **options)
    terminal = _run(conn, data_dir, mcp, provider, lines, ends=2, hook=between)
    kinds = _kinds(provider)
    last = provider.prompts[-1]
    assert _full(last), (case, kinds)
    assert f"rules: full ({reason})" in terminal.text
    if case in ("thread", "catalogue", "plan_mode", "permission", "forced"):
        assert kinds[1] == "reminder"  # question 2 was a reminder, the trigger made 3 full


def test_a_refresh_every_n_questions(conn, data_dir, mcp):  # noqa: F811
    provider = Thread({})
    total = REFRESH_EVERY + 2
    terminal = _run(conn, data_dir, mcp, provider, [_q(n) for n in range(1, total + 1)])
    kinds = _kinds(provider)
    assert kinds == ["full", *["reminder"] * (REFRESH_EVERY - 1), "full", "reminder"]
    assert "rules: full (refresh)" in terminal.text
    assert f"full text sent {REFRESH_EVERY - 1} question(s) ago" in terminal.text


def test_a_new_process_sends_the_rules_whole(conn, data_dir, mcp):  # noqa: F811
    first = Thread({})
    _run(conn, data_dir, mcp, first, [_q(1)])
    second = Thread({}, ref="conv-a")
    # Another conversation object (a relaunch) resuming the same session.
    session = conn.execute("SELECT session_id FROM sessions").fetchone()[0]
    _run(conn, data_dir, mcp, second, [f"/resume {session}", _q(2)])
    assert _full(second.prompts[-1])


# -- the switches ----------------------------------------------------------------------------------


def test_the_environment_switch_sends_the_rules_with_every_question(conn, data_dir, mcp):  # noqa: F811
    provider = Thread({})
    terminal = _run(conn, data_dir, mcp, provider, [_q(1), _q(2), _q(3)],
                    environ={**ON, EVERY_QUESTION_ENV: "on"})
    assert _kinds(provider) == ["full", "full", "full"]
    assert terminal.text.count("rules: full (every_question)") == 3


def test_the_environment_switch_takes_on_or_off_only():
    assert every_question({}) is False and every_question({EVERY_QUESTION_ENV: "off"}) is False
    assert every_question({EVERY_QUESTION_ENV: "on"}) is True
    with pytest.raises(UsageError):
        every_question({EVERY_QUESTION_ENV: "yes"})


def test_rules_full_holds_for_the_next_question_only(conn, data_dir, mcp):  # noqa: F811
    provider = Thread({})
    terminal = _run(conn, data_dir, mcp, provider,
                    [_q(1), _q(2), "/rules full", _q(3), _q(4)])
    assert _kinds(provider) == ["full", "reminder", "full", "reminder"]
    assert "rules: the next question sends the rules and the catalogue whole" in terminal.text


# -- with the browser tool (release 0.8.0: the two changes together) ------------------------------


def _no_edge():
    raise AssertionError("no browser is opened when no browser step runs")


def test_turning_the_browser_on_or_off_sends_the_rules_whole_and_the_reminder_names_it(
        conn, data_dir, mcp):  # noqa: F811
    """`/browser on|off` changes the rules and the catalogue, so the next question sends them
    whole (`rules_changed`); a later reminder names the browser's tools while it is on."""
    provider = Thread({})
    terminal = Watching([_q(1), _q(2), "/browser on", _q(3), _q(4), "/browser off", _q(5)],
                        [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(ON), mcp_config=mcp.load,
                                           browser_launcher=_no_edge)
    asyncio.run(conversation.run())
    assert _kinds(provider) == ["full", "reminder", "full", "reminder", "full"]
    assert terminal.text.count("rules: full (rules_changed)") == 2
    assert "browser.read" not in provider.prompts[1]
    assert "browser.read" in provider.prompts[2] and "browser.read" in provider.prompts[3]
    assert "browser.read(" not in provider.prompts[3]  # a reminder: names only
    assert "browser.read" not in provider.prompts[4]


def test_rules_takes_full_only(conn, data_dir, mcp):  # noqa: F811
    terminal = _run(conn, data_dir, mcp, Thread({}), ["/rules now"])
    assert "/rules takes full" in terminal.text


# -- the hash --------------------------------------------------------------------------------------


def test_the_hash_changes_when_a_tool_is_toggled(tmp_path):
    with_both = build_catalogue(McpList(tmp_path / "a", tools=AUTO).load())
    only_one = {name: spec for name, spec in AUTO.items() if name == "get_project_metadata"}
    with_one = build_catalogue(McpList(tmp_path / "b", tools=only_one).load())
    digest = {key: rules_digest(shown_loop_instructions(c, turns=5))
              for key, c in (("both", with_both), ("one", with_one))}
    assert digest["both"] != digest["one"]
    again = build_catalogue(McpList(tmp_path / "c", tools=AUTO).load())
    assert rules_digest(shown_loop_instructions(again, turns=5)) == digest["both"]
    assert rules_digest(shown_loop_instructions(with_both, turns=5, plan_mode=True)) != \
        digest["both"]


def test_the_memory_decides_in_order_and_fails_closed():
    memory = RulesMemory()
    same = dict(digest="d", thread="t", keeps=True, reports_ref=True, active=True, every=False)
    first = memory.decide("s", **same)
    assert first.full and first.reason == "first_in_thread"
    memory.delivered("s", first, digest="d", thread="t")
    second = memory.decide("s", **same)
    assert not second.full and second.ago == 1
    memory.delivered("s", second, digest="d", thread="t")
    assert memory.decide("s", **{**same, "digest": "e"}).reason == "rules_changed"
    # A full decision forgets until delivered: a failure after it leaves nothing behind.
    assert memory.decide("s", **same).reason == "first_in_thread"
    assert memory.decide("s", **{**same, "keeps": False}).reason == "provider_forgets"


# -- the Mock --------------------------------------------------------------------------------------


def test_the_mock_default_is_unchanged(conn, data_dir, mcp):  # noqa: F811
    assert MockProvider.keeps_thread_across_questions is False
    assert CopilotWebProvider.keeps_thread_across_questions is True
    provider = Conversing({})
    terminal = _run(conn, data_dir, mcp, provider, [_q(1), _q(2)])
    assert _kinds(provider) == ["full", "full"]
    assert "rules:" not in terminal.text
