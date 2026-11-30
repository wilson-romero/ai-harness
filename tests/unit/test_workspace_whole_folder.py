"""workspace-search, follow-up of the owner's trial: a plan whose search named `path: "."`
was refused (`argument_invalid`). For the tools whose `path` is optional (list, glob, grep),
exactly `""`, `.` and `./` mean the work folder itself, as when `path` is left out; nothing
else is widened, and a required `path` is unchanged. Synthetic work folder and Mock only."""

from __future__ import annotations

import asyncio
import json

import pytest

from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Plan, Refusal, read_plan
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import PATH_HINT_OPTIONAL, PATH_HINT_REQUIRED, Folder
from tests.plan_support import plan_reply, rows
from tests.shell_support import ScriptedTerminal, make_conversation
from tests.unit.test_workspace_search_shell import ON, Recording, turn
from tests.workspace_support import builder

NONCE = "0123456789abcdef"
NO_LIST = LoadedConfig(None)
WHOLE = ["", ".", "./"]
OPTIONAL = {"list": {}, "glob": {"pattern": "*.py"}, "grep": {"pattern": "def greet"}}


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _view(folder):
    return workspace.with_workspace(NO_LIST, Folder(Root(folder.root.resolve(), 0, 0)),
                                    b"k" * 32, writes=True)


def _read(folder, tool: str, **args):
    step = {"id": "s", "server": "workspace", "tool": tool, "args": args}
    return read_plan(plan_reply(step, nonce=NONCE), nonce=NONCE, config=_view(folder))


@pytest.mark.parametrize("value", WHOLE, ids=["empty", "dot", "dot-slash"])
@pytest.mark.parametrize("tool", sorted(OPTIONAL))
def test_the_whole_folder_named_as_a_path_is_no_path(folder, tool, value):
    plan = _read(folder, tool, **OPTIONAL[tool], path=value)
    assert isinstance(plan, Plan), plan
    (step,) = plan.steps
    assert "path" not in step.arguments
    assert json.loads(step.canonical_arguments) == OPTIONAL[tool]
    assert '"path"' not in plan.canonical.decode()  # what is shown, hashed and run
    # still a read by rule with every argument bounded (code-mode A3-12)
    assert step.auto_read and step.free_argument is None and plan.by_rule
    assert plan.canonical == _read(folder, tool, **OPTIONAL[tool]).canonical


@pytest.mark.parametrize("value", ["..", "../", "/", "/etc", "~", "~/", ".//", "./src",
                                   " .", ". ", "./.", "..."])
@pytest.mark.parametrize("tool", sorted(OPTIONAL))
def test_nothing_else_is_widened(folder, tool, value):
    refusal = _read(folder, tool, **OPTIONAL[tool], path=value)
    assert isinstance(refusal, Refusal) and refusal.reason == "argument_invalid"


@pytest.mark.parametrize("value", WHOLE, ids=["empty", "dot", "dot-slash"])
@pytest.mark.parametrize("tool, args", [("read", {}), ("write", {"lines": ["x"]}),
                                        ("edit", {"old_lines": ["x"], "new_lines": ["y"]})])
def test_a_required_path_is_unchanged(folder, tool, args, value):
    refusal = _read(folder, tool, **args, path=value)
    assert isinstance(refusal, Refusal) and refusal.reason == "argument_invalid"
    assert "argument path" in refusal.detail


@pytest.mark.parametrize("tool", sorted(OPTIONAL))
def test_a_refused_optional_path_says_to_omit_it(folder, tool):
    refusal = _read(folder, tool, **OPTIONAL[tool], path="..")
    assert refusal.hint == PATH_HINT_OPTIONAL and "omite path" in refusal.hint


def test_a_refused_required_path_never_says_to_omit_it(folder):
    refusal = _read(folder, "read", path=".")
    assert refusal.hint == PATH_HINT_REQUIRED and "omite" not in refusal.hint


def test_another_refusal_has_no_hint(folder):
    refusal = _read(folder, "grep", pattern="x" * 65)
    assert refusal.reason == "argument_invalid" and refusal.hint is None


def test_an_mcp_server_s_path_gets_no_hint(tmp_path):
    from tests.plan_support import McpList

    config = McpList(tmp_path, tools={"lookup": {
        "operation": "read", "arguments": {"path": {"type": "string", "max_length": 8,
                                                    "pattern": "[a-z]+"}}}}).load()
    step = {"id": "s", "server": "synthetic", "tool": "lookup", "args": {"path": ".."}}
    refusal = read_plan(plan_reply(step, nonce=NONCE), nonce=NONCE, config=config)
    assert refusal.reason == "argument_invalid" and refusal.hint is None


def test_a_non_string_path_is_still_refused(folder):
    refusal = _read(folder, "grep", pattern="x", path=["."])
    assert isinstance(refusal, Refusal) and refusal.reason == "argument_invalid"


def test_the_agent_runs_a_search_of_the_whole_folder_by_rule(conn, data_dir, folder):
    """The trial's plan: a search of the whole folder, now run without a box."""
    grep = {"id": "buscar", "server": "workspace", "tool": "grep",
            "args": {"pattern": "def greet", "path": "."}}
    provider = Recording({turn(1): plan_reply(grep), turn(2): "Respuesta final sintetica."})
    terminal = ScriptedTerminal([f"/workspace {folder.root}", "/agent dónde se saluda"], [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ=dict(ON),
                                           mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    assert "plan refused" not in terminal.text and terminal.questions == []
    assert "| src/app.py:4: def greet(name: str) -> str:" in provider.prompts[1]
    assert rows(conn, "SELECT tool, status FROM tool_calls") == [("grep", "completed")]


def test_the_agent_s_correction_says_what_a_valid_path_looks_like(conn, data_dir, folder):
    grep = {"id": "buscar", "server": "workspace", "tool": "grep",
            "args": {"pattern": "def greet", "path": ".."}}
    provider = Recording({turn(1): plan_reply(grep), turn(2): "Respuesta final sintetica."})
    terminal = ScriptedTerminal([f"/workspace {folder.root}", "/agent dónde se saluda"], [])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ=dict(ON),
                                           mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    assert "plan refused: argument_invalid (step buscar)" in terminal.text
    assert PATH_HINT_OPTIONAL in provider.prompts[1]
