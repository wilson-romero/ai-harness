"""`workspace.write` and `workspace.edit` as steps of the agent (workspace-write D1, D8;
agent-by-default D3: a plain message, or `/agent`, proposes them; `/plan` is plan mode and
never writes).

The oracles: the bytes of the synthetic work folder (built in `tmp_path`), what the screen
showed (the box and its diff), the prompts the scripted Mock received, and the rows of
`tool_calls`, `workspace_writes` and `plan_runs`. Nothing real is read or written.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Plan, Refusal, read_plan
from harness.mcp.plan_prompt import build_catalogue
from harness.shell.conversation import PLAN_SAID
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import Folder
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, INTERRUPT, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import ON, Recording, turn
from tests.workspace_support import builder

ASK_READ = "lee el modulo de demo"
ASK_EDIT = "cambia el saludo"
ASK_WRITE = "crea una nota"
READ_APP = {"id": "a", "server": "workspace", "tool": "read", "args": {"path": "src/app.py"}}
EDIT_APP = {"id": "e", "server": "workspace", "tool": "edit",
            "args": {"path": "src/app.py", "old_lines": ['    return f"hello, {name}"'],
                     "new_lines": ['    return f"hola, {name}"']}}
WRITE_TODO = {"id": "w", "server": "workspace", "tool": "write",
              "args": {"path": "docs/todo.md", "lines": ["# Pendiente", "", "- probar"]}}
WRITE_NOTE = {"id": "n", "server": "workspace", "tool": "write",
              "args": {"path": "docs/note.md", "lines": ["segunda"]}}
NO_LIST = LoadedConfig(None)
NONCE = "0123456789abcdef"


APP_BEFORE = (builder.TREE / "src" / "app.py").read_bytes()


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _run(conn, data_dir, folder, responses, lines, approvals=(), environ=None,
         terminal_class=ScriptedTerminal, clock=None):
    provider = Recording(responses)
    terminal = terminal_class([f"/workspace {folder.root}", *lines], list(approvals))
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(environ or {}),
                                           mcp_config=lambda: NO_LIST, clock=clock)
    asyncio.run(conversation.run())
    return terminal.text, provider


def _writes(conn):
    return rows(conn, "SELECT c.tool, c.status, w.kind, w.code, w.approval, w.state "
                      "FROM tool_calls c JOIN workspace_writes w USING (call_id) "
                      "ORDER BY c.created_at, c.rowid")


def _app(folder) -> bytes:
    return (folder.root / "src" / "app.py").read_bytes()


def _read(text, config):
    return read_plan(text, nonce=NONCE, config=config)


def _reply(*steps):
    return plan_reply(*steps, nonce=NONCE)


# -- the plan reader ---------------------------------------------------------------------------


def _view(folder, *, writes=True):
    return workspace.with_workspace(NO_LIST, Folder(Root(folder.root.resolve(), 0, 0)),
                                    b"k" * 32, writes=writes)


def test_a_write_step_is_read_as_a_write_never_by_rule(folder):
    plan = _read(_reply(WRITE_TODO), _view(folder))
    assert isinstance(plan, Plan) and plan.writes and not plan.by_rule
    assert plan.steps[0].operation == "write" and not plan.steps[0].auto_read


def test_a_plan_mixing_reads_and_writes_is_refused(folder):
    result = _read(_reply(READ_APP, WRITE_TODO), _view(folder))
    assert isinstance(result, Refusal) and result.reason == "mixed_plan"


def test_plan_modes_view_has_no_write_tool(folder):
    result = _read(_reply(WRITE_TODO), _view(folder, writes=False))
    assert isinstance(result, Refusal) and result.reason == "tool_not_allowed"
    catalogue = build_catalogue(_view(folder, writes=False), writes=True)
    assert "workspace.write(" not in catalogue.text and catalogue.offered_writes == 0


def test_plans_catalogue_offers_the_two_writes_only_when_asked(folder):
    assert "workspace.write(" not in build_catalogue(_view(folder)).text
    catalogue = build_catalogue(_view(folder), writes=True)
    assert "workspace.write(" in catalogue.text and "workspace.edit(" in catalogue.text
    assert catalogue.offered_writes == 2


def test_the_gateway_never_runs_a_write_even_if_asked_directly(conn, data_dir, folder):
    from harness.mcp.policy import decide_before_start, parse_arguments
    view = _view(folder)
    decision = decide_before_start(view, "workspace", "write",
                                   parse_arguments('{"path": "docs/x.md", "lines": ["x"]}'))
    assert not decision.allowed and decision.reason == "write_requires_approval"


def test_a_local_list_cannot_declare_a_lines_argument(tmp_path):
    from harness.mcp.config import ConfigError, load_config
    from tests.mcp_support import server_entry, write_config
    state = tmp_path / "state"
    state.mkdir()
    import copy
    entry = copy.deepcopy(server_entry(state))  # its tools are a shared table: never mutated
    first = next(iter(entry["tools"]))
    entry["tools"][first]["arguments"] = {"text": {"type": "lines", "max_items": 3,
                                                   "max_length": 10}}
    path = write_config(tmp_path / "mcp.local.json", {"synthetic": entry})
    path.chmod(0o600)
    with pytest.raises(ConfigError, match="reserved_argument_type"):
        load_config({"HARNESS_MCP_CONFIG": str(path)})


# -- a plain message: one box per file ----------------------------------------------------------
# Each message is a loop: its first turn holds the message (the scripted Mock answers it with a
# plan); the next turn carries what became of it and gets the Mock's plain answer, no plan.


def test_a_message_reads_then_edits_with_the_exact_diff_and_one_box(conn, data_dir, folder):
    text, provider = _run(conn, data_dir, folder, {
        ASK_READ: plan_reply(READ_APP), ASK_EDIT: plan_reply(EDIT_APP)},
        [ASK_READ, ASK_EDIT], approvals=[CODE])
    assert _app(folder) == APP_BEFORE.replace(b"hello", b"hola")
    assert "Edit approval requested" in text
    assert '-    return f"hello, {name}"' in text and '+    return f"hola, {name}"' in text
    assert "with your account, with no sandbox" in text
    assert "workspace.write(" in provider.prompts[0]  # the agent offers the writes
    assert "written: step 1 of 1 (e): workspace.edit src/app.py" in text
    assert _writes(conn) == [("edit", "completed", "edit", "ok", "granted", "applied")]
    assert rows(conn, "SELECT status FROM plan_runs ORDER BY created_at")[-1] == ("completed",)
    assert 'hola' not in " ".join(provider.prompts[:-1])


def test_an_edit_of_a_file_not_read_in_this_session_is_refused(conn, data_dir, folder):
    text, _ = _run(conn, data_dir, folder, {ASK_EDIT: plan_reply(EDIT_APP)},
                   [ASK_EDIT], approvals=[CODE])
    assert "refused: step 1 of 1 (e): workspace.edit src/app.py: not_read" in text
    assert "Edit approval requested" not in text and _app(folder) == APP_BEFORE
    assert _writes(conn) == [("edit", "failed", "edit", "not_read", "not_asked", "refused")]


def test_a_rejected_box_writes_nothing(conn, data_dir, folder):
    text, _ = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO)},
                   [ASK_WRITE], approvals=["n", "reject"])
    assert not (folder.root / "docs" / "todo.md").exists()
    assert "not written: step 1 of 1 (w)" in text
    assert _writes(conn) == [("write", "denied", "create", "ok", "rejected", "not_approved")]


def test_a_write_plan_asks_each_file_and_stops_at_the_first_not_written(conn, data_dir,
                                                                       folder):
    text, _ = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO, WRITE_NOTE)},
                   [ASK_WRITE], approvals=[CODE, "n", "reject"])
    assert (folder.root / "docs" / "todo.md").read_bytes() == b"# Pendiente\n\n- probar\n"
    assert not (folder.root / "docs" / "note.md").exists()
    assert text.count("Write approval requested") == 2
    assert _writes(conn) == [("write", "completed", "create", "ok", "granted", "applied"),
                             ("write", "denied", "create", "ok", "rejected", "not_approved")]


def test_a_box_answered_after_it_expired_writes_nothing(conn, data_dir, folder):
    times = [datetime(2026, 11, 28, 12, 0, tzinfo=UTC)]

    class Late(ScriptedTerminal):
        def ask(self, question):
            times.append(times[-1] + timedelta(seconds=901))
            return super().ask(question)

    text, _ = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO)},
                   [ASK_WRITE], approvals=[CODE], terminal_class=Late,
                   clock=lambda: times[-1])
    assert not (folder.root / "docs" / "todo.md").exists()
    assert _writes(conn) == [("write", "denied", "create", "ok", "expired", "not_approved")]


def test_ctrl_c_at_the_box_writes_nothing(conn, data_dir, folder):
    class Interrupted(ScriptedTerminal):
        def ask(self, question):
            asyncio.current_task().cancel()
            return super().ask(question)

    text, _ = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO)},
                   [ASK_WRITE], approvals=[CODE], terminal_class=Interrupted)
    assert not (folder.root / "docs" / "todo.md").exists()
    assert [row[4] for row in _writes(conn)] in ([], ["undecided"])


def test_no_answer_at_the_box_writes_nothing(conn, data_dir, folder):
    _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO)},
         [ASK_WRITE], approvals=[INTERRUPT])
    assert not (folder.root / "docs" / "todo.md").exists()
    assert _writes(conn) == [("write", "denied", "create", "ok", "undecided", "not_approved")]


def test_the_auto_read_rule_never_approves_a_write(conn, data_dir, folder):
    # Every argument of `write` but `lines` is bounded, and the rule is on: still one box.
    text, _ = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(WRITE_TODO)},
                   [ASK_WRITE], approvals=[None],
                   environ={"HARNESS_AUTO_READ": "on"})
    assert "Write approval requested" in text
    assert not (folder.root / "docs" / "todo.md").exists()
    assert rows(conn, "SELECT COUNT(*) FROM plan_runs WHERE means = 'rule'") == [(0,)]


def test_a_write_holding_a_credential_is_refused_before_any_box(conn, data_dir, folder):
    # The plan reader refuses it first (`credential_in_plan`); the writer would refuse it too
    # (`credential_in_content`, tests/unit/test_workspace_write.py).
    secret = {"id": "s", "server": "workspace", "tool": "write",
              "args": {"path": "docs/keys.md", "lines": [builder.fake_aws_key()]}}
    text, provider = _run(conn, data_dir, folder, {ASK_WRITE: plan_reply(secret)},
                          [ASK_WRITE])
    assert not (folder.root / "docs" / "keys.md").exists()
    assert "Write approval requested" not in text and "credential_in_plan" in text
    assert builder.fake_aws_key() not in text
    assert not any(builder.fake_aws_key() in prompt for prompt in provider.prompts[1:])
    assert _writes(conn) == []


# -- the agent writes only through its boxes; /plan never writes (agent-by-default) -----------


def test_an_edit_whose_indentation_is_written_as_escapes_applies_with_real_spaces(
        conn, data_dir, folder):
    """The model writes indentation as `\\u0020` (the page merges runs of spaces): the plan
    reads them as spaces, the edit applies after its box, and the person never sees escapes."""
    escaped = plan_reply(EDIT_APP).replace('"    return', '"' + "\\u0020" * 4 + "return")
    assert escaped.count("\\u0020" * 4) == 2
    text, _ = _run(conn, data_dir, folder, {
        turn(1): plan_reply(READ_APP), turn(2): escaped, turn(3): "Respuesta final sintetica."},
        [f"/agent {ASK_EDIT}"], approvals=[CODE], environ=ON)
    assert _app(folder) == APP_BEFORE.replace(b"hello", b"hola")
    assert b'    return f"hola, {name}"' in _app(folder)
    assert "\\u0020" not in text


def test_agent_reads_then_edits_after_its_box_and_tells_the_model(conn, data_dir, folder):
    """agent-by-default D3 (lifts workspace-write D6, «/agent does not write»): the read runs
    by rule, the edit asks its box, and what became of it goes back in the next turn."""
    text, provider = _run(conn, data_dir, folder, {
        turn(1): plan_reply(READ_APP), turn(2): plan_reply(EDIT_APP),
        turn(3): "Respuesta final sintetica."},
        [f"/agent {ASK_EDIT}"], approvals=[CODE], environ=ON)
    assert _app(folder) == APP_BEFORE.replace(b"hello", b"hola")
    assert text.count("Edit approval requested") == 1
    # the read, as JSON, its indentation as escapes the chat page cannot merge
    assert ' "\\u0020\\u0020\\u0020\\u0020return f\\"hello, {name}\\"",' in provider.prompts[1]
    assert "workspace.write(" in provider.prompts[0]
    assert len(provider.prompts) == 3
    assert "escrito (" in provider.prompts[2]
    assert "la persona aprobó su diff" in provider.prompts[2]
    assert _writes(conn) == [("edit", "completed", "edit", "ok", "granted", "applied")]


def test_a_plan_of_writes_without_a_writer_is_refused(conn, data_dir, folder):
    # The second layer: were plan mode's view to offer the writes, `approve_and_run` still
    # refuses a plan of writes when no writer was given, and writes nothing.
    from harness.mcp.plan_flow import PlanSetting, approve_and_run

    said = []

    class View:
        def say(self, line):
            said.append(line)

    plan = _read(_reply(WRITE_TODO), _view(folder))
    setting = PlanSetting(data_dir=data_dir, environ={}, load_config=lambda: _view(folder),
                          ttl_s=900, loop_to="mock", run_writes=None, plan_mode=True)
    outcome = asyncio.run(approve_and_run(plan, None, None, _view(folder), conn, View(),
                                          ScriptedTerminal([]), setting))
    assert outcome.kind == "refused"
    assert any("writes_not_offered" in line for line in said)
    assert not (folder.root / "docs" / "todo.md").exists()


def test_plan_mode_cannot_write_even_when_the_model_asks(conn, data_dir, folder):
    text, provider = _run(conn, data_dir, folder, {
        turn(1): plan_reply(READ_APP), turn(2): plan_reply(EDIT_APP),
        turn(3): "Respuesta final sintetica."},
        [f"/plan {ASK_EDIT}"], approvals=[CODE, CODE, CODE], environ=ON)
    assert _app(folder) == APP_BEFORE
    assert "Edit approval requested" not in text
    assert "workspace.write(" not in provider.prompts[0]
    assert "tool_not_allowed" in text
    assert _writes(conn) == []


# -- the launch folder as the default work folder (workspace-tools B2-10) -----------------------


def _launched(conn, data_dir, launch, responses, lines, approvals=(), environ=None,
              synthetic=True):
    """`chat` started in `launch`, with no `/workspace` line: the default folder only."""
    provider = Recording(responses, synthetic)
    terminal = ScriptedTerminal(list(lines), list(approvals))
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(environ or {}),
                                           mcp_config=lambda: NO_LIST, launch_folder=launch)
    asyncio.run(conversation.run())
    return terminal.text, provider


def test_the_launch_folder_says_changes_always_ask(conn, data_dir, folder):
    text, _ = _launched(conn, data_dir, folder.root, {}, [], environ=ON)
    assert "(the folder chat started in); type what you want: the model may read files here " \
           "and what it reads goes to mock without asking" in text
    assert "changes always ask: a message can propose to create or edit files, each one shown " \
           "as its exact diff in its own box, and nothing is written unless you approve it; " \
           f"{PLAN_SAID}; /workspace off removes it" in text


def test_with_sending_on_by_default_a_write_still_asks_its_box(conn, data_dir, folder):
    """workspace-tools B2-12 (no consent step for reads and sends) changes nothing for
    writes: with a provider outside the machine, an edit of the agent still shows its exact
    diff in its box and a rejection writes nothing."""
    text, _ = _launched(conn, data_dir, folder.root, {
        ASK_READ: plan_reply(READ_APP), ASK_EDIT: plan_reply(EDIT_APP)},
        [ASK_READ, ASK_EDIT], approvals=["n", "reject"], environ=ON, synthetic=False)
    assert "/workspace send off stops sending" in text  # sending is on
    assert text.count("Edit approval requested") == 1
    assert '-    return f"hello, {name}"' in text and '+    return f"hola, {name}"' in text
    assert _app(folder) == APP_BEFORE
    assert _writes(conn) == [("edit", "denied", "edit", "ok", "rejected", "not_approved")]


def test_a_launch_folder_write_still_asks_one_exact_diff_box_per_file(conn, data_dir, folder):
    text, provider = _launched(conn, data_dir, folder.root, {
        ASK_READ: plan_reply(READ_APP), ASK_EDIT: plan_reply(EDIT_APP),
        ASK_WRITE: plan_reply(WRITE_TODO, WRITE_NOTE)},
        [ASK_READ, ASK_EDIT, ASK_WRITE],
        approvals=[CODE, CODE, "n", "reject"])
    assert "workspace.write(" in provider.prompts[0]
    assert _app(folder) == APP_BEFORE.replace(b"hello", b"hola")
    assert '-    return f"hello, {name}"' in text and '+    return f"hola, {name}"' in text
    assert text.count("Edit approval requested") == 1
    assert text.count("Write approval requested") == 2
    assert (folder.root / "docs" / "todo.md").read_bytes() == b"# Pendiente\n\n- probar\n"
    assert not (folder.root / "docs" / "note.md").exists()
    assert _writes(conn) == [("edit", "completed", "edit", "ok", "granted", "applied"),
                             ("write", "completed", "create", "ok", "granted", "applied"),
                             ("write", "denied", "create", "ok", "rejected", "not_approved")]


def test_a_refused_launch_folder_offers_no_write(conn, data_dir):
    # The data directory fails `check_root` (data_dir): no folder, so no write tool and no box.
    text, provider = _launched(conn, data_dir, data_dir, {ASK_WRITE: plan_reply(WRITE_TODO)},
                               [ASK_WRITE], approvals=[CODE])
    assert "is refused: data_dir" in text
    assert not any("workspace.write(" in prompt for prompt in provider.prompts)
    assert "Write approval requested" not in text
    assert not (data_dir / "docs" / "todo.md").exists()
    assert _writes(conn) == []


def test_plan_mode_cannot_write_in_the_launch_folder(conn, data_dir, folder):
    text, provider = _launched(conn, data_dir, folder.root, {
        turn(1): plan_reply(READ_APP), turn(2): plan_reply(EDIT_APP),
        turn(3): "Respuesta final sintetica."},
        [f"/plan {ASK_EDIT}"], approvals=[CODE, CODE, CODE], environ=ON)
    assert _app(folder) == APP_BEFORE
    assert "Edit approval requested" not in text
    assert "workspace.write(" not in provider.prompts[0]
    assert _writes(conn) == []
