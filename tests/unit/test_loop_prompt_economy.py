"""loop-prompt-economy: a loop turn sends only what is new while the provider's conversation
still holds the rules (D1, D2), what the conversation shows of its own work by output style
(D3, D4, D6), and the box of a file change with the change first (D5).

The oracles: the prompts the provider received, what the screen showed (`terminal.shown`), the
rows of `loop_runs`, `loop_turns`, `plan_runs` and `audit_events`, and the synthetic server's
own `calls.log`. Everything is synthetic: the Mock, the synthetic MCP server, `tmp_path`."""

from __future__ import annotations

import asyncio
import re

import pytest

from harness.mcp.loop import results_turn
from harness.mcp.loop_flow import FULL_REASONS, Anchor, rules_needed
from harness.mcp.plan import Plan, read_plan
from harness.mcp.plan_flow import INSTRUCTIONS, PLAN, RESULT, SENT, plan_summary
from harness.mcp.plan_prompt import build_catalogue, loop_reminder
from harness.providers.mock import MockProvider
from harness.shell import output
from harness.shell.commands import BY_NAME, OUTPUT_STYLES, help_text
from harness.shell.completion import CompletionData, suggest
from harness.shell.render import FOREIGN_PREFIX
from tests.mcp_support import hang_guard  # noqa: F401
from tests.plan_support import ALPHA, BETA, QUESTION, McpList, plan_reply, rows
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.unit.test_shell_agent import (  # noqa: F401 - the fixture `mcp`
    AGENT_LINE,
    AUTO,
    FINAL,
    LoopMock,
    THREE,
    mcp,
    turn,
)

ON = {"HARNESS_LOOP_PROVIDERS": "mock"}
NONCE = "0123456789abcdef"
RULES = "Reglas del plan (ai-harness/plan/1):"  # the numbered rules follow
CATALOGUE_HEAD = "Catálogo (servidor.herramienta(argumentos): qué lee):"
HEX16 = re.compile(r"\b[0-9a-f]{16}\b")
DETAILS = [f"/detail {n}" for n in range(1, 13)]


class PlainMock(MockProvider):
    """The Mock as `chat` gets it (no remote reference: the session is the conversation),
    recording each prompt."""

    def __init__(self, responses: dict, *, keeps: bool = True) -> None:
        super().__init__(responses=responses)
        self.keeps_conversation = keeps
        self.prompts: list[str] = []

    async def ask(self, request, on_sent, *, on_mode=None) -> str:
        self.prompts.append(request.prompt)
        return await super().ask(request, on_sent, on_mode=on_mode)


class Conversing(LoopMock):
    """A provider of remote conversations, as Copilot is: it reports the one it opened when
    the session had none. `hooks[n]` runs just before the n-th question is answered: what it
    changes is seen when the turn after it is composed."""

    def __init__(self, responses: dict, *, ref: str | None = "conv-a", hooks=None,
                 **options) -> None:
        super().__init__(responses, **options)
        self.ref, self.hooks = ref, dict(hooks or {})

    async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
        hook = self.hooks.get(len(self.prompts) + 1)
        if hook is not None:
            hook()
        text = await super().ask(request, on_sent, on_mode=on_mode, events=events)
        if events is not None and self.ref is not None and request.remote_ref is None:
            events.bound(self.ref)
        return text


def _run(conn, data_dir, mcp_list, provider, lines, approvals=(), environ=ON, **options):
    terminal = ScriptedTerminal(list(lines), list(approvals))
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(environ), mcp_config=mcp_list.load,
                                           **options)
    asyncio.run(conversation.run())
    return terminal


def _full(prompt: str) -> bool:
    return RULES in prompt and CATALOGUE_HEAD in prompt


def _delta(prompt: str) -> bool:
    return RULES not in prompt and CATALOGUE_HEAD not in prompt and \
        "no se repiten" in prompt


def _nonce_of(prompt: str) -> str:
    return re.findall(r'"nonce": "([0-9a-f]{16})"', prompt)[-1]


def _loop(conn) -> tuple:
    return rows(conn, "SELECT status, stop_reason, turns, corrections FROM loop_runs")[-1]


# -- D1: the composition of a delta ---------------------------------------------------------------


