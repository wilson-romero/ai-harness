"""`workspace.glob` and `workspace.grep` in `/plan` and `/agent` (workspace-search D2, D7).

The oracles: what the screen showed, the prompts the scripted Mock received (what was sent),
the rows of `tool_calls`, `workspace_events` and `loop_runs`, and the bytes of the data
directory. The work folder is the synthetic fixture of `tests/fixtures/workspace/`.
"""

from __future__ import annotations

import asyncio

import pytest

from harness.mcp.config import LoadedConfig
from harness.mcp.plan_prompt import MAX_CATALOGUE_CHARS, build_catalogue
from harness.providers.mock import MockProvider
from harness.workspace import matcher
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import Folder
from tests.plan_support import plan_reply, rows
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.workspace_support import builder

QUESTION = "¿dónde se saluda?"
FINAL = "Respuesta final sintetica: en src/app.py."
# `normal` (loop-prompt-economy D6): the results whole, as these tests read them.
ON = {"HARNESS_LOOP_PROVIDERS": "mock", "HARNESS_OUTPUT": "normal"}
NO_LIST = LoadedConfig(None)


def step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


GREP = step("g", "grep", pattern="def greet")
GLOB = step("f", "glob", pattern="*.py")


def turn(k: int) -> str:
    return f"vuelta {k} de"


