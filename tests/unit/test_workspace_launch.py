"""The folder `chat` was started in as the default work folder (workspace-tools B2-10).

The launch folder is injected (`make_conversation(launch_folder=...)`, `ConversationDeps.
launch_folder`): no test depends on the real current directory of pytest, which is the
repository and so refused. It goes through the same `check_root` as `/workspace PATH`, sends
what `/agent` reads unless `/workspace send off` (B2-12, like any accepted folder), and a
refusal never stops the conversation.
"""

from __future__ import annotations

import argparse
import asyncio

import pytest

from harness.shell import app
from harness.workspace import session as workspace
from harness.workspace.root import HARNESS_REPO
from tests.plan_support import plan_reply, rows
from tests.shell_support import ScriptedTerminal, make_conversation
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
# agent-by-default D4: the line says plainly that every change asks.
WRITES = ("changes always ask: a message can propose to create or edit files, each one shown as "
          "its exact diff in its own box, and nothing is written unless you approve it; /plan "
          "only plans: what it reads goes to the provider as for a message (/workspace send off "
          "stops it), and it writes nothing")
OFF = {"HARNESS_LOOP_PROVIDERS": "none"}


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
    text, conversation, _ = _start(conn, data_dir, folder.root, ["/workspace", "/status"],
                                   environ=ON)
    assert conversation._workspace is not None and conversation._workspace.root.path == root
    assert f"workspace: {root} ({LAUNCH}); type what you want: the model may read files here " \
           "and what it reads goes to mock without asking (mock is synthetic: nothing leaves " \
           f"this machine); {WRITES}; /workspace off removes it" in text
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


def _failing_folder_audit(monkeypatch):
    """The database refuses the `workspace.folder` audit row (a locked or broken file)."""
    import sqlite3

    from harness.shell import conversation as module
    real = module.repo.insert_audit

    def insert_audit(conn, *, event_type, **kwargs):
        if event_type == "workspace.folder":
            raise sqlite3.OperationalError("synthetic: database is locked")
        return real(conn, event_type=event_type, **kwargs)

    monkeypatch.setattr(module.repo, "insert_audit", insert_audit)


def test_an_audit_that_fails_on_an_accepted_folder_never_stops_chat(conn, data_dir, folder,
                                                                    monkeypatch):
    """Independent review, finding d: the docstring says `_launch_workspace` never raises;
    the audit row was written outside its `try`. The folder is then not set, and why."""
    _failing_folder_audit(monkeypatch)
    text, conversation, _ = _start(conn, data_dir, folder.root, ["/workspace", "/status"])
    assert conversation._workspace is None
    assert f"workspace: - ({LAUNCH} could not be recorded in the audit; /workspace PATH " \
           "sets one)" in text
    assert f"workspace: - (none set; {LAUNCH} was refused: unrecorded;" in text
    assert "session:" in text and "Traceback" not in text


def test_an_audit_that_fails_on_a_refused_folder_never_stops_chat(conn, data_dir, monkeypatch):
    _failing_folder_audit(monkeypatch)
    text, conversation, _ = _start(conn, data_dir, HARNESS_REPO, ["/status"])
    assert conversation._workspace is None
    assert f"workspace: - ({LAUNCH} is refused: harness_repo:" in text
    assert "warning: the refusal of the folder chat started in could not be audited" in text
    assert "session:" in text and "Traceback" not in text


def test_a_current_directory_that_is_gone_is_said_with_its_reason(conn, data_dir):
    """Independent review, finding a: `launch_folder()` gives None when the current
    directory is gone or unreadable; that start said nothing. Now it says why."""
    terminal = ScriptedTerminal(["/workspace", "/new otra"])
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording({}),
                                           environ={}, mcp_config=lambda: NO_LIST,
                                           launch_unavailable=True)
    asyncio.run(conversation.run())
    text = terminal.text
    assert conversation._workspace is None
    line = (f"workspace: - ({LAUNCH} is refused: root_not_found: the current directory no "
            "longer exists or cannot be read; /workspace PATH sets one)")
    assert text.count(line) == 2  # at start and on /new
    assert f"workspace: - (none set; {LAUNCH} was refused: root_not_found;" in text
    assert [outcome for outcome, _ in _folder_audit(conn)] == ["root_not_found"] * 2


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
    assert "workspace: - (the work folder tools are gone from the agent and /plan; plain " \
           f"messages go without them; {LAUNCH} stays off for this run)" in text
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