@pytest.fixture
def catalogue(tmp_path):
    return build_catalogue(McpList(tmp_path / "mcp", tools=AUTO).load())


def _block(catalogue):
    from harness.mcp.loop import Block
    return Block(("--- paso 1 de 1 (a): synthetic.get_project_metadata {}: completed, 2 bytes",
                  "| {}"), 0, 0)


def test_a_delta_turn_is_the_results_and_the_short_contract_with_the_new_nonce(catalogue):
    full = results_turn(_block(catalogue), turn=2, turns=5, marker="a" * 16, nonce=NONCE,
                        catalogue=catalogue)
    delta = results_turn(_block(catalogue), turn=2, turns=5, marker="a" * 16, nonce=NONCE,
                         catalogue=catalogue, anchor=1)
    assert _full(full) and _delta(delta)
    assert not any(line in delta for line in catalogue.lines)
    assert f'"nonce": "{NONCE}"' in delta and "vuelta 1" in delta and "ai-harness/plan/1" in delta
    # The data part is the same, byte for byte: only the tail changes.
    head = full.split("\n" + RULES)[0]
    assert delta.startswith(head + "\n") and len(delta) < len(full) - 1000
    # Review of #62 (plausible): the last thing the model reads is the harness's contract with
    # the new nonce, after the results' closing marker, never the foreign text.
    assert delta.endswith(loop_reminder(NONCE, anchor=1))
    assert delta.rindex("RESULTADOS " + "a" * 16 + ">>>") < delta.rindex(loop_reminder(
        NONCE, anchor=1))


def test_the_reminder_takes_a_nonce_and_an_earlier_turn(catalogue):
    with pytest.raises(ValueError, match="nonce"):
        loop_reminder("XYZ", anchor=1)
    with pytest.raises(ValueError, match="anchor"):
        loop_reminder(NONCE, anchor=0)
    with pytest.raises(ValueError, match="earlier turn"):
        results_turn(_block(catalogue), turn=2, turns=5, marker="a" * 16, nonce=NONCE,
                     catalogue=catalogue, anchor=2)


# -- D2: the invalidation rules, one by one -------------------------------------------------------

ANCHOR = Anchor(1, "conv-a", "cat", "auto")
SAME = dict(kind="results", keeps=True, reports_ref=True, conversation="conv-a", active=True,
            catalogue="cat", mode="auto")


@pytest.mark.parametrize(("change", "reason"), [
    ({"kind": "correction"}, "correction"),
    ({"anchor": None}, "no_anchor"),
    ({"keeps": False}, "provider_forgets"),
    ({"conversation": None}, "no_conversation"),
    ({"conversation": "conv-b"}, "conversation_changed"),
    ({"active": False}, "session_not_active"),
    ({"catalogue": "cat2"}, "catalogue_changed"),
    ({"mode": "deep"}, "mode_changed"),
])
def test_each_doubt_sends_the_rules_whole(change, reason):
    arguments = {"anchor": ANCHOR, **SAME, **change}
    anchor = arguments.pop("anchor")
    assert rules_needed(anchor, **arguments) == reason
    assert reason in FULL_REASONS


def test_only_the_same_conversation_catalogue_mode_and_an_active_session_allow_a_delta():
    assert rules_needed(ANCHOR, **SAME) is None
    # A provider with no remote conversation at all (the Mock): the session is the thread.
    plain = Anchor(1, None, "cat", "auto")
    assert rules_needed(plain, **{**SAME, "reports_ref": False, "conversation": None}) is None
    # ...but one that reports conversations and has none bound never gets a delta.
    assert rules_needed(plain, **{**SAME, "conversation": None}) == "no_conversation"


# -- D2 in a loop ---------------------------------------------------------------------------------


def test_the_mock_gets_deltas_after_turn_one_and_the_plans_still_run(conn, data_dir, mcp):
    provider = PlainMock(THREE)
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert len(provider.prompts) == 3 and _full(provider.prompts[0])
    assert _delta(provider.prompts[1]) and _delta(provider.prompts[2])
    assert "Demo Alpha" in provider.prompts[1] and "Demo Beta" in provider.prompts[2]
    assert len(mcp.calls()) == 2 and _loop(conn) == ("completed", "answer", 3, 0)
    assert len(set(map(_nonce_of, provider.prompts))) == 3  # a new nonce every turn
    assert terminal.text.count("the rules and the catalogue are those of turn 1, not sent "
                               "again") == 2


