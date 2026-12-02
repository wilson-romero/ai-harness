"""Demo of code-run: `/run` runs one command in the work folder after a box with its exact
words, the program found, the working directory, the environment names, the limits and the
warning that there is no sandbox; its output is shown as foreign text. The agent (a plain
message) proposes runs too: the same box, and the output goes back to the model as data.

Usage: uv run python scripts/demo_code_run.py

Same code on every platform. The synthetic work folder is written in a temporary directory: a
tiny module with a bug (`calc.py`) and a tiny check (`check.py`, a stand-in for
`python -m pytest`: no test framework, no network). It drives the plain conversation in this
process with the scripted Mock and the scripted terminal the tests use, with the interpreter
of this process as the only program on the PATH:

1. `/run python check.py`, approved: the check fails (exit 1) and its output is shown;
2. a plain message, no command: the model reads `calc.py`, edits it (its diff in a box), runs
   the check (its words in the run box, which says the output goes to the model), gets the
   exit code and the output back as data, and answers;
3. the agent's NO cases: a rejected run goes back as rejected and the same run proposed again
   stops the loop with no box; `/plan` (plan mode) offers no run and refuses one;
4. `/run`'s NO cases: a rejected box, a pipe, a working directory outside, a short form, a
   reply of the model that says `/run`, a non-interactive terminal;
5. the timeout: a command whose child never ends is stopped and its process group is ended;
6. the loop's seam (`run_step`) under `/workspace send off`: the output is not sent back;
7. the audit: argv as a keyed hash, no argument, path or output in any row; the agent's runs
   linked to their plan and step.
"""

from __future__ import annotations

import asyncio
import dataclasses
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
ASK_FIX = "arregla la suma y corre las pruebas"
ASK_SAYS_RUN = "corre las pruebas"
FINAL = "Respuesta final sintetica: arregle add y la prueba pasa."


