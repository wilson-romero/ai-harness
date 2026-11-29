"""Demo of agent-by-default: a plain message is the agent; `/plan` is plan mode.

Usage: uv run python scripts/demo_agent_default.py

Same code on every platform. The synthetic work folder is built in a temporary directory from
`tests/fixtures/workspace/` (no real project content), with its own data directory; nothing
outside them is read or written, and no variable is set: with `HARNESS_LOOP_PROVIDERS` unset
the agent runs for every provider. It drives the plain conversation in this process with the
scripted Mock and the scripted terminal the tests use, which types the code the box shows, as
a person would. The Mock answers each turn by the turn number the harness writes.

(1) A plain message, no command: the model reads `src/app.py`, then proposes an edit; its box
shows the exact diff; approved, the file changes and the model is told, then it answers.
(2-NO) The same with the box rejected: nothing is written, the model is told and answers; the
same change proposed again opens no box and stops the loop.
(3-NO) `/plan` is plan mode: the model reads and replies with what it would do; an edit it
asks for is refused (`tool_not_allowed`), no box opens, nothing is written.
(4) The audit: the loops, their turns and the writes, with no path and no file text.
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
ASK = "cambia el saludo del modulo de demo y dime que hiciste"
OLD = '    return f"hello, {name}"'
NEW = '    return f"hola, {name}"'
FINAL = "Respuesta final sintetica: cambie el saludo de greet."
PLAN_ANSWER = "Respuesta final sintetica: cambiaria el saludo de greet en src/app.py."


def _builder():
    spec = importlib.util.spec_from_file_location("workspace_fixture_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


def _turn(k: int) -> str:
    return f"vuelta {k} de"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import CODE, ScriptedTerminal, make_conversation

    class Recording(MockProvider):
        """The Mock, keeping every prompt (the oracle of what was sent). Its `ask` takes no
        `events`, as the Mock's own: a provider that keeps its conversation, so the later
        turns of a loop send only what is new (loop-prompt-economy D1)."""

        def __init__(self, responses: dict) -> None:
            super().__init__(responses=responses)
            self.prompts: list[str] = []

        async def ask(self, request, on_sent, *, on_mode=None) -> str:
            self.prompts.append(request.prompt)
            return await super().ask(request, on_sent, on_mode=on_mode)

    read = _step("a", "read", path="src/app.py")
    edit = _step("e", "edit", path="src/app.py", old_lines=[OLD], new_lines=[NEW])

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        base = Path(work)
        built = _builder().build(base / "base")
        data = base / "data"
        app = built.root / "src" / "app.py"
        original = app.read_bytes()

        def converse(lines, responses, approvals=()):
            conn = open_database(data)
            try:
                provider = Recording(responses)
                terminal = ScriptedTerminal([f"/workspace {built.root}", *lines],
                                            list(approvals))
                conversation, _, _ = make_conversation(
                    conn, data, terminal, provider, columns=10_000, environ={},
                    mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
            finally:
                conn.close()
            print(terminal.text)
            return terminal.text, provider

        def query(sql: str) -> list[tuple]:
            conn = sqlite3.connect(data / "harness.sqlite3")
            try:
                return conn.execute(sql).fetchall()
            finally:
                conn.close()

        step("(1) a plain message: read, a proposed edit, its box, approved, the answer")
        text, provider = converse([ASK], {_turn(1): plan_reply(read), _turn(2): plan_reply(edit),
                                          _turn(3): FINAL}, [CODE])
        check("Type what you want and press Enter; every file change asks you first. /plan "
              "only plans: what it reads goes to the provider as for a message (/workspace send "
              "off stops it), and it writes nothing." in text,
              "the start line does not say a message is the agent and what /plan sends")
        check(len(provider.prompts) == 3 and "workspace.edit(" in provider.prompts[0],
              "the message did not go as the agent with the writes offered")
        check("def greet" in provider.prompts[1], "the read did not go back to the model")
        check(text.count("Edit approval requested") == 1 and f"-{OLD}" in text
              and f"+{NEW}" in text, "the box did not show the exact diff once")
        check(app.read_bytes() == original.replace(b"hello", b"hola"), "the edit was not written")
        check("la persona aprobó su diff" in provider.prompts[2],
              "the model was not told the change was written")
        check(FINAL in text, "the answer was not shown")

        app.write_bytes(original)
        step("(2-NO) the box rejected: nothing written, the model is told and answers")
        text, provider = converse([ASK], {_turn(1): plan_reply(read), _turn(2): plan_reply(edit),
                                          _turn(3): FINAL}, ["n", "reject"])
        check(app.read_bytes() == original, "a rejected change was written")
        check("no escrito: la persona lo rechazó en su caja" in provider.prompts[2],
              "the model was not told the change was rejected")

        step("(2-NO) the same rejected change proposed again: no box, the loop stops")
        text, provider = converse([ASK], {_turn(1): plan_reply(read), _turn(2): plan_reply(edit),
                                          _turn(3): plan_reply(edit), _turn(4): FINAL},
                                  ["n", "reject", CODE])
        check(text.count("Edit approval requested") == 1 and app.read_bytes() == original,
              "a rejected change was asked again or written")
        check("the model proposed again a change you rejected in this loop" in text
              and len(provider.prompts) == 3, "the loop did not stop at the repeat")

        step("(3-NO) /plan is plan mode: it reads, says what it would do, and writes nothing")
        text, provider = converse([f"/plan {ASK}"], {
            _turn(1): plan_reply(read), _turn(2): plan_reply(edit), _turn(3): PLAN_ANSWER},
            [CODE, CODE])
        check("modo plan" in provider.prompts[0] and "workspace.edit(" not in provider.prompts[0],
              "plan mode offered the writes")
        check("def greet" in provider.prompts[1], "plan mode did not read")
        check("tool_not_allowed" in text and "Edit approval requested" not in text
              and app.read_bytes() == original, "plan mode could write")
        check(PLAN_ANSWER in text, "plan mode did not answer with what it would do")

        step("(4) the audit: loops, turns and writes, with no path and no file text")
        loops = query("SELECT status, stop_reason, turns FROM loop_runs ORDER BY rowid")
        writes = query("SELECT kind, approval, state FROM workspace_writes ORDER BY rowid")
        print(f"loop_runs: {loops}")
        print(f"workspace_writes: {writes}")
        check(loops == [("completed", "answer", 3), ("completed", "answer", 3),
                        ("stopped", "not_approved", 3), ("completed", "answer", 3)],
              "the loops do not say what happened")
        check(writes == [("edit", "granted", "applied"), ("edit", "rejected", "not_approved"),
                         ("edit", "rejected", "not_approved")],
              "the writes do not say what happened")
        values = [str(v) for table in ("tool_calls", "workspace_writes", "loop_turns",
                                       "plan_runs")
                  for row in query(f"SELECT * FROM {table}")  # noqa: S608
                  for v in row]
        check(not any("app.py" in v or "hola" in v or "hello" in v or "greet" in v
                      for v in values), "a row holds a path or file text")
        check(_sha(app.read_bytes()) == _sha(original), "the folder was left changed")
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