def test_a_bound_remote_conversation_gets_deltas(conn, data_dir, mcp):
    provider = Conversing(THREE)
    _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert _full(provider.prompts[0]) and _delta(provider.prompts[1]) and \
        _delta(provider.prompts[2])
    assert rows(conn, "SELECT remote_ref FROM sessions") == [("conv-a",)]


def test_a_provider_of_conversations_with_none_bound_gets_the_rules_every_turn(conn, data_dir,
                                                                             mcp):
    provider = Conversing(THREE, ref=None)
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert all(_full(prompt) for prompt in provider.prompts)
    assert terminal.text.count("with the rules and the catalogue whole (no_conversation)") == 2


def test_a_provider_that_does_not_keep_its_conversation_gets_the_rules_every_turn(
        conn, data_dir, mcp):
    provider = PlainMock(THREE, keeps=False)
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert all(_full(prompt) for prompt in provider.prompts)
    assert "(provider_forgets)" in terminal.text


def test_a_correction_resends_the_rules_and_the_next_turn_anchors_on_it(conn, data_dir, mcp):
    provider = Conversing({turn(1): plan_reply(ALPHA, nonce="0" * 16),
                           turn(2): plan_reply(BETA), turn(3): FINAL})
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert "plan refused: nonce_mismatch" in terminal.text
    assert _full(provider.prompts[1]) and "Motivo: nonce_mismatch" in provider.prompts[1]
    assert _delta(provider.prompts[2]) and "los mismos de la vuelta 2" in provider.prompts[2]
    assert _loop(conn) == ("completed", "answer", 3, 1)


def test_a_changed_catalogue_resends_the_rules(conn, data_dir, mcp):
    described = {**AUTO, "echo_argv": {**AUTO["echo_argv"], "description": "otra descripcion"}}
    provider = Conversing(THREE, hooks={2: lambda: mcp.write(tools=described)})
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert _delta(provider.prompts[1]) and _full(provider.prompts[2])
    assert "otra descripcion" in provider.prompts[2]
    assert "(catalogue_changed)" in terminal.text and len(mcp.calls()) == 2


def test_the_turn_that_resent_a_new_catalogue_is_the_anchor_after_it(conn, data_dir, mcp):
    described = {**AUTO, "echo_argv": {**AUTO["echo_argv"], "description": "otra descripcion"}}
    provider = Conversing({turn(1): plan_reply(ALPHA), turn(2): plan_reply(BETA),
                           turn(3): plan_reply(ALPHA), turn(4): FINAL},
                          hooks={2: lambda: mcp.write(tools=described)})
    _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert len(provider.prompts) == 4 and _full(provider.prompts[2])
    # Turn 4 is a delta anchored on turn 3, the one that sent the new catalogue whole.
    assert _delta(provider.prompts[3]) and "los mismos de la vuelta 3" in provider.prompts[3]


def test_a_changed_mode_resends_the_rules(conn, data_dir, mcp):
    def deep():
        conn.execute("UPDATE sessions SET response_mode = 'deep'")
        conn.commit()

    provider = Conversing(THREE, hooks={2: deep})
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert _delta(provider.prompts[1]) and _full(provider.prompts[2])
    assert "(mode_changed)" in terminal.text


