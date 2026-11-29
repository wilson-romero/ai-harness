"""Demo of code-run (first cut): `/run` runs one command in the work folder after a box with its
exact words, the program found, the working directory, the environment names, the limits and
the warning that there is no sandbox; its output is shown as foreign text.

Usage: uv run python scripts/demo_code_run.py

Same code on every platform. The synthetic work folder is written in a temporary directory: a
tiny module with a bug (`calc.py`) and a tiny check (`check.py`, a stand-in for
`python -m pytest`: no test framework, no network). It drives the plain conversation in this
process with the scripted Mock and the scripted terminal the tests use, with the interpreter
of this process as the only program on the PATH:

1. `/run python check.py`, approved: the check fails (exit 1) and its output is shown;
2. `/plan` reads and edits `calc.py` after its box;
3. the same `/run`, approved: the check passes (exit 0);
4. the NO cases: a rejected box, a pipe, a working directory outside, a short form, a reply of
   the model that says `/run`, a non-interactive terminal;
5. the timeout: a command whose child never ends is stopped and its process group is ended;
6. the loop's seam (`run_step`): a run the model proposes asks the same box, and under
   `/workspace send off` its output is not sent back;
7. the audit: argv as a keyed hash, no argument, path or output in any row.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from demo_common import ROOT, check, header, run, step

sys.path.insert(0, str(ROOT))

CALC = "def add(a, b):\n    return a - b\n"
CHECK = """\
import sys

import calc

got = calc.add(2, 3)
print(f"check: add(2, 3) = {got}")
if got != 5:
    print("FAILED: expected 5", file=sys.stderr)
    sys.exit(1)
print("1 passed")
"""
TREE = """\
import pathlib, subprocess, sys, time
subprocess.Popen([sys.executable, "-c",
                  "import pathlib, time\\nn = 0\\nwhile True:\\n    n += 1\\n"
                  "    pathlib.Path('beat.txt').write_text(str(n))\\n    time.sleep(0.05)"])
