"""`/undo` as a command of the conversation (workspace-undo D7, D9): only the person types it,
in full; the model cannot name it in a plan; it works in the plain mode and on the full
screen. Synthetic folder in `tmp_path`, scripted Mock; nothing real is read or written."""

from __future__ import annotations

from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Refusal, read_plan
from harness.mcp.plan_prompt import build_catalogue
from harness.shell.commands import BY_NAME, help_text, resolve_name
from harness.shell.completion import CompletionData, suggest
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import TOOLS, Folder
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE
from tests.tui_support import SIZE, Tui
from tests.unit.test_shell_tui_buttons import _enabled
from tests.unit.test_workspace_shell import ON, Recording, turn
from tests.unit.test_workspace_undo import APP_AFTER, APP_BEFORE, READ_AND_EDIT, _app, _converse
from tests.unit.test_workspace_write_shell import ASK_EDIT, ASK_READ, EDIT_APP, READ_APP
from tests.workspace_support import builder

import pytest

NO_LIST = LoadedConfig(None)
NONCE = "0123456789abcdef"
UNDO_STEP = {"id": "u", "server": "workspace", "tool": "undo", "args": {}}


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _view(folder, *, writes=True):
    return workspace.with_workspace(NO_LIST, Folder(Root(folder.root.resolve(), 0, 0)),
                                    b"k" * 32, writes=writes)


# -- only the person ---------------------------------------------------------------------------


def test_undo_is_no_tool_of_the_work_folder():
    assert "undo" not in TOOLS


def test_a_plan_naming_undo_is_refused_in_plan_and_in_agent(folder):
    for writes in (True, False):
        result = read_plan(plan_reply(UNDO_STEP, nonce=NONCE), nonce=NONCE,
                           config=_view(folder, writes=writes))
        assert isinstance(result, Refusal) and result.reason == "tool_not_allowed"
        assert "workspace.undo" not in build_catalogue(_view(folder, writes=writes),
                                                       writes=writes).text


def test_a_plan_asking_to_undo_changes_nothing(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT], [CODE])
    assert _app(folder) == APP_AFTER
    from tests.unit.test_workspace_undo import RESPONSES
    RESPONSES["deshaz el cambio"] = plan_reply(UNDO_STEP)
    try:
        text = _converse(conn, data_dir, folder.root, ["/plan deshaz el cambio"], [CODE, CODE])
    finally:
        del RESPONSES["deshaz el cambio"]
    assert "tool_not_allowed" in text and "Undo approval requested" not in text
    assert _app(folder) == APP_AFTER
    assert rows(conn, "SELECT count(*) FROM workspace_undos") == [(0,)]


def test_agent_cannot_undo(conn, data_dir, folder):
    import asyncio

    from tests.shell_support import ScriptedTerminal, make_conversation

    session_text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT], [CODE])
    assert "written:" in session_text
    provider = Recording({turn(1): plan_reply(UNDO_STEP), turn(2): "Respuesta final."})
    terminal = ScriptedTerminal([f"/workspace {folder.root}", "/agent deshaz el cambio"],
                                [CODE, CODE])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider, environ=ON,
                                           mcp_config=lambda: NO_LIST)
    asyncio.run(conversation.run())
    assert "tool_not_allowed" in terminal.text and "Undo approval requested" not in terminal.text
    assert _app(folder) == APP_AFTER
    assert rows(conn, "SELECT count(*) FROM workspace_undos") == [(0,)]


def test_undo_is_typed_in_full_only(conn, data_dir, folder):
    assert BY_NAME["undo"].full_name_only and resolve_name("u") is None
    assert resolve_name("undo") == "undo"
    text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/u", "/und"], [CODE, CODE])
    assert "Undo approval requested" not in text and _app(folder) == APP_AFTER


def test_undo_takes_no_argument(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/undo src/app.py"],
                     [CODE, CODE])
    assert "Undo approval requested" not in text and _app(folder) == APP_AFTER


def test_undo_is_in_the_help_and_the_completion():
    assert "/undo" in help_text()
    found = suggest("/un", CompletionData())
    assert found.items[0].insert.strip() == "/undo"
    assert found.items[0].help == BY_NAME["undo"].summary


def test_undo_while_a_plan_is_running_is_refused(conn, data_dir, folder):
    from harness.core.errors import HarnessError
    from tests.shell_support import ScriptedTerminal, make_conversation

    conversation, _, _ = make_conversation(conn, data_dir, ScriptedTerminal(), Recording({}),
                                           environ={}, mcp_config=lambda: NO_LIST)
    conversation._plan_busy = True
    with pytest.raises(HarnessError, match="workspace_busy"):
        conversation._cmd_undo()


# -- the full screen ---------------------------------------------------------------------------


async def test_the_full_screen_undoes_with_its_buttons(tmp_path):
    built = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({ASK_READ: plan_reply(READ_APP),
                                   ASK_EDIT: plan_reply(EDIT_APP)}),
              arm_s=0.2, environ={}, mcp_config=lambda: NO_LIST)
    target = built.root / "src" / "app.py"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, f"/workspace {built.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, f"/plan {ASK_READ}")
        await tui.ready(pilot)
        await tui.send(pilot, f"/plan {ASK_EDIT}")
        await tui.approval_box(pilot)
        await pilot.press("end")  # Approve waits until the end of the diff is on the screen
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.read_bytes() == APP_AFTER)
        await tui.ready(pilot)
        await tui.send(pilot, "/undo")
        await tui.approval_box(pilot)
        await pilot.press("end")  # Approve waits until the end of the diff is on the screen
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.read_bytes() == APP_BEFORE)
        await tui.ready(pilot)
        assert "undone: src/app.py" in tui.text()
        await tui.send(pilot, "/exit")