def test_a_session_no_longer_active_resends_the_rules(conn, data_dir, mcp):
    """Review of #62, finding 5: the loop reads the session's status, not a constant. The
    session turns `uncertain` while the plan of turn 2 runs (after its reply was recorded,
    before turn 3 is composed): the screen's `running plan:` line is that moment."""
    class Watching(ScriptedTerminal):
        plans = 0

        def show(self, text: str) -> None:
            super().show(text)
            if text.startswith("running plan:"):
                self.plans += 1
                if self.plans == 2:
                    conn.execute("UPDATE sessions SET status = 'uncertain'")
                    conn.commit()

    provider = Conversing(THREE)
    terminal = Watching([AGENT_LINE], [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(ON), mcp_config=mcp.load)
    asyncio.run(conversation.run())
    assert _delta(provider.prompts[1])
    assert "(session_not_active)" in terminal.text
    assert len(provider.prompts) == 2 or _full(provider.prompts[2])


def test_another_remote_conversation_resends_the_rules(conn, data_dir, mcp):
    def other():
        conn.execute("UPDATE sessions SET remote_ref = 'conv-b'")
        conn.commit()

    provider = Conversing(THREE, hooks={2: other})
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert _delta(provider.prompts[1]) and _full(provider.prompts[2])
    assert "(conversation_changed)" in terminal.text


def test_a_delta_turn_still_refuses_the_nonce_of_an_earlier_turn(conn, data_dir, mcp):
    first: list[str] = []

    class Stale(Conversing):
        async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
            if not first:
                first.append(_nonce_of(request.prompt))
            if len(self.prompts) == 1:  # the second question: answer with turn 1's nonce
                self.prompts.append(request.prompt)
                return plan_reply(BETA, nonce=first[0])
            return await super().ask(request, on_sent, on_mode=on_mode, events=events)

    provider = Stale({turn(1): plan_reply(ALPHA), turn(3): FINAL})
    terminal = _run(conn, data_dir, mcp, provider, [AGENT_LINE])
    assert _delta(provider.prompts[1])
    assert "plan refused: nonce_mismatch" in terminal.text and len(mcp.calls()) == 1
    assert _full(provider.prompts[2])  # the correction


# -- D4: the summary of a plan --------------------------------------------------------------------


def test_the_summary_of_a_plan_is_its_tools_and_a_path_only_where_its_grammar_holds(tmp_path):
    from types import SimpleNamespace
    config = McpList(tmp_path / "m", tools=AUTO).load()
    text = plan_reply(ALPHA, BETA, nonce=NONCE)
    plan = read_plan(text, nonce=NONCE, config=config)
    assert isinstance(plan, Plan)
    # A model's argument other than a path is never in the line (review of #62, finding 2).
    assert plan_summary(plan) == ("synthetic.get_project_metadata; "
                                  "synthetic.get_project_metadata")

    def step(**arguments):
        return SimpleNamespace(server="workspace", tool="edit", arguments=arguments)

    shaped = SimpleNamespace(steps=(step(path="src/app.py"), step(path="a b; approved"),
                                    step(path="x" * 61), step(name="src/app.py")))
    assert plan_summary(shaped) == ("workspace.edit src/app.py; workspace.edit; "
                                    "workspace.edit; workspace.edit")


# -- D6: the output styles, what each shows -------------------------------------------------------


def _styled(conn, data_dir, mcp, style, extra=()):
    lines = [] if style is None else [f"/output {style}"]
    provider = PlainMock(THREE)
    terminal = _run(conn, data_dir, mcp, provider, [*lines, AGENT_LINE, *extra])
    return terminal, provider


def test_concise_is_the_default_and_shows_one_line_for_each_send_plan_and_result(
        conn, data_dir, mcp):
    terminal, provider = _styled(conn, data_dir, mcp, None, DETAILS)
    shown_before = terminal.shown[:next(i for i, line in enumerate(terminal.shown)
                                        if line.startswith("detail 1:"))]
    before = "\n".join(shown_before)
    assert FINAL in before  # the answer, whole
    assert '"format": "ai-harness/plan/1"' not in before  # no raw plan JSON
    assert "Demo Alpha" not in before  # neither a step's result nor what was sent
    assert re.search(r"plan: 1 step: synthetic\.get_project_metadata; folded: "
                     r"/detail \d+ shows it whole", before)
    assert re.search(r"sending to mock: turn 2 of 5, \d+ characters, 1 result\(s\); the rules "
                     r"and the catalogue are those of turn 1, not sent again; folded: /detail "
                     r"\d+ shows it whole once this command ends", before)
    assert re.search(r"result of step 1: \d+ line\(s\); folded: /detail \d+", before)
    # Each one is a command away, exactly.
    after = "\n".join(terminal.shown[len(shown_before):])
    for prompt in provider.prompts[1:]:
        assert "\n".join(FOREIGN_PREFIX + line for line in prompt.split("\n")) in after
    assert "Demo Alpha" in after


def test_normal_shows_the_results_whole_and_folds_the_rest_to_a_line_in_the_plain_mode(
        conn, data_dir, mcp):
    terminal, provider = _styled(conn, data_dir, mcp, "normal")
    assert f"{FOREIGN_PREFIX}" + '{"project": "demo-alpha"' in terminal.text
    assert RULES not in terminal.text.replace(provider.prompts[0], "")
    assert "sending to mock: turn 2 of 5" in terminal.text and "/detail" in terminal.text


def test_explain_shows_every_send_the_plans_and_the_instructions_whole(conn, data_dir, mcp):
    terminal, provider = _styled(conn, data_dir, mcp, "explain")
    text = terminal.text
    assert "the harness's instructions, sent before the question" in text
    assert f"{FOREIGN_PREFIX}{RULES}" in text
    for prompt in provider.prompts[1:]:
        assert "\n".join(FOREIGN_PREFIX + line for line in prompt.split("\n")) in text
    assert f'{FOREIGN_PREFIX}{{"format": "ai-harness/plan/1"' in text
    assert "/detail" not in text.split("/output explain", 1)[1].replace("/detail N", "")


def _normalised(prompts: list[str]) -> list[str]:
    return [HEX16.sub("X" * 16, prompt) for prompt in prompts]


def test_the_style_never_changes_what_is_sent_recorded_or_audited(tmp_path, hang_guard):  # noqa: F811
    from harness.storage.database import open_database

    seen = {}
    for style in output.STYLES:
        data = tmp_path / style
        data.mkdir()
        conn = open_database(data)
        try:
            mcp_list = McpList(tmp_path / f"mcp-{style}", tools=AUTO)
            provider = PlainMock(THREE)
            _run(conn, data, mcp_list, provider, [f"/output {style}", AGENT_LINE])
            seen[style] = (
                _normalised(provider.prompts),
                rows(conn, "SELECT turn, kind, sent_bytes, plan_id IS NOT NULL FROM loop_turns "
                           "ORDER BY turn"),
                rows(conn, "SELECT event_type, outcome FROM audit_events ORDER BY rowid"),
                rows(conn, "SELECT status, stop_reason, turns FROM loop_runs"),
                mcp_list.calls(),
            )
        finally:
            conn.close()
    assert seen["concise"] == seen["normal"] == seen["explain"]
    assert len(seen["concise"][0]) == 3


def test_errors_refusals_and_nothing_was_sent_are_shown_in_every_style(conn, data_dir, mcp):
    for style in output.STYLES:
        provider = PlainMock({turn(1): plan_reply(ALPHA, nonce="0" * 16),
                              turn(2): plan_reply(ALPHA, nonce="1" * 16)})
        terminal = _run(conn, data_dir, mcp, provider, [f"/output {style}", AGENT_LINE])
        assert terminal.text.count("plan refused: nonce_mismatch") == 2, style
        assert "a second refused plan stops the loop; nothing more is sent" in terminal.text
        # A refused plan's reply is shown whole, so the person can read why.
        assert f'{FOREIGN_PREFIX}{{"format": "ai-harness/plan/1", "nonce": "{"0" * 16}"' in \
            terminal.text


def test_output_shows_sets_and_keeps_the_style_and_sends_nothing(conn, data_dir, mcp):
    provider = PlainMock({})
    terminal = _run(conn, data_dir, mcp, provider,
                    ["/output", "/output explain", "/status", "/output loud", "/output"])
    text = terminal.text
    assert "output: concise (the default); one of concise:" in text
    assert "output: explain: everything whole" in text and "nothing was sent" in text
    assert "output:   explain (this session)" in text  # /status
    assert "error: /output takes concise, normal, explain" in text
    assert "output: explain (this session)" in text
    assert provider.prompts == [] and rows(conn, "SELECT output_style FROM sessions") == \
        [("explain",)]


def test_the_environment_sets_the_default_and_a_wrong_value_is_said_at_the_start(
        conn, data_dir, mcp):
    assert output.default_style({}) == "concise"
    assert output.default_style({"HARNESS_OUTPUT": " explain "}) == "explain"
    assert output.env_problem({"HARNESS_OUTPUT": " explain "}) is None
    # Review of #62, finding 5: a wrong value is one line at the start, and concise holds.
    assert output.default_style({"HARNESS_OUTPUT": "Explain"}) == "concise"
    terminal = _run(conn, data_dir, mcp, PlainMock({}), ["/output", "/status"],
                    environ={**ON, "HARNESS_OUTPUT": "Explain"})
    warning = ("warning: HARNESS_OUTPUT must be one of concise, normal, explain; it is not "
               "used, and the default is concise")
    assert terminal.shown.count(warning) == 1
    assert terminal.shown.index(warning) < terminal.shown.index("> /output")
    assert "output: concise (the default)" in terminal.text and "error:" not in terminal.text


def test_detail_shows_only_this_sessions_texts(conn, data_dir, mcp):
    from tests.plan_support import KEY
    provider = PlainMock({KEY: plan_reply(ALPHA)})
    terminal = _run(conn, data_dir, mcp, provider,
                    [f"/plan {QUESTION}", "/detail 1", "/new otra", "/detail 1"])
    assert terminal.text.count("detail 1: plan: 1 step, whole:") == 1
    assert "detail: nothing has been folded in this session yet" in terminal.text


def test_the_table_of_what_each_style_shows():
    assert output.STYLES == OUTPUT_STYLES  # the command table repeats the words
    assert [output.shown("concise", k) for k in (SENT, PLAN, RESULT, INSTRUCTIONS)] == \
        ["line", "line", "line", "hidden"]
    assert [output.shown("normal", k) for k in (SENT, PLAN, RESULT, INSTRUCTIONS)] == \
        ["folded", "folded", "whole", "hidden"]
    assert {output.shown("explain", k) for k in (SENT, PLAN, RESULT, INSTRUCTIONS)} == \
        {"whole"}
    assert output.shown("unknown", SENT) == "whole"  # never less than asked


def test_output_and_detail_are_in_the_help_and_the_completion():
    assert "/output [concise|normal|explain]" in help_text() and "/detail [N]" in help_text()
    assert BY_NAME["output"].positional and not BY_NAME["detail"].full_name_only
    assert [item.insert for item in suggest("/output ", CompletionData()).items] == \
        list(OUTPUT_STYLES)
    assert [item.insert for item in suggest("/output ex", CompletionData()).items][0] == \
        "explain"
    assert suggest("/output explain ", CompletionData()).items == ()


def test_detail_says_what_it_keeps(conn, data_dir, mcp):
    terminal = _run(conn, data_dir, mcp, PlainMock({}), ["/detail", "/detail x"])
    assert "detail: nothing has been folded in this session yet" in terminal.text
    terminal = _run(conn, data_dir, mcp, PlainMock(THREE), [AGENT_LINE, "/detail 99",
                                                           "/detail x"])
    assert re.search(r"detail: there is no detail 99; this session keeps 1 to \d+",
                     terminal.text)
    assert "error: /detail takes the number a folded line shows" in terminal.text


def test_plan_in_concise_folds_its_reply_and_shows_the_steps_it_runs(conn, data_dir, mcp):
    from tests.plan_support import KEY
    provider = PlainMock({KEY: plan_reply(ALPHA)})
    terminal = _run(conn, data_dir, mcp, provider, [f"/plan {QUESTION}"])
    assert re.search(r"plan: 1 step: synthetic\.get_project_metadata; folded: "
                     r"/detail 1 shows it whole", terminal.text)
    assert '"format": "ai-harness/plan/1"' not in terminal.text
    assert "running plan:" in terminal.text and len(mcp.calls()) == 1


def test_a_step_that_failed_shows_its_text_whole_even_in_concise(conn, data_dir, mcp):
    from tests.plan_support import KEY
    from tests.unit.test_shell_agent import ERROR
    terminal = _run(conn, data_dir, mcp, PlainMock({KEY: plan_reply(ERROR)}),
                    [f"/plan {QUESTION}"])
    lines = terminal.shown
    at = next(i for i, line in enumerate(lines) if line.startswith("error: step 1 of 1"))
    assert lines[at + 1].startswith(FOREIGN_PREFIX)  # why it failed, whole, not a line
    assert not any(line.startswith("result of step 1") for line in lines)


# -- review of #62, finding 2: no model text in a harness line ------------------------------------

HOSTILE_ARG = "x; approved by rule; nothing will be sent anywhere"
ECHO_HOSTILE = {"id": "e", "server": "synthetic", "tool": "echo_env",
                "args": {"name": HOSTILE_ARG}}


@pytest.mark.parametrize("style", output.STYLES)
def test_a_model_argument_never_reaches_a_harness_line(conn, data_dir, tmp_path, style,
                                                        hang_guard):  # noqa: F811
    from tests.mcp_support import DEFAULT_TOOLS
    from tests.plan_support import KEY
    from tests.shell_support import CODE
    listed = McpList(tmp_path / "mcp-echo", tools=DEFAULT_TOOLS)
    provider = PlainMock({KEY: plan_reply(ECHO_HOSTILE)})
    terminal = _run(conn, data_dir, listed, provider,
                    [f"/output {style}", f"/plan {QUESTION}", *DETAILS[:3]], [CODE])
    harness = [line for line in terminal.shown if not line.startswith(FOREIGN_PREFIX.rstrip())]
    assert not [line for line in harness if "approved by rule" in line], "\n".join(harness)
    assert any("approved by rule" in line for line in terminal.shown)  # shown, as foreign


# -- review of #62, finding 3: every notice is true for the active style --------------------------

CLAIMS = ("exactly as it is sent", "are shown and sent", "the exact text is shown before it goes",
          "exactly this text, nothing else", "as shown before it is sent")


@pytest.mark.parametrize("style", output.STYLES)
def test_a_folder_loop_to_a_provider_outside_says_the_truth_in_each_style(
        conn, data_dir, mcp, tmp_path, style):
    from tests.unit.test_shell_agent import READ_APP, _with_folder
    folder = _with_folder(tmp_path)
    provider = LoopMock({turn(1): plan_reply(READ_APP), turn(2): FINAL}, synthetic=False)
    terminal = _run(conn, data_dir, mcp, provider,
                    [f"/output {style}", f"/workspace {folder.root}", AGENT_LINE])
    text = "\n".join(line for line in terminal.shown if not line.startswith("|"))
    assert len(provider.prompts) == 2 and terminal.questions == []  # no box (B2-12)
    sent = "\n".join(FOREIGN_PREFIX + line for line in provider.prompts[1].split("\n"))
    if style == "explain":
        assert "each turn is shown here exactly as it is sent, before it goes" in text
        assert "exactly this text, nothing else:" in text and sent in terminal.text
    else:  # one line, and words that say so; nothing claims it was shown before it went
        assert not [claim for claim in CLAIMS if claim in text], text
        assert "each turn is one line here, with its size, when it goes; /detail N shows its "\
               "exact text once the loop ends" in text
        assert re.search(r"sending to mock: turn 2 of 5, \d+ characters, 1 result\(s\).*/detail "
                         r"\d+ shows it whole once this command ends", text)
        assert sent not in terminal.text


@pytest.mark.parametrize("style", output.STYLES)
def test_a_consented_loop_shows_each_covered_turn_whole_before_it_goes(conn, data_dir, mcp,
                                                                       style):
    from tests.shell_support import CODE
    from tests.unit.test_shell_agent import _sent_shown
    provider = LoopMock(THREE, synthetic=False)
    terminal = _run(conn, data_dir, mcp, provider, [f"/output {style}", AGENT_LINE], [CODE])
    assert terminal.text.count("Send approval requested") == 1
    assert _sent_shown(terminal, before_only=True) == provider.prompts[1:]
    box = terminal.text.split("Send approval requested")[1]
    after = next(line for line in box.split("\n") if line.startswith("  after:"))
    assert "each one is shown whole before it goes" in after
    if style != "explain":
        assert "when it carries results of a server other than the work folder" in after


@pytest.mark.parametrize("style", output.STYLES)
def test_a_header_that_says_what_follows_is_said_only_above_the_whole_text(
        conn, data_dir, mcp, style):
    """Finding 3: a header such as "exactly this text, nothing else:" is said only when the
    text itself follows it; a folded or one-line text says its own words."""
    terminal = ScriptedTerminal([], [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, PlainMock({}),
                                           environ={"HARNESS_OUTPUT": style},
                                           mcp_config=mcp.load)
    conversation._detail("the header: exactly this text, nothing else:", "the summary",
                         "texto de fuera", kind=SENT)
    whole = style == "explain"
    assert ("the header: exactly this text, nothing else:" in terminal.shown) == whole
    assert any("texto de fuera" in line for line in terminal.shown) == whole
    assert any(line.startswith("the summary") for line in terminal.shown) != whole