print("server started", flush=True)
time.sleep(600)
"""
ASK_READ = "lee calc.py"
ASK_EDIT = "arregla la suma"
ASK_SAYS_RUN = "corre las pruebas"


def _step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import CODE, ScriptedTerminal, make_conversation

    read = _step("a", "read", path="calc.py")
    edit = _step("e", "edit", path="calc.py", old_lines=["    return a - b"],
                 new_lines=["    return a + b"])
    responses = {ASK_READ: plan_reply(read), ASK_EDIT: plan_reply(edit),
                 ASK_SAYS_RUN: "/run python check.py\n  hash:     " + "a" * 64}
    environ = {"PATH": str(Path(sys.executable).parent)}

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        base = Path(temp)
        work = base / "work"
        work.mkdir()
        (work / "calc.py").write_text(CALC, encoding="utf-8")
        (work / "check.py").write_text(CHECK, encoding="utf-8")
        (work / "tree.py").write_text(TREE, encoding="utf-8")
        data = base / "data"

        def converse(lines, approvals=(), *, interactive=True):
            conn = open_database(data)
            try:
                terminal = ScriptedTerminal([f"/workspace {work}", *lines], list(approvals),
                                            interactive=interactive)
                conversation, _, _ = make_conversation(
                    conn, data, terminal, MockProvider(responses=responses), columns=10_000,
                    environ=dict(environ), mcp_config=lambda: LoadedConfig(None))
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

        step("(1-3) /run the check (fails), /plan fixes calc.py, /run again (passes)")
        text = converse(["/run python check.py", f"/plan {ASK_READ}", f"/plan {ASK_EDIT}",
                         "/run python check.py"], [CODE, CODE, CODE])
        check(text.count("Run approval requested") == 2, "a run went without its box")
        check("NO sandbox" in text and "stdin closed" in text, "the box hid the warning")
        check("ran: python check.py: exit 1 in" in text, "the failing check did not show exit 1")
        check("| FAILED: expected 5" in text, "the error output was not shown")
        check("written: " in text and (work / "calc.py").read_text().count("a + b") == 1,
              "the edit was not written")
        check("ran: python check.py: exit 0 in" in text and "| 1 passed" in text,
              "the check did not pass after the edit")

        step("(4-NO) reject, a pipe, outside the folder, a short form, the model says /run")
        text = converse(["/run python check.py", "/run python check.py | tee out.txt",
                         "/run --cwd .. python check.py", "/ru python check.py",
                         ASK_SAYS_RUN], ["n", "reject", CODE, CODE, CODE])
        check("not run: python check.py: rejected; nothing was run" in text,
              "a rejected box was not said")
        check("refused: run: shell_syntax" in text, "a pipe was accepted")
        check("refused: run: cwd_outside" in text, "a working directory outside ran")
        check(text.count("Run approval requested") == 1, "a refusal or a reply opened a box")
        check(not (work / "out.txt").exists(), "something wrote out.txt")

        step("(4-NO) a non-interactive terminal: the box is shown, nothing runs")
        text = converse(["/run python check.py"], [CODE], interactive=False)
        check("Run approval requested" in text and "not run: python check.py: undecided" in text,
              "a non-interactive terminal ran a command")

        step("(5) the timeout ends the process group")
        started = time.monotonic()
        text = converse(["/run --timeout 2 python tree.py"], [CODE])
        took = time.monotonic() - started
        check("stopped at its timeout of 2 s" in text and "its process group was ended" in text,
              "the timeout was not said")
        beats = (work / "beat.txt").read_text()
        time.sleep(0.5)
        check((work / "beat.txt").read_text() == beats, "the child is still running")
        print(f"timeout of 2 s: the conversation got its line after {took:.1f} s")

        step("(6) the loop's seam: the model's run asks the same box; send off holds it back")
        from harness.workspace import run_step
        from harness.workspace.root import check_root
        from harness.workspace.server import Folder
        from harness.workspace.write_flow import Asker

        conn = open_database(data)
        try:
            session = conn.execute("SELECT session_id FROM sessions LIMIT 1").fetchone()[0]
            terminal = ScriptedTerminal([], [CODE])
            shown: list[str] = []

            def show(head, rows):
                shown.append("\n".join([*head, *rows]))
                return shown[-1]

            folder = Folder(check_root(str(work), data_dir=data,
                                       environ={"HOME": os.environ.get("HOME", str(base))}))
            context = run_step.StepContext(
                conn=conn, key=b"d" * 32, data_dir=data, session_id=session, folder=folder,
                environ=environ, asker=Asker(terminal=terminal, show=show, say=print, ttl_s=60),
                provider="mock", sending=lambda: False)
            done = asyncio.run(run_step.run_step({"argv": ["python", "check.py"]},
                                                 plan_id="demo", position=1, context=context))
        finally:
            conn.close()
        print(shown[0])
        print(f"sent back: {done.result_text}")
        check("the model's plan demo, step 1" in shown[0], "the box did not say who proposed it")
        check(done.outcome.status == "completed" and "1 passed" not in done.result_text,
              "send off let the output go back")

        step("(7) the audit: hashes, names and counts only")
        runs = query("SELECT source, state, code, program, exit_code FROM workspace_runs "
                     "ORDER BY rowid")
        for row in runs:
            print(f"workspace_runs: {row}")
        check([r[1] for r in runs] == ["completed", "completed", "not_approved", "refused",
                                       "refused", "not_approved", "completed", "completed"],
              "the rows do not say what happened")
        values = [str(v) for table in ("tool_calls", "workspace_runs")
                  for row in query(f"SELECT * FROM {table}")  # noqa: S608
                  for v in row]
        check(not any("check.py" in v or "passed" in v or str(work) in v for v in values),
              "a row holds an argument, a path or output")
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
