"""The folder `chat` was started in as the default work folder (workspace-tools B2-10).

The launch folder is injected (`make_conversation(launch_folder=...)`, `ConversationDeps.
launch_folder`): no test depends on the real current directory of pytest, which is the
repository and so refused. It goes through the same `check_root` as `/workspace PATH`, gives
no consent, and a refusal never stops the conversation.
"""

from __future__ import annotations

import argparse
import asyncio

import pytest

from harness.shell import app
from harness.workspace import session as workspace
from harness.workspace.root import HARNESS_REPO
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import (
    FINAL,
    NO_LIST,
    ON,
    QUESTION,
    READ_APP,
    Recording,
    folder,  # noqa: F401 - the fixture
    turn,
)

LAUNCH = "the folder chat started in"


def _start(conn, data_dir, launch, lines=(), *, provider=None, approvals=(), environ=None):
    provider = provider if provider is not None else Recording({})
    terminal = ScriptedTerminal(list(lines), list(approvals))
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ=dict(environ or {}),
                                           mcp_config=lambda: NO_LIST, launch_folder=launch)
    asyncio.run(conversation.run())
    return terminal.text, conversation, provider


def _folder_audit(conn) -> list[tuple]:
    return rows(conn, "SELECT outcome, detail FROM audit_events WHERE event_type = "
                      "'workspace.folder' ORDER BY rowid")


# -- at start ----------------------------------------------------------------------------------


def test_chat_started_in_an_accepted_folder_takes_it_and_says_so(conn, data_dir, folder):
    root = folder.root.resolve()
    text, conversation, _ = _start(conn, data_dir, folder.root, ["/workspace", "/status"])
    assert conversation._workspace is not None and conversation._workspace.root.path == root
    assert f"workspace: {root} ({LAUNCH}); /plan and /agent can read it" in text
    assert "/workspace off removes it" in text
    assert f"workspace: {root} (from {LAUNCH}); send: not needed" in text  # /workspace
    assert f"workspace: {root}, send: not needed" in text  # /status
    assert conversation._panel().workspace == str(root)
    audit = _folder_audit(conn)
    assert [outcome for outcome, _ in audit] == ["set"]
    assert audit[0][1].endswith(";from=launch")
    assert all(str(root) not in d and "demo-alpha" not in d for _, d in audit)


def test_the_line_comes_after_the_header(conn, data_dir, folder):
    text, _, _ = _start(conn, data_dir, folder.root)
    assert text.index("ai-harness conversation") < text.index(f"({LAUNCH})")


@pytest.mark.parametrize("which, code", [("repo", "harness_repo"), ("home", "home"),
                                         ("data", "data_dir"), ("gone", "root_not_found")])
def test_chat_started_in_a_refused_folder_has_none_and_says_why(conn, data_dir, tmp_path,
                                                                which, code):
    home = tmp_path / "casa"
    home.mkdir()
    launch = {"repo": HARNESS_REPO, "home": home, "data": data_dir,
              "gone": tmp_path / "borrada"}[which]
    text, conversation, _ = _start(conn, data_dir, launch, ["/workspace", "/status"],
                                   environ={"HOME": str(home)})
    assert conversation._workspace is None
    assert f"workspace: - ({LAUNCH} is refused: {code}:" in text
    assert "/workspace PATH sets one" in text
    assert f"workspace: - (none set; {LAUNCH} was refused: {code}" in text  # /workspace
    assert "workspace: -" in text.split("sends:")[-1]  # /status
    assert [outcome for outcome, _ in _folder_audit(conn)] == [code]
    assert not any(str(launch) in d for _, d in _folder_audit(conn))