class Recording(MockProvider):
    def __init__(self, responses: dict, synthetic: bool = True) -> None:
        super().__init__(responses=responses)
        self.synthetic_content = synthetic
        self.prompts: list[str] = []

    async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
        self.prompts.append(request.prompt)
        return await super().ask(request, on_sent, on_mode=on_mode)


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _run(conn, data_dir, folder, provider, lines):
    terminal = ScriptedTerminal([f"/workspace {folder.root}", *lines], [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ=dict(ON),
                                           mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    return terminal


def _calls(conn) -> list[tuple]:
    return rows(conn, "SELECT c.tool, c.status, c.reason, e.code, c.plan_id IS NOT NULL "
                      "FROM tool_calls c JOIN workspace_events e USING (call_id) "
                      "WHERE c.server = 'workspace' ORDER BY c.created_at, c.rowid")


def _loop(conn) -> tuple:
    return rows(conn, "SELECT status, stop_reason, turns FROM loop_runs ORDER BY rowid "
                      "DESC LIMIT 1")[0]


def test_the_catalogue_offers_both_searches_in_short_lines_without_the_path(conn, data_dir,
                                                                           folder):
    provider = Recording({QUESTION: FINAL})
    _run(conn, data_dir, folder, provider, [f"/plan {QUESTION}"])
    prompt = provider.prompts[0]
    assert "workspace.glob(" in prompt and "workspace.grep(" in prompt
    assert str(folder.root.resolve()) not in prompt and "demo-alpha" not in prompt
    view = workspace.with_workspace(NO_LIST, Folder(Root(folder.root, 0, 0)), b"k" * 32,
                                    writes=False)
    lines = build_catalogue(view).lines
    searches = [line for line in lines if line.startswith(("workspace.glob", "workspace.grep"))]
    # Measured (tasks 3.1): 242 and 295 characters, no longer than read's own line (304);
    # tasks 8.3: 269 and 322 with the clause that says no path is the whole folder.
    assert [len(line) for line in searches] == [269, 322]
    assert all(line.endswith("; no path: the whole folder") for line in searches)
    assert len("\n".join(lines)) < MAX_CATALOGUE_CHARS


def test_grep_in_a_plan_runs_by_rule_and_is_shown_as_foreign_text(conn, data_dir, folder):
    provider = Recording({QUESTION: plan_reply(GREP)})
    terminal = _run(conn, data_dir, folder, provider, [f"/plan {QUESTION}"])
    assert "running plan:" in terminal.text and "Plan approval requested" not in terminal.text
    assert "| src/app.py:4: def greet(name: str) -> str:" in terminal.text
    assert terminal.questions == []
    assert _calls(conn) == [("grep", "completed", "allowed", "ok", 1)]


def test_agent_sends_what_glob_and_grep_found_without_a_box(conn, data_dir, folder):
    provider = Recording({turn(1): plan_reply(GLOB, GREP), turn(2): FINAL}, synthetic=False)
    terminal = _run(conn, data_dir, folder, provider, [f"/agent {QUESTION}"])
    assert terminal.questions == []
    assert len(provider.prompts) == 2
    assert "| src/util.py" in provider.prompts[1]
    assert "| src/app.py:4: def greet(name: str) -> str:" in provider.prompts[1]
    assert "and whose every argument is bounded" in terminal.text
    assert _loop(conn) == ("completed", "answer", 2)


@pytest.mark.parametrize("plan_step", [
    GREP,                                                     # a match
    step("p", "grep", pattern="def ("),                       # pattern_invalid
    step("e", "grep", pattern="x", path=".env"),              # denied_name
    step("t", "glob", pattern="../*"),                        # pattern_invalid
], ids=["match", "pattern_invalid", "denied", "glob_invalid"])
def test_with_send_off_nothing_of_a_search_leaves(conn, data_dir, folder, plan_step):
    provider = Recording({turn(1): plan_reply(plan_step), turn(2): FINAL}, synthetic=False)
    terminal = _run(conn, data_dir, folder, provider,
                    ["/workspace send off", f"/agent {QUESTION}"])
    assert len(provider.prompts) == 1
    assert "not sent: sending is off for this folder" in terminal.text
    assert _loop(conn) == ("stopped", "send_not_approved", 1)


def _slow(folder, monkeypatch) -> dict:
    (folder.root / "evil.txt").write_text("a" * 40 + "!\n", encoding="utf-8")
    return step("s", "grep", pattern="(a+)+$", path="evil.txt")


def _broken(folder, monkeypatch) -> dict:
    monkeypatch.setattr(matcher, "PYTHON", str(folder.root / "no-such-python"))
    return step("b", "grep", pattern="greet")


@pytest.mark.parametrize("arrange, code", [(_slow, "pattern_too_slow"),
                                           (_broken, "search_failed")],
                         ids=["pattern_too_slow", "search_failed"])
def test_with_send_off_nothing_of_a_failed_search_leaves(conn, data_dir, folder, monkeypatch,
                                                         arrange, code):
    provider = Recording({turn(1): plan_reply(arrange(folder, monkeypatch)), turn(2): FINAL},
                         synthetic=False)
    terminal = _run(conn, data_dir, folder, provider,
                    ["/workspace send off", f"/agent {QUESTION}"])
    assert [call[3] for call in _calls(conn)] == [code]  # the step did end with that code
    assert len(provider.prompts) == 1
    assert "not sent: sending is off for this folder" in terminal.text
    assert _loop(conn) == ("stopped", "send_not_approved", 1)


def test_an_invalid_pattern_is_audited_as_an_invalid_argument(conn, data_dir, folder):
    provider = Recording({QUESTION: plan_reply(step("p", "grep", pattern="def ("))})
    terminal = _run(conn, data_dir, folder, provider, [f"/plan {QUESTION}"])
    assert "refused: pattern_invalid" in terminal.text
    assert _calls(conn) == [("grep", "denied", "argument_invalid", "pattern_invalid", 1)]


@pytest.mark.parametrize("pattern, said", [
    ("café", "plan refused: argument_invalid (step p)"),
    ("x" * 65, "plan refused: argument_invalid (step p)"),
    ("tab\there", "steps[0].args.pattern; nothing was run"),  # the plan's string rule first
])
def test_a_pattern_outside_its_bounds_refuses_the_plan(conn, data_dir, folder, pattern, said):
    provider = Recording({QUESTION: plan_reply(step("p", "grep", pattern=pattern))})
    terminal = _run(conn, data_dir, folder, provider, [f"/plan {QUESTION}"])
    assert said in terminal.text
    assert _calls(conn) == []


def test_nothing_of_a_search_is_stored(conn, data_dir, folder):
    provider = Recording({turn(1): plan_reply(step("s", "grep", pattern="SENTINEL-LINE"),
                                              step("h", "glob", pattern="hostile*")),
                          turn(2): FINAL})
    _run(conn, data_dir, folder, provider, [f"/agent {QUESTION}"])
    assert builder.SENTINEL in provider.prompts[1]  # it was found and sent to the Mock
    conn.commit()
    stored = b"".join(p.read_bytes() for p in data_dir.rglob("*") if p.is_file())
    assert builder.SENTINEL.encode() not in stored  # the line found is nowhere on disk
    audit = [str(value) for table in ("tool_calls", "workspace_events")
             for row in rows(conn, f"SELECT * FROM {table}") for value in row]  # noqa: S608
    assert len(_calls(conn)) == 2
    assert not any(text in value for value in audit
                   for text in ("SENTINEL", "hostile", "demo-alpha"))  # nor pattern nor path