@pytest.mark.parametrize("switch", ["/new otra", "/resume 2"])
def test_the_workspace_line_comes_after_the_session_line(conn, data_dir, folder, switch):
    """Independent review, finding b: on `/new` the `workspace:` line came before `new
    session …`; it belongs to the session just opened, so it comes after."""
    lines = ["/new primera", "/sessions", switch] if switch.startswith("/resume") else [switch]
    text, _, _ = _start(conn, data_dir, folder.root, lines)
    said = "new session" if switch.startswith("/new") else "resumed session"
    assert f"({LAUNCH})" in text[text.rindex(said):]


def test_a_refused_launch_folder_is_said_again_on_new(conn, data_dir):
    text, conversation, _ = _start(conn, data_dir, HARNESS_REPO, ["/new otra"])
    assert conversation._workspace is None
    assert text.count(f"workspace: - ({LAUNCH} is refused: harness_repo") == 2


# -- what leaves the machine (B2-12) ----------------------------------------------------------


def test_the_launch_folder_says_plainly_that_agent_sends_what_it_reads(conn, data_dir, folder):
    provider = Recording({turn(1): plan_reply(READ_APP), turn(2): FINAL}, synthetic=False)
    text, _, _ = _start(conn, data_dir, folder.root, [f"/agent {QUESTION}"],
                        provider=provider, environ=ON)
    assert f"workspace: {folder.root.resolve()} ({LAUNCH}); type what you want: the model may " \
           f"read files here and what it reads goes to mock without asking; {WRITES}; " \
           "/workspace send off stops sending; /workspace off removes it" in text
    assert "Send consent requested" not in text and "Send approval requested" not in text
    assert len(provider.prompts) == 2 and "def greet(name: str) -> str:" in provider.prompts[1]


def test_after_send_off_the_launch_line_of_a_new_session_says_it_is_off(conn, data_dir, folder):
    provider = Recording({}, synthetic=False)
    text, _, _ = _start(conn, data_dir, folder.root, ["/workspace send off", "/new otra"],
                        provider=provider, environ=ON)
    assert f"workspace: {folder.root.resolve()} ({LAUNCH}); type what you want: the model may " \
           "read files here, but nothing of it is sent to mock (send is off for this run; " \
           f"/workspace send on turns it back on); {WRITES}; /workspace off removes it" in text


def test_with_the_mock_the_launch_folder_is_read_and_nothing_else_is_sent(
        conn, data_dir, folder):
    provider = Recording({QUESTION: plan_reply(READ_APP)})
    text, _, _ = _start(conn, data_dir, folder.root, [f"/plan {QUESTION}"], provider=provider,
                        environ={**OFF, "HARNESS_OUTPUT": "normal"})  # results whole (D6)
    assert "def greet(name: str) -> str:" in text
    assert len(provider.prompts) == 1  # /plan with the agent off never sends results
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
    # setup-assistant: the opening has one more row (memory off), so two more rows of screen
    # keep the launch line out of the fold.
    async with tui.app.run_test(size=(100, 32)) as pilot:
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


def test_run_chat_says_why_when_the_current_directory_is_gone(tmp_path, monkeypatch):
    data = tmp_path / "datos"
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data))
    monkeypatch.setenv("HARNESS_PROVIDER", "mock")
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(app, "launch_folder", lambda: None)
    terminal = ScriptedTerminal(["/workspace"])
    args = argparse.Namespace(session=None, project=None, name=None, plain=True)
    assert app.run_chat(args, terminal) == 0
    assert f"workspace: - ({LAUNCH} is refused: root_not_found: the current directory no " \
           "longer exists or cannot be read" in terminal.text