def test_a_check_that_fails_unexpectedly_never_stops_chat(conn, data_dir, folder, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(workspace, "choose", broken)
    text, conversation, _ = _start(conn, data_dir, folder.root, ["/status"])
    assert conversation._workspace is None
    assert f"workspace: - ({LAUNCH} could not be checked" in text
    assert "session:" in text and "Traceback" not in text


def test_without_a_launch_folder_nothing_changes(conn, data_dir):
    text, conversation, _ = _start(conn, data_dir, None, ["/workspace"])
    assert conversation._workspace is None
    assert LAUNCH not in text
    assert "workspace: - (none set; /workspace PATH sets one for this session)" in text
    assert _folder_audit(conn) == []


# -- /workspace PATH, /workspace off, /new and /resume -----------------------------------------


def test_workspace_path_still_changes_it_and_says_where_it_came_from(conn, data_dir, folder,
                                                                     tmp_path):
    other = tmp_path / "otra"
    other.mkdir()
    text, conversation, _ = _start(conn, data_dir, folder.root, [f"/workspace {other}",
                                                                 "/workspace"])
    assert conversation._workspace.root.path == other.resolve()
    assert f"workspace: {other.resolve()} (set with /workspace PATH); send:" in text


def test_off_removes_it_and_holds_for_the_run(conn, data_dir, folder):
    text, conversation, _ = _start(conn, data_dir, folder.root, [
        "/workspace off", "/workspace", "/new otra", "/workspace", "/sessions", "/resume 2",
        "/workspace"])
    assert conversation._workspace is None
    assert "workspace: - (the work folder tools are gone from /plan and /agent; " \
           f"{LAUNCH} stays off for this run)" in text
    assert text.count("workspace: - (removed with /workspace off; it stays off for this "
                      "run; /workspace PATH sets one)") == 3
    assert [outcome for outcome, _ in _folder_audit(conn)] == ["set", "off"]


def test_new_and_resume_bring_the_launch_folder_back_fresh(conn, data_dir, folder, tmp_path):
    other = tmp_path / "otra"
    other.mkdir()
    text, conversation, _ = _start(conn, data_dir, folder.root, [
        f"/workspace {other}", "/new otra", "/workspace", "/sessions", "/resume 2"])
    root = folder.root.resolve()
    assert conversation._workspace is not None and conversation._workspace.root.path == root
    # The folder set with /workspace PATH does not follow to another session (B2-1); the
    # launch folder comes back, checked again, as a new Folder (not the suspended one).
    assert text.count(f"workspace: {root} ({LAUNCH})") == 3
    assert f"workspace: {root} (from {LAUNCH})" in text
    assert [o for o, _ in _folder_audit(conn)] == ["set", "set", "set", "set"]


def test_a_new_session_gets_a_fresh_folder_not_a_suspended_one(conn, data_dir, folder):
    terminal = ScriptedTerminal(["/new otra"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording({}),
                                           environ={}, mcp_config=lambda: NO_LIST,
                                           launch_folder=folder.root)
    first = []

    original = conversation._switch_to

    def spy(taken, **kw):
        if conversation._workspace is not None:
            conversation._workspace.suspended = True
            first.append(conversation._workspace)
        return original(taken, **kw)

    conversation._switch_to = spy
    asyncio.run(conversation.run())
    assert first and conversation._workspace is not first[0]
    assert not conversation._workspace.suspended


def test_a_refused_launch_folder_is_said_again_on_new(conn, data_dir):
    text, conversation, _ = _start(conn, data_dir, HARNESS_REPO, ["/new otra"])
    assert conversation._workspace is None
    assert text.count(f"workspace: - ({LAUNCH} is refused: harness_repo") == 2


# -- consent and what leaves the machine -------------------------------------------------------


def test_the_launch_folder_gives_no_consent(conn, data_dir, folder):
    provider = Recording({turn(1): plan_reply(READ_APP), turn(2): FINAL}, synthetic=False)
    text, _, _ = _start(conn, data_dir, folder.root, [f"/agent {QUESTION}"],
                        provider=provider, approvals=[CODE, CODE], environ=ON)
    assert f"({LAUNCH}); /plan and /agent can read it" in text and "send: off for mock" in text
    assert "not sent: no consent for this folder" in text
    assert len(provider.prompts) == 1 and "greet" not in provider.prompts[0]
    assert rows(conn, "SELECT COUNT(*) FROM workspace_consents") == [(0,)]
    assert "Send consent requested" not in text


def test_with_the_mock_the_launch_folder_is_read_by_rule_and_nothing_else_is_sent(
        conn, data_dir, folder):
    provider = Recording({QUESTION: plan_reply(READ_APP)})
    text, _, _ = _start(conn, data_dir, folder.root, [f"/plan {QUESTION}"], provider=provider)
    assert "def greet(name: str) -> str:" in text
    assert len(provider.prompts) == 1  # /plan never sends results
    assert str(folder.root.resolve()) not in provider.prompts[0]  # the catalogue has no path


def test_the_path_is_never_written_to_the_database(conn, data_dir, folder):
    _start(conn, data_dir, folder.root, ["/workspace", "/new x", "/workspace off"])
    conn.commit()
    stored = b"".join(p.read_bytes() for p in data_dir.rglob("*") if p.is_file())
    assert str(folder.root.resolve()).encode() not in stored
    assert b"demo-alpha" not in stored


# -- the full screen ----------------------------------------------------------------------------


async def test_the_full_screen_says_the_launch_folder(tmp_path, folder):
    from tests.tui_support import Tui

    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({}), environ={}, mcp_config=lambda: NO_LIST,
              launch_folder=folder.root)
    async with tui.app.run_test(size=(100, 30)) as pilot:
        await tui.until(pilot, lambda: LAUNCH in tui.text())
        await tui.until(pilot, lambda: "demo-alpha" in tui.side())
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")


# -- main.py chat: the launch folder is the current directory, taken once ------------------------


def test_launch_folder_is_the_current_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert app.launch_folder() == tmp_path.resolve() or app.launch_folder() == tmp_path


def test_launch_folder_is_none_when_the_current_directory_is_gone(monkeypatch):
    def gone():
        raise FileNotFoundError("synthetic: the current directory was removed")

    monkeypatch.setattr(app.Path, "cwd", staticmethod(gone))
    assert app.launch_folder() is None


def test_run_chat_hands_the_folder_it_was_started_in(tmp_path, monkeypatch, folder):
    data = tmp_path / "datos"
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data))
    monkeypatch.setenv("HARNESS_PROVIDER", "mock")
    monkeypatch.setenv("COLUMNS", "10000")  # the real terminal's width would cut the line
    monkeypatch.chdir(folder.root)
    terminal = ScriptedTerminal(["/workspace"])
    args = argparse.Namespace(session=None, project=None, name=None, plain=True)
    assert app.run_chat(args, terminal) == 0
    root = folder.root.resolve()
    assert f"workspace: {root} (from {LAUNCH})" in terminal.text
