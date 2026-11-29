"""`/undo` of the last write `/plan` applied in this session (workspace-undo D1-D6).

The oracles: the bytes of the synthetic work folder (built in `tmp_path`), what the screen
showed (the box and its diff), and the rows of `workspace_writes` and `workspace_undos`. The
scripted Mock writes the plans; nothing real is read or written.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
from datetime import UTC, datetime, timedelta

import pytest

from harness.mcp.audit import args_key
from harness.mcp.config import LoadedConfig
from harness.workspace import undo
from harness.workspace.audit import path_hmac
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.paths import Root
from harness.workspace.write import change_hash
from tests.conftest import make_symlink
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, Action, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import Recording
from tests.unit.test_workspace_write_shell import (
    APP_BEFORE,
    ASK_EDIT,
    ASK_READ,
    ASK_WRITE,
    EDIT_APP,
    READ_APP,
    WRITE_TODO,
)
from tests.workspace_support import builder

NO_LIST = LoadedConfig(None)
APP_AFTER = APP_BEFORE.replace(b"hello", b"hola")
ASK_EDIT_AGAIN = "pon buenas en vez de hola"
EDIT_AGAIN = {"id": "f", "server": "workspace", "tool": "edit",
              "args": {"path": "src/app.py", "old_lines": ['    return f"hola, {name}"'],
                       "new_lines": ['    return f"buenas, {name}"']}}
RESPONSES = {ASK_READ: plan_reply(READ_APP), ASK_EDIT: plan_reply(EDIT_APP),
             ASK_WRITE: plan_reply(WRITE_TODO), ASK_EDIT_AGAIN: plan_reply(EDIT_AGAIN)}
READ_AND_EDIT = [f"/plan {ASK_READ}", f"/plan {ASK_EDIT}"]


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _converse(conn, data_dir, root, lines, approvals=(), *, session=None, clock=None,
              terminal_class=ScriptedTerminal, interactive=True):
    terminal = terminal_class([f"/workspace {root}", *lines], list(approvals),
                              interactive=interactive)
    conversation, _, _ = make_conversation(conn, data_dir, terminal, Recording(RESPONSES),
                                           environ={}, mcp_config=lambda: NO_LIST,
                                           clock=clock)
    asyncio.run(conversation.run(session_id=session))
    return terminal.text


def _session(conn) -> str:
    return rows(conn, "SELECT session_id FROM plan_runs ORDER BY created_at DESC, rowid DESC "
                      "LIMIT 1")[0][0]


def _edited(conn, data_dir, folder) -> str:
    """A session whose last applied write is the edit of src/app.py (hello -> hola)."""
    _converse(conn, data_dir, folder.root, READ_AND_EDIT, [CODE])
    assert _app(folder) == APP_AFTER
    return _session(conn)


def _app(folder) -> bytes:
    return (folder.root / "src" / "app.py").read_bytes()


def _undos(conn):
    return rows(conn, "SELECT code, approval, state FROM workspace_undos ORDER BY rowid")


def _last_write(conn) -> str:
    return rows(conn, "SELECT call_id FROM workspace_writes WHERE state = 'applied' "
                      "ORDER BY rowid DESC LIMIT 1")[0][0]


def _pre_image(data_dir, call_id):
    return undo.undo_dir(data_dir) / f"{call_id}.json"


# -- what is undone ---------------------------------------------------------------------------


def test_an_approved_edit_is_undone_with_its_own_box(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/undo"], [CODE, CODE])
    assert _app(folder) == APP_BEFORE
    assert "Undo approval requested" in text
    assert '-    return f"hola, {name}"' in text and '+    return f"hello, {name}"' in text
    assert "undo: the last write of this session: src/app.py" in text
    assert "undone: src/app.py, back to sha256 " + hashlib.sha256(APP_BEFORE).hexdigest()[:12] \
        in text
    assert _undos(conn) == [("ok", "granted", "applied")]
    assert rows(conn, "SELECT tool, operation, status FROM tool_calls WHERE tool = 'undo'") == \
        [("undo", "write", "completed")]


def test_only_the_last_file_written_is_undone(conn, data_dir, folder):
    _converse(conn, data_dir, folder.root, [f"/plan {ASK_WRITE}", *READ_AND_EDIT, "/undo"],
              [CODE, CODE, CODE])
    assert _app(folder) == APP_BEFORE
    assert (folder.root / "docs" / "todo.md").read_bytes() == b"# Pendiente\n\n- probar\n"


def test_nothing_to_undo_without_an_applied_write(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [f"/plan {ASK_WRITE}", "/undo"],
                     ["n", "reject"])
    assert "refused: undo: nothing_to_undo" in text and "Undo approval requested" not in text
    assert _undos(conn) == [("nothing_to_undo", "not_asked", "refused")]


def test_an_uncertain_last_write_is_not_undone(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    conn.execute("UPDATE workspace_writes SET state = 'uncertain', code = 'uncertain'")
    conn.commit()
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "last_write_uncertain" in text and _app(folder) == APP_AFTER
    assert _undos(conn) == [("last_write_uncertain", "not_asked", "refused")]


def test_the_last_write_is_remembered_when_the_session_is_resumed(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "Undo approval requested" in text and _app(folder) == APP_BEFORE


def test_another_session_has_nothing_to_undo(conn, data_dir, folder):
    _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE])  # a new session
    assert "nothing_to_undo" in text and _app(folder) == APP_AFTER


def test_crlf_and_the_bom_come_back_exactly(conn, data_dir, folder):
    target = folder.root / "src" / "app.py"
    original = b"\xef\xbb\xbf" + APP_BEFORE.replace(b"\n", b"\r\n")
    target.write_bytes(original)
    _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/undo"], [CODE, CODE])
    assert target.read_bytes() == original


# -- the box ----------------------------------------------------------------------------------


def test_a_rejected_box_undoes_nothing(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, folder.root, ["/undo"], ["n", "reject"], session=session)
    assert "Undo approval requested" in text and _app(folder) == APP_AFTER
    assert "not undone: src/app.py: rejected; nothing was written" in text
    assert _undos(conn) == [("ok", "rejected", "not_approved")]


def test_a_box_answered_after_it_expired_undoes_nothing(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    times = [datetime(2026, 11, 28, 12, 0, tzinfo=UTC)]

    class Late(ScriptedTerminal):
        def ask(self, question):
            times.append(times[-1] + timedelta(seconds=901))
            return super().ask(question)

    _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session,
              terminal_class=Late, clock=lambda: times[-1])
    assert _app(folder) == APP_AFTER
    assert _undos(conn) == [("ok", "expired", "not_approved")]


def test_ctrl_c_at_the_box_undoes_nothing(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)

    class Interrupted(ScriptedTerminal):
        def ask(self, question):
            asyncio.current_task().cancel()
            return super().ask(question)

    _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session,
              terminal_class=Interrupted)
    assert _app(folder) == APP_AFTER
    assert _undos(conn) == [("ok", "undecided", "not_approved")]


def test_without_an_interactive_terminal_nothing_is_undone(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session,
                     interactive=False)
    assert "Undo approval requested" in text and _app(folder) == APP_AFTER
    assert _undos(conn) == [("ok", "undecided", "not_approved")]


def test_the_undo_hash_is_not_a_write_hash(folder):
    info = os.lstat(folder.root.resolve())
    root = Root(folder.root.resolve(), info.st_dev, info.st_ino)
    (folder.root / "src" / "app.py").write_bytes(APP_AFTER)
    pre = undo.PreImage("c" * 32, "f" * 64, "src/app.py", "edit", APP_BEFORE,
                        hashlib.sha256(APP_BEFORE).hexdigest(),
                        hashlib.sha256(_app(folder)).hexdigest(), 0o644)
    change = undo.prepare_undo(root, pre)
    assert change.new_raw == APP_BEFORE and change.old_raw == _app(folder)
    as_undo = undo.undo_hash(change, session="s", target="c" * 32, folder="f" * 64)
    as_write = change_hash(change, session="s", source="c" * 32, folder="f" * 64)
    assert as_undo != as_write and len(as_undo) == 64
    other = undo.undo_hash(change, session="s", target="d" * 32, folder="f" * 64)
    assert other != as_undo  # bound to the write it undoes


# -- refusals that write nothing --------------------------------------------------------------


def test_a_file_changed_after_the_write_is_left_alone(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    target = folder.root / "src" / "app.py"
    target.write_bytes(APP_AFTER + b"# otro programa\n")
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "refused: undo: changed_since_apply" in text
    assert "Undo approval requested" not in text
    assert target.read_bytes() == APP_AFTER + b"# otro programa\n"
    assert _undos(conn) == [("changed_since_apply", "not_asked", "refused")]


def test_a_file_gone_after_the_write_is_not_recreated(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    (folder.root / "src" / "app.py").unlink()
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "changed_since_apply" in text and not (folder.root / "src" / "app.py").exists()


def test_a_file_changed_while_the_box_is_open_is_not_written(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    target = folder.root / "src" / "app.py"

    class Meddling(ScriptedTerminal):
        def ask(self, question):
            target.write_bytes(APP_AFTER + b"# mientras\n")
            return super().ask(question)

    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session,
                     terminal_class=Meddling)
    assert "changed_since_prepare" in text
    assert target.read_bytes() == APP_AFTER + b"# mientras\n"
    assert _undos(conn) == [("changed_since_prepare", "granted", "refused")]


def test_a_missing_pre_image_undoes_nothing(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    _pre_image(data_dir, _last_write(conn)).unlink()
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "pre_image_missing" in text and _app(folder) == APP_AFTER


@pytest.mark.parametrize("field,value", [
    ("path", "src/other.py"),  # not the path the write's row hashed
    ("before", base64.b64encode(b"otra cosa\n").decode("ascii")),  # not before_sha256
    ("format", "ai-harness/workspace-undo/0"),
    ("call_id", "0" * 32),
])
def test_a_pre_image_that_is_not_its_writes_is_refused(conn, data_dir, folder, field, value):
    session = _edited(conn, data_dir, folder)
    kept = _pre_image(data_dir, _last_write(conn))
    record = json.loads(kept.read_text(encoding="ascii"))
    record[field] = value
    kept.write_text(json.dumps(record), encoding="ascii")
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "pre_image_invalid" in text and _app(folder) == APP_AFTER


def test_a_pre_image_that_is_not_json_is_refused(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    _pre_image(data_dir, _last_write(conn)).write_bytes(b"\x00not json")
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "pre_image_invalid" in text and _app(folder) == APP_AFTER


def test_another_work_folder_is_not_undone(conn, data_dir, folder, tmp_path):
    other = builder.build(tmp_path / "other")
    session = _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, other.root, ["/undo"], [CODE], session=session)
    assert "refused: undo: other_folder" in text
    assert _app(folder) == APP_AFTER and _app(other) == APP_BEFORE


def test_without_a_work_folder_nothing_is_undone(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    text = _converse(conn, data_dir, folder.root, ["/workspace off", "/undo"], [CODE],
                     session=session)
    assert "refused: undo: no_workspace" in text and _app(folder) == APP_AFTER
    assert _undos(conn) == [("no_workspace", "not_asked", "refused")]


def test_a_replaced_work_folder_is_not_undone(conn, data_dir, folder):
    session = _edited(conn, data_dir, folder)
    moved = folder.root.with_name("demo-alpha-moved")

    def replace(_terminal):
        os.rename(folder.root, moved)
        shutil.copytree(moved, folder.root, symlinks=True)

    text = _converse(conn, data_dir, folder.root, [Action(replace), "/undo"], [CODE],
                     session=session)
    assert "workspace_changed" in text
    assert _app(folder) == APP_AFTER and (moved / "src" / "app.py").read_bytes() == APP_AFTER


def test_a_folder_that_check_root_now_refuses_is_not_undone(conn, data_dir, folder):
    from harness.workspace import undo_flow
    from harness.workspace.server import Folder
    from harness.workspace.write_flow import Asker

    session = _edited(conn, data_dir, folder)
    root = Root(folder.root.resolve(), *(lambda s: (s.st_dev, s.st_ino))(
        os.lstat(folder.root.resolve())))

    def refuse(_root):
        raise WorkspaceRefused("home", "the home folder is not a work folder")

    terminal = ScriptedTerminal([], [CODE])
    asker = Asker(terminal=terminal, show=lambda h, c, d: "\n".join(h + c + d), say=lambda _: None,
                  ttl_s=900)
    outcome = undo_flow.run_undo(conn, key=args_key(data_dir), data_dir=data_dir,
                                 session_id=session, folder=Folder(root), recheck=refuse,
                                 asker=asker)
    assert (outcome.status, outcome.code) == ("refused", "home")
    assert _app(folder) == APP_AFTER and terminal.questions == []


def test_a_read_only_file_is_not_undone(conn, data_dir, folder):
    if not hasattr(os, "getuid"):
        pytest.skip("no POSIX permission bits here")
    session = _edited(conn, data_dir, folder)
    target = folder.root / "src" / "app.py"
    target.chmod(0o444)
    try:
        text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    finally:
        target.chmod(0o644)
    assert "read_only" in text and _app(folder) == APP_AFTER


def test_a_folder_swapped_for_a_link_is_not_written_through(conn, data_dir, folder, tmp_path):
    session = _edited(conn, data_dir, folder)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "app.py").write_bytes(APP_AFTER)  # the very bytes the harness wrote
    os.rename(folder.root / "src", folder.root / "src-old")
    make_symlink(folder.root / "src", elsewhere)
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "refused: undo: link" in text and "Undo approval requested" not in text
    assert (elsewhere / "app.py").read_bytes() == APP_AFTER


def test_a_path_the_write_rules_refuse_is_not_undone(conn, data_dir, folder):
    """A pre-image and its row that both name a hidden path (as rules that changed, or a data
    directory written by hand, would): the write rules decide again, and say no."""
    session = _edited(conn, data_dir, folder)
    hidden = folder.root / ".hidden"
    hidden.mkdir()
    shutil.copy(folder.root / "src" / "app.py", hidden / "app.py")
    call_id = _last_write(conn)
    kept = _pre_image(data_dir, call_id)
    record = json.loads(kept.read_text(encoding="ascii"))
    record["path"] = ".hidden/app.py"
    kept.write_text(json.dumps(record), encoding="ascii")
    conn.execute("UPDATE workspace_writes SET path_hmac = ? WHERE call_id = ?",
                 (path_hmac(args_key(data_dir), ".hidden/app.py"), call_id))
    conn.commit()
    text = _converse(conn, data_dir, folder.root, ["/undo"], [CODE], session=session)
    assert "refused: undo: hidden_target" in text
    assert (hidden / "app.py").read_bytes() == APP_AFTER


# -- a created file, one level ----------------------------------------------------------------


def test_a_created_file_is_never_deleted(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [f"/plan {ASK_WRITE}", "/undo"], [CODE])
    todo = folder.root / "docs" / "todo.md"
    assert todo.read_bytes() == b"# Pendiente\n\n- probar\n"
    assert "refused: undo: created_file" in text and "never deletes files" in text
    assert "Undo approval requested" not in text
    assert _undos(conn) == [("created_file", "not_asked", "refused")]


def test_a_second_undo_has_nothing_to_undo(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/undo", "/undo"],
                     [CODE, CODE, CODE])
    assert _app(folder) == APP_BEFORE
    assert text.count("Undo approval requested") == 1
    assert "nothing_to_undo: the last write of this session was already undone" in text
    assert _undos(conn) == [("ok", "granted", "applied"),
                            ("nothing_to_undo", "not_asked", "refused")]


def test_after_a_new_write_the_new_one_is_undone(conn, data_dir, folder):
    text = _converse(conn, data_dir, folder.root,
                     [*READ_AND_EDIT, "/undo", f"/plan {ASK_EDIT}", f"/plan {ASK_EDIT_AGAIN}",
                      "/undo"], [CODE, CODE, CODE, CODE, CODE])
    assert text.count("undone: src/app.py") == 2
    assert _app(folder) == APP_AFTER  # the second undo took back only "buenas"
    assert [r[2] for r in _undos(conn)] == ["applied", "applied"]


def test_an_undone_file_can_be_edited_again_without_reading_it(conn, data_dir, folder):
    _converse(conn, data_dir, folder.root, [*READ_AND_EDIT, "/undo", f"/plan {ASK_EDIT}"],
              [CODE, CODE, CODE])
    assert _app(folder) == APP_AFTER
