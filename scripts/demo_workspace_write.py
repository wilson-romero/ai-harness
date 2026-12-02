"""Demo of workspace-write (slice B3): create and edit files of the work folder, one box per
file with its exact diff.

Usage: uv run python scripts/demo_workspace_write.py
       uv run python scripts/demo_workspace_write.py --prepare DIR

Same code on every platform. The synthetic work folder is built in a temporary directory from
`tests/fixtures/workspace/` (no real project content), with its own data directory; nothing
outside them is read or written. Part 1 runs `main.py workspace write|edit` as a subprocess,
which has no terminal: the box is shown and nothing is written. Part 2 drives the plain
conversation in this process with the scripted Mock and the scripted terminal the tests use:
a plain message reads a file, then another edits it after the typed code (agent-by-default: a
message is the agent); a rejection, an unread file, a path outside and `/plan` (plan mode)
write nothing. Every refusal case must say NO. The second form runs
nothing: it builds the synthetic folder and a Mock script in DIR (outside the repository) and
prints the commands to try it by hand.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import sqlite3
import sys
import tempfile
from pathlib import Path

from demo_common import ROOT, base_env, check, harness, header, run, step

sys.path.insert(0, str(ROOT))

BUILD = ROOT / "tests" / "fixtures" / "workspace" / "build.py"
ASK_READ = "lee el modulo de demo"
ASK_EDIT = "cambia el saludo"
ASK_WRITE = "crea una nota"
ASK_AGENT = "cambia el saludo tu solo"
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


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): _sha(p) for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink()}


def demo() -> list[str]:
    header()
    builder = _builder()
    skipped: list[str] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        base = Path(work)
        built = builder.build(base / "base")
        data = base / "data"
        env = base_env(HARNESS_DATA_DIR=str(data))
        folder = str(built.root)
        source = base / "nota.txt"
        # LF, as the rule asks: `write_text` alone writes CRLF on Windows (Windows run 14, C).
        source.write_text("# Nota\n- sintetica\n", encoding="utf-8", newline="\n")
        crlf = base / "nota-crlf.txt"
        crlf.write_bytes(b"# Nota\r\n- sintetica\r\n")

        step("(1) CLI write without a terminal: the box is shown, nothing is written")
        result = harness(env, "workspace", "write", "docs/nota.md", "--root", folder,
                         "--from", str(source))
        check(result.returncode == 1 and "Write approval requested" in result.stderr
              and "| +# Nota" in result.stderr and result.stdout == "",
              "the box was not shown on stderr")
        check(not (built.root / "docs" / "nota.md").exists(), "a file was written without a code")

        cli_cases = [
            ("write over an existing file", ["write", "README.md", "--from", str(source)],
             "exists"),
            ("write outside the folder", ["write", "../fuera.txt", "--from", str(source)],
             "dot_component"),
            ("write a .env", ["write", ".env.local", "--from", str(source)], "denied_name"),
            ("write in .git", ["write", ".git/hooks/pre-commit", "--from", str(source)],
             "denied_component"),
            ("write in .github", ["write", ".github/workflows/x.yml", "--from", str(source)],
             "hidden_target"),
            ("write a file with CRLF line ends", ["write", "docs/crlf.md", "--from", str(crlf)],
             "invisible_in_content: line 1 of the new content ends in a carriage return: the "
             "text has CRLF (Windows) line ends; save it with LF line ends"),
            ("edit without the read's sha", ["edit", "src/app.py", "--old", str(source),
                                             "--new", str(source), "--read-sha256",
                                             "0" * 12], "changed_since_read"),
        ]
        if built.links:
            cli_cases.append(("edit through a symlink", [
                "edit", "src/escape.py", "--old", str(source), "--new", str(source),
                "--read-sha256", "0" * 12], "link"))
        else:
            skipped.append("symlink: this account cannot create symbolic links")
        if built.hard_link:
            cli_cases.append(("edit a hard link", [
                "edit", "notes.txt", "--old", str(source), "--new", str(source),
                "--read-sha256", "0" * 12], "hard_link"))
        else:
            skipped.append("hard link: this file system has none")
        before = _tree(built.root)
        for title, args, code in cli_cases:
            step(f"(NO) {title}")
            result = harness(env, "workspace", *args[:2], "--root", folder, *args[2:])
            check(result.returncode == 1 and code in result.stderr,
                  f"{title} was not refused with {code}")
        check(_tree(built.root) == before, "a refused command changed the folder")
        check(not (base / "fuera.txt").exists(), "a file was written outside the folder")

        demo_plan(base, built, builder)
    return skipped


def demo_plan(base: Path, built, builder) -> None:
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.plan_support import plan_reply
    from tests.shell_support import CODE, ScriptedTerminal, make_conversation

    class Recording(MockProvider):
        def __init__(self, responses: dict) -> None:
            super().__init__(responses=responses)
            self.prompts: list[str] = []

        async def ask(self, request, on_sent, *, on_mode=None, events=None) -> str:
            self.prompts.append(request.prompt)
            return await super().ask(request, on_sent, on_mode=on_mode)

    data = base / "data-plan"
    folder = str(built.root)
    app = built.root / "src" / "app.py"

    def converse(lines, responses, approvals=()):
        conn = open_database(data)
        try:
            provider = Recording(responses)
            terminal = ScriptedTerminal([f"/workspace {folder}", *lines], list(approvals))
            conversation, _, _ = make_conversation(
                conn, data, terminal, provider, columns=10_000,
                environ={}, mcp_config=lambda: LoadedConfig(None))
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

    read = _step("a", "read", path="src/app.py")
    edit = _step("e", "edit", path="src/app.py", old_lines=[OLD], new_lines=[NEW])
    note = _step("w", "write", path="docs/nota.md", lines=["# Nota", "- sintetica"])
    original = app.read_bytes()

    step("(2-NO) a message edits a file not read in this session")
    text, _ = converse([ASK_EDIT], {ASK_EDIT: plan_reply(edit)}, [CODE])
    check("not_read" in text and "Edit approval requested" not in text
          and app.read_bytes() == original, "an unread file was edited")

    step("(2-NO) a message's rejected box: nothing written")
    text, _ = converse([ASK_WRITE], {ASK_WRITE: plan_reply(note)}, ["n", "reject"])
    check("Write approval requested" in text and not (built.root / "docs" / "nota.md").exists(),
          "a rejected write was written")

    step("(2-NO) /plan is plan mode: the model asks for an edit, nothing is written")
    text, provider = converse([f"/plan {ASK_AGENT}"], {
        "vuelta 1 de": plan_reply(read), "vuelta 2 de": plan_reply(edit),
        "vuelta 3 de": "Respuesta final sintetica."}, [CODE, CODE])
    check(app.read_bytes() == original and "Edit approval requested" not in text
          and "workspace.edit(" not in provider.prompts[0], "/plan could write")

    step("(2) a message reads src/app.py, another edits it after its box with the exact diff")
    text, _ = converse([ASK_READ, ASK_EDIT],
                       {ASK_READ: plan_reply(read), ASK_EDIT: plan_reply(edit)}, [CODE])
    check("Edit approval requested" in text and f"-{OLD}" in text and f"+{NEW}" in text
          and "no sandbox" in text, "the box did not show the exact diff")
    check(app.read_bytes() == original.replace(b"hello", b"hola"), "the edit was not applied")

    step("(2) a message creates docs/nota.md after its box")
    text, _ = converse([ASK_WRITE], {ASK_WRITE: plan_reply(note)}, [CODE])
    check((built.root / "docs" / "nota.md").read_bytes() == b"# Nota\n- sintetica\n",
          "the new file is not what the box showed")

    step("(3) the audit and the pre-image: hashes and sizes only; the old bytes kept privately")
    rows = query("SELECT kind, approval, state, code FROM workspace_writes ORDER BY rowid")
    print(f"workspace_writes: {rows}")
    check(("edit", "granted", "applied", "ok") in rows
          and ("create", "rejected", "not_approved", "ok") in rows,
          "the rows do not say what happened")
    values = [str(v) for table in ("tool_calls", "workspace_writes")
              for row in query(f"SELECT * FROM {table}")  # noqa: S608
              for v in row]
    check(not any("app.py" in v or "hola" in v or "Nota" in v for v in values),
          "a row holds a path or file text")
    kept = list((data / "workspace-undo").glob("*.json"))
    check(len(kept) == 2, "the pre-images were not kept")


def prepare(target: Path) -> int:
    """Build the synthetic folder and a Mock script in `target` to try it by hand."""
    import json
    import shlex

    from tests.plan_support import plan_reply

    target = target.resolve()
    if target == ROOT or ROOT in target.parents:
        print("error: DIR must be outside the repository", file=sys.stderr)
        return 2
    target.mkdir(parents=True, exist_ok=True)
    built = _builder().build(target / "base")
    read = _step("a", "read", path="src/app.py")
    edit = _step("e", "edit", path="src/app.py", old_lines=[OLD], new_lines=[NEW])
    note = _step("w", "write", path="docs/nota.md", lines=["# Nota", "- sintetica"])
    responses = target / "mock-responses.json"
    responses.write_text(json.dumps({ASK_READ: plan_reply(read), ASK_EDIT: plan_reply(edit),
                                     ASK_WRITE: plan_reply(note)}, ensure_ascii=False),
                         encoding="utf-8")
    env = {"HARNESS_DATA_DIR": target / "data", "HARNESS_PROVIDER": "mock",
           "HARNESS_MOCK_RESPONSES": responses}
    print(" ".join(f"{name}={shlex.quote(str(value))}" for name, value in env.items())
          + " uv run python main.py chat")
    print(f"then type: /workspace {shlex.quote(str(built.root))}")
    print(f"           {ASK_READ}")
    print(f"           {ASK_EDIT}      (type the code of the box)")
    print(f"           {ASK_WRITE}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--prepare":
        sys.exit(prepare(Path(sys.argv[2])))
    sys.exit(run(demo))
