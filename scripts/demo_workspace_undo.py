"""Demo of workspace-undo (slice B4): `/undo` puts back the last file `/plan` wrote in this
session, after its own box with the exact diff; one level, no redo, no delete.

Usage: uv run python scripts/demo_workspace_undo.py

Same code on every platform. The synthetic work folder is built in a temporary directory from
`tests/fixtures/workspace/` (no real project content), with its own data directory; nothing
outside them is read or written. It drives the plain conversation in this process with the
scripted Mock and the scripted terminal the tests use: `/plan` reads and edits a file after its
box, `/undo` shows the diff back and, once approved, the file has its first SHA-256 again.
Every refusal case must say NO: nothing to undo, a short form, the model asking to undo, a
rejected box, a second `/undo`, a file changed after the write, and a created file.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import sqlite3
import sys
import tempfile
from pathlib import Path

from demo_common import ROOT, check, header, run, step

sys.path.insert(0, str(ROOT))

BUILD = ROOT / "tests" / "fixtures" / "workspace" / "build.py"
ASK_READ = "lee el modulo de demo"
ASK_EDIT = "cambia el saludo"
ASK_WRITE = "crea una nota"
ASK_UNDO = "deshaz tu el cambio"
OLD = '    return f"hello, {name}"'
NEW = '    return f"hola, {name}"'


def _builder():
    spec = importlib.util.spec_from_file_location("workspace_fixture_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import CODE, Action, ScriptedTerminal, make_conversation

    read = _step("a", "read", path="src/app.py")
    edit = _step("e", "edit", path="src/app.py", old_lines=[OLD], new_lines=[NEW])
    note = _step("w", "write", path="docs/nota.md", lines=["# Nota", "- sintetica"])
    responses = {ASK_READ: plan_reply(read), ASK_EDIT: plan_reply(edit),
                 ASK_WRITE: plan_reply(note), ASK_UNDO: plan_reply(_step("u", "undo"))}

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        base = Path(work)
        built = _builder().build(base / "base")
        data = base / "data"
        app = built.root / "src" / "app.py"
        original = app.read_bytes()

        def converse(lines, approvals=()):
            conn = open_database(data)
            try:
                terminal = ScriptedTerminal([f"/workspace {built.root}", *lines],
                                            list(approvals))
                conversation, _, _ = make_conversation(
                    conn, data, terminal, MockProvider(responses=responses), columns=10_000,
                    environ={}, mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
            finally:
                conn.close()
            print(terminal.text)
            return terminal.text

        def query(sql: str) -> list[tuple]:
            conn = sqlite3.connect(data / "harness.sqlite3")
            try:
                return conn.execute(sql).fetchall()
            finally:
                conn.close()

        step("(1) one session: nothing to undo, an edit, refusals, the undo and a second one")
        text = converse([
            "/undo",  # NO: nothing written yet in this session
            f"/plan {ASK_READ}", f"/plan {ASK_EDIT}",  # the edit, after its box
            "/u",  # NO: /undo is typed in full only
            f"/plan {ASK_UNDO}",  # NO: the model cannot ask for an undo
            "/undo",  # NO: its box is rejected
            "/undo",  # YES: approved, the file is back
            "/undo",  # NO: one level
        ], [CODE, "n", "reject", CODE])
        check("refused: undo: nothing_to_undo: no write of /plan" in text,
              "an empty session had something to undo")
        check("tool_not_allowed" in text, "the model could name workspace.undo")
        check(text.count("Undo approval requested") == 2, "/u or the model opened an undo box")
        check("not undone: src/app.py: rejected" in text, "a rejected box was not said")
        check(f"-{NEW}" in text and f"+{OLD}" in text, "the undo box did not show the exact diff")
        check(f"undone: src/app.py, back to sha256 {_sha(original)[:12]}" in text
              and app.read_bytes() == original, "the edit was not undone")
        check("nothing_to_undo: the last write of this session was already undone" in text,
              "a second /undo did something")

        step("(2-NO) a file changed after the harness wrote it is left alone")
        changed = original.replace(b"hello", b"hola") + b"# otro programa\n"
        text = converse([f"/plan {ASK_READ}", f"/plan {ASK_EDIT}",
                         Action(lambda _t: app.write_bytes(changed)), "/undo"], [CODE])
        check("refused: undo: changed_since_apply" in text and app.read_bytes() == changed,
              "a file changed after the write was undone")
        app.write_bytes(original)

        step("(2-NO) a created file is never deleted")
        text = converse([f"/plan {ASK_WRITE}", "/undo"], [CODE])
        nota = built.root / "docs" / "nota.md"
        check("refused: undo: created_file" in text and nota.read_bytes() ==
              b"# Nota\n- sintetica\n", "a created file was deleted or emptied")

        step("(3) the audit: hashes and sizes only")
        undos = query("SELECT code, approval, state FROM workspace_undos ORDER BY rowid")
        print(f"workspace_undos: {undos}")
        check(undos == [("nothing_to_undo", "not_asked", "refused"),
                        ("ok", "rejected", "not_approved"), ("ok", "granted", "applied"),
                        ("nothing_to_undo", "not_asked", "refused"),
                        ("changed_since_apply", "not_asked", "refused"),
                        ("created_file", "not_asked", "refused")],
              "the rows do not say what happened")
        values = [str(v) for table in ("tool_calls", "workspace_undos")
                  for row in query(f"SELECT * FROM {table}")  # noqa: S608
                  for v in row]
        check(not any("app.py" in v or "hola" in v or "hello" in v for v in values),
              "a row holds a path or file text")
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
