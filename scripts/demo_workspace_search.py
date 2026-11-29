"""Demo of workspace-search (slice B5): `workspace.glob` and `workspace.grep` in `/plan` and
`/agent`, confined like `read`, bounded, and a slow pattern cut by killing its matcher.

Usage: uv run python scripts/demo_workspace_search.py

Same code on every platform. The synthetic work folder is built in a temporary directory from
`tests/fixtures/workspace/` (no real project content), with its own data directory; nothing
outside them is read or written. The conversation runs in this process with the scripted Mock
and the scripted terminal the tests use (a Mock marked not synthetic stands for a provider
outside the machine: no real provider is contacted). Every refusal case must say NO.
"""

from __future__ import annotations

import asyncio
import importlib.util
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from demo_common import ROOT, check, header, run, step

sys.path.insert(0, str(ROOT))

BUILD = ROOT / "tests" / "fixtures" / "workspace" / "build.py"
QUESTION = "¿dónde se saluda?"
FINAL = "Respuesta final sintetica: en src/app.py."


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


def demo() -> list[str]:
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import ScriptedTerminal, make_conversation

    class Recording(MockProvider):
        """The Mock, keeping every prompt (the oracle of what was sent)."""

        def __init__(self, responses: dict, synthetic: bool = True) -> None:
            super().__init__(responses=responses)
            self.synthetic_content = synthetic
            self.prompts: list[str] = []

        async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
            self.prompts.append(request.prompt)
            return await super().ask(request, on_sent, on_mode=on_mode)

    header()
    builder = _builder()
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        base = Path(work)
        built = builder.build(base / "base")
        (built.root / "evil.txt").write_text("a" * 40 + "!\n", encoding="utf-8")
        data = base / "data"
        folder = str(built.root)

        def converse(lines, responses, *, synthetic=True):
            conn = open_database(data)
            try:
                provider = Recording(responses, synthetic)
                terminal = ScriptedTerminal([f"/workspace {folder}", *lines], [])
                conversation, _, _ = make_conversation(
                    conn, data, terminal, provider, columns=10_000,
                    # `normal` (loop-prompt-economy D6): results whole, as checked here.
                    environ={"HARNESS_LOOP_PROVIDERS": "mock", "HARNESS_OUTPUT": "normal"},
                    mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
            finally:
                conn.close()
            print(terminal.text)
            return terminal, provider

        def query(sql: str) -> list[tuple]:
            conn = sqlite3.connect(data / "harness.sqlite3")
            try:
                return conn.execute(sql).fetchall()
            finally:
                conn.close()

        grep = _step("g", "grep", pattern="def greet")
        glob = _step("f", "glob", pattern="*.py")

        step("(a) /plan greps by rule: the line, its path and its number, after '| '")
        terminal, provider = converse([f"/plan {QUESTION}"], {QUESTION: plan_reply(grep)})
        check("running plan:" in terminal.text and terminal.questions == []
              and "| src/app.py:4: def greet(name: str) -> str:" in terminal.text,
              "grep did not run by rule or did not quote the line")
        check("workspace.glob(" in provider.prompts[0] and "workspace.grep(" in provider.prompts[0]
              and folder not in provider.prompts[0], "the catalogue named the path or no search")

        step("(b) /agent: glob and grep in turn 1, their results sent in turn 2, no box")
        terminal, provider = converse([f"/agent {QUESTION}"], {
            _turn(1): plan_reply(glob, grep), _turn(2): FINAL}, synthetic=False)
        check(terminal.questions == [] and len(provider.prompts) == 2
              and "| src/util.py" in provider.prompts[1]
              and "| src/app.py:4: def greet" in provider.prompts[1],
              "the results did not go back, or a box was asked")

        step("(NO) glob never lists .env, deploy.pem or anything under .git")
        terminal, _ = converse([f"/plan {QUESTION}"],
                               {QUESTION: plan_reply(_step("a", "glob", pattern="*"))})
        rows = [line for line in terminal.text.splitlines() if line.startswith("| ")]
        check(rows and not any(row in ("| .env", "| deploy.pem") or row.startswith("| .git/")
                               for row in rows), "a denied name was listed")

        step("(NO) grep never opens .env: its value is not found")
        terminal, _ = converse([f"/plan {QUESTION}"],
                               {QUESTION: plan_reply(_step("e", "grep", pattern="PLACEHOLDER=1"))})
        check("grep: 0 matches" in terminal.text and "PLACEHOLDER=1" not in
              terminal.text.replace('"PLACEHOLDER=1"', ""), "the text of .env was found")

        step("(NO) a file with a credential is skipped and counted, never quoted")
        terminal, _ = converse([f"/plan {QUESTION}"],
                               {QUESTION: plan_reply(_step("k", "grep", pattern="AWS_KEY"))})
        check("grep: 0 matches" in terminal.text and "1 credential_in_file" in terminal.text,
              "the credential file was not skipped")

        if built.links:
            step("(NO) a link to outside the folder is not followed")
            terminal, _ = converse([f"/plan {QUESTION}"], {
                QUESTION: plan_reply(_step("o", "grep", pattern="outside the work folder"))})
            check("grep: 0 matches" in terminal.text and "2 link" in terminal.text,
                  "a link was followed")
        else:
            skipped.append("link: this account cannot create symbolic links")

        step("(NO) a catastrophic pattern is cut: the matcher is killed, the session goes on")
        began = time.monotonic()
        terminal, _ = converse([f"/plan {QUESTION}", "/workspace"], {
            QUESTION: plan_reply(_step("x", "grep", pattern="(a+)+$", path="evil.txt"))})
        took = time.monotonic() - began
        print(f"took {took:.2f} s")
        check("refused: pattern_too_slow" in terminal.text and took < 10
              and terminal.text.count(f"workspace: {Path(folder).resolve()}") >= 1,
              "the slow pattern was not cut")

        step("(NO) a pattern that does not compile is refused before any file is opened")
        terminal, _ = converse([f"/plan {QUESTION}"],
                               {QUESTION: plan_reply(_step("p", "grep", pattern="def ("))})
        check("refused: pattern_invalid" in terminal.text, "the bad pattern was not refused")

        step("(NO) /workspace send off: nothing of a search leaves, not even a refusal")
        terminal, provider = converse(["/workspace send off", f"/agent {QUESTION}"], {
            _turn(1): plan_reply(grep), _turn(2): FINAL}, synthetic=False)
        check("not sent: sending is off for this folder" in terminal.text
              and len(provider.prompts) == 1, "a search result went with sending off")

        step("(c) the audit: one row per search, no path, no pattern and no file text")
        calls = query("SELECT c.tool, e.code FROM tool_calls c JOIN workspace_events e "
                      "USING (call_id) WHERE c.server = 'workspace' ORDER BY c.rowid")
        print(f"workspace calls: {calls}")
        check(("grep", "pattern_too_slow") in calls and ("grep", "pattern_invalid") in calls
              and ("glob", "ok") in calls, "a search was not audited with its code")
        values = [str(v) for table in ("tool_calls", "workspace_events")
                  for row in query(f"SELECT * FROM {table}") for v in row]  # noqa: S608
        check(not any(text in v for v in values
                      for text in ("def greet", "AWS_KEY", "evil", "demo-alpha", folder)),
              "the audit holds a pattern, a path or file text")
        stored = b"".join(p.read_bytes() for p in data.rglob("*") if p.is_file())
        check(builder.SENTINEL.encode() not in stored, "file text was saved in the data dir")
    return skipped


if __name__ == "__main__":
    sys.exit(run(demo))