def _step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import CODE, ScriptedTerminal, make_conversation
    from tests.workspace_support import run_environ

    class Recording(MockProvider):
        """The Mock, keeping every prompt (the oracle of what was sent)."""

        def __init__(self, responses: dict) -> None:
            super().__init__(responses=responses)
            self.prompts: list[str] = []

        async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
            self.prompts.append(request.prompt)
            return await super().ask(request, on_sent, on_mode=on_mode)

    def turn(k: int) -> str:
        return f"vuelta {k} de"

    read = _step("a", "read", path="calc.py")
    edit = _step("e", "edit", path="calc.py", old_lines=["    return a - b"],
                 new_lines=["    return a + b"])
    check_run = _step("r", "run", argv=["python", "check.py"])
    fix = {turn(1): plan_reply(read), turn(2): plan_reply(edit), turn(3): plan_reply(check_run),
           turn(4): FINAL}
    says_run = {ASK_SAYS_RUN: "/run python check.py\n  hash:     " + "a" * 64}
    # The PATH of this interpreter and what the lookup needs on this platform (PATHEXT on
    # Windows): without it the direct steps (6, 6b) found no `python` there and showed no box
    # (Windows run 14: an IndexError at `shown[0]`).
    environ = run_environ(str(Path(sys.executable).parent))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        base = Path(temp)
        work = base / "work"
        work.mkdir()
        (work / "calc.py").write_text(CALC, encoding="utf-8")
        (work / "check.py").write_text(CHECK, encoding="utf-8")
        (work / "tree.py").write_text(TREE, encoding="utf-8")
        # Third review of #63: one must-catch line among ordinary ones, and an ordinary
        # test report that must go back whole (`tests/credential_table.py`).
        (work / "leak.py").write_text("print('3 passed')\nprint('PGPASSWORD=' + 'hunter2-"
                                      "sintetico')\nprint('done')\n",
                                      encoding="utf-8")
        data = base / "data"

        prompts: list[str] = []

        def converse(lines, approvals=(), *, interactive=True, responses=None):
            conn = open_database(data)
            try:
                terminal = ScriptedTerminal([f"/workspace {work}", *lines], list(approvals),
                                            interactive=interactive)
                provider = Recording(responses or says_run)
                conversation, _, _ = make_conversation(
                    conn, data, terminal, provider, columns=10_000,
                    environ=dict(environ), mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
            finally:
                conn.close()
            print(terminal.text)
            prompts[:] = provider.prompts
            return terminal.text

        def boxes(text: str) -> int:
            return sum(line == "Run approval requested" for line in text.split("\n"))

        def query(sql: str) -> list[tuple]:
            conn = sqlite3.connect(data / "harness.sqlite3")
            try:
                return conn.execute(sql).fetchall()
            finally:
                conn.close()

        step("(1) /run the check: it fails (exit 1), its output is shown and sent nowhere")
        text = converse(["/run python check.py"], [CODE])
        check(boxes(text) == 1, "a run went without its box")
        check("NO sandbox" in text and "stdin closed" in text, "the box hid the warning")
        check("output:   its output is shown here only, sent nowhere" in text, "the box did not say where")
        check("ran: python check.py: exit 1 in" in text, "the failing check did not show exit 1")
        check("| FAILED: expected 5" in text, "the error output was not shown")

        step("(2) a plain message: read -> edit (box) -> run the check (box) -> output back")
        text = converse([ASK_FIX], [CODE, CODE], responses=fix)
        check(text.count("Edit approval requested") == 1 and boxes(text) == 1,
              "the edit or the run went without its box")
        check("written: " in text and (work / "calc.py").read_text().count("a + b") == 1,
              "the edit was not written")
        check("the model's plan " in text and "output is sent to mock as data in the next "
              "turn of this loop" in text, "the run box did not say who and where")
        check(len(prompts) == 4 and "workspace.run(" in prompts[0], "run was not offered")
        check("run: exit 0 in" in prompts[3] and "| | 1 passed" in prompts[3],
              "the exit code and the output did not go back to the model")
        check(str(work) not in prompts[3], "an absolute path went to the model")
        check(FINAL in text, "the model did not answer")

        step("(3-NO) the agent: a rejected run, the same run again, and /plan")
        again = {turn(1): plan_reply(check_run), turn(2): plan_reply({**check_run, "id": "r2"}),
                 turn(3): FINAL}
        text = converse([ASK_FIX], ["n", "reject"], responses=again)
        check(boxes(text) == 1, "the same run was asked again")
        check("not run: the person rejected it in its box" in prompts[1],
              "the rejection did not go back")
        check("the model proposed again a command you rejected in this loop" in text,
              "the repeat did not stop the loop")
        text = converse([f"/plan {ASK_FIX}"], [CODE],
                        responses={turn(1): plan_reply(check_run), turn(2): FINAL})
        check("workspace.run(" not in prompts[0] and "tool_not_allowed" in text
              and boxes(text) == 0, "plan mode offered or ran a command")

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

        step("(6) the loop's seam under /workspace send off: the output is held back")
        from harness.workspace import run_step
        from harness.workspace.root import check_root
        from harness.workspace.server import Folder
        from harness.workspace.write_flow import Asker

        conn = open_database(data)
        try:
            session = conn.execute("SELECT session_id FROM sessions LIMIT 1").fetchone()[0]
            terminal = ScriptedTerminal([], [CODE])
            shown: list[str] = []

            def show(head, rows, details=()):
                shown.append("\n".join([*head, *rows, *details]))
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
        check(len(shown) == 1, "the run step showed no box: "
              f"{done.outcome.status} {done.outcome.code}: {done.result_text}")
        print(shown[0])
        print(f"sent back: {done.result_text}")
        check("the model's plan demo, step 1" in shown[0], "the box did not say who proposed it")
        check(done.outcome.status == "completed" and "1 passed" not in done.result_text,
              "send off let the output go back")

        (work / "report.py").write_text(
            "print('tests/test_auth.py::test_password_reset PASSED')\n"
            "print('E       assert token == expected')\n", encoding="utf-8")

        step("(6b-NO) the model: a command naming .env, and output with a credential")
        conn = open_database(data)
        try:
            terminal.approvals.extend([CODE])
            sending = dataclasses.replace(context, conn=conn, sending=lambda: True)
            named = asyncio.run(run_step.run_step({"argv": ["python", "check.py", ".env"]},
                                                  plan_id="demo2", position=1, context=sending))
            leaked = asyncio.run(run_step.run_step({"argv": ["python", "leak.py"]},
                                                   plan_id="demo3", position=1, context=sending))
            terminal.approvals.extend([CODE])
            report = asyncio.run(run_step.run_step({"argv": ["python", "report.py"]},
                                                   plan_id="demo4", position=1, context=sending))
        finally:
            conn.close()
        print(f"named .env: {named.result_text}")
        print(f"credential: {leaked.result_text}")
        print(f"test report: {report.result_text}")
        check(named.outcome.code == "denied_name_in_argv" and len(shown) == 3,
              "a model command naming .env was not refused before its box")
        check("a command can read any file your account can, including ones the harness "
              "itself never reads" in shown[1], "the box did not say what a command can read")
        check("[withheld: looked like a credential]" in leaked.result_text
              and "hunter2" not in leaked.result_text and "3 passed" in leaked.result_text
              and "done" in leaked.result_text and leaked.withheld == 1,
              "the credential line went back, or the ordinary lines did not")
        check("test_password_reset PASSED" in report.result_text
              and "assert token == expected" in report.result_text
              and "withheld" not in report.result_text,
              "an ordinary test report was withheld")

        step("(7) the audit: hashes, names and counts only")
        runs = query("SELECT source, state, code, program, exit_code FROM workspace_runs "
                     "ORDER BY rowid")
        for row in runs:
            print(f"workspace_runs: {row}")
        check([r[:2] for r in runs] == [
            ("person", "completed"), ("model", "completed"), ("model", "not_approved"),
            ("person", "not_approved"), ("person", "refused"), ("person", "refused"),
            ("person", "not_approved"), ("person", "completed"), ("model", "completed"),
            ("model", "refused"), ("model", "completed"), ("model", "completed")],
            "the rows do not say what happened")
        linked = query("SELECT COUNT(*) FROM tool_calls c JOIN workspace_runs r USING "
                       "(call_id) JOIN plan_runs p USING (plan_id) WHERE r.source = 'model'")
        check(linked == [(2,)], "the agent's runs are not linked to their plan and step")
        values = [str(v) for table in ("tool_calls", "workspace_runs")
                  for row in query(f"SELECT * FROM {table}")  # noqa: S608
                  for v in row]
        check(not any("check.py" in v or "passed" in v or "hunter2" in v or str(work) in v
                      for v in values),
              "a row holds an argument, a path or output")
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
