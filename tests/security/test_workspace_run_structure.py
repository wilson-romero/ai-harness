"""Structure of the work folder's command runs (code-run design D1, D5).

One way to a command's process in `harness/workspace/` (the other process of the package is
`workspace-search`'s fixed grep worker, `matcher.py`): `run.py` calls the MCP SDK's
`_create_platform_compatible_process` exactly once, with a list of words, and imports only the
`PIPE` constant of `subprocess`. No module of the package or of the conversation has a shell,
`subprocess`, `os.system`, `os.popen`, an `exec*`/`spawn*` call or `shell=`. What this proves: the
source contains none of those forms. What it does not prove: what the SDK does inside (its
POSIX path is `anyio.open_process` with a list, read in `.venv/.../mcp/client/stdio.py`).
"""

from __future__ import annotations

import ast

import pytest

from tests.conftest import REPO_ROOT

PACKAGE = REPO_ROOT / "harness" / "workspace"
SHELL = REPO_ROOT / "harness" / "shell"
FORBIDDEN_CALLS = {"system", "popen", "Popen", "run", "call", "check_call", "check_output",
                   "create_subprocess_exec", "create_subprocess_shell", "open_process",
                   "spawnl", "spawnv", "spawnve", "spawnlp", "spawnvp", "execv", "execve",
                   "execvp", "execl", "execlp", "startfile", "posix_spawn", "posix_spawnp",
                   "_create_platform_compatible_process",
                   # review of #71 at 768af4e, item 3: the environment variants, fork, and
                   # the imports by name that would reach any of the above
                   "spawnle", "spawnlpe", "spawnvpe", "execle", "execlpe", "execvpe",
                   "fork", "forkpty", "__import__", "import_module"}
# `run` is also a method name elsewhere (asyncio.run, anyio.run, Click): only these receivers
# of `.run` are checked as processes. `open` is everywhere (os.open, Path.open): only
# `webbrowser`'s opens a program.
PROCESS_RECEIVERS = {"subprocess", "os"}
BROWSER_OPENS = {"open", "open_new", "open_new_tab"}
FORBIDDEN_MODULES = ("subprocess", "multiprocessing", "pty", "webbrowser", "importlib")


def problems(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [f"import {a.name}" for a in node.names
                      if a.name.split(".")[0] in FORBIDDEN_MODULES]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in FORBIDDEN_MODULES:
                found += [f"from {module} import {a.name}" for a in node.names]
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                called = func.attr
                receiver = getattr(func.value, "id", "")
                if called in BROWSER_OPENS and receiver == "webbrowser":
                    found.append(f"call webbrowser.{called}")
                if called in ("run", "call") and receiver not in PROCESS_RECEIVERS:
                    called = ""
            else:
                called = getattr(func, "id", "")
                if called in ("run", "call"):
                    called = ""
            if called in FORBIDDEN_CALLS:
                found.append(f"call {called}")
            for keyword in node.keywords:
                if keyword.arg == "shell":
                    found.append("shell=")
    return found


ALLOWED = {
    ("run.py", "from subprocess import PIPE"),
    ("run.py", "call _create_platform_compatible_process"),
    # `workspace-search`'s grep worker: a fixed `python -I -S -c <fixed source>`, no word of
    # anyone's; its own structure tests (tests/security/test_workspace_search_*) pin it.
    ("matcher.py", "import subprocess"),
    ("matcher.py", "call Popen"),
}
# shell-tui D7 (revised 2026-11-30): the conversation's one process outside `/run` is the
# system's clipboard tool, a fixed program of `clipboard.TOOLS` with fixed arguments and the
# shown text on its stdin; `test_the_clipboard_runs_only_its_fixed_tools` pins it.
SHELL_ALLOWED = {
    ("clipboard.py", "import subprocess"),
    ("clipboard.py", "call run"),
}


def test_the_work_folder_and_the_conversation_have_one_way_to_a_process():
    offenders = []
    for path in [*sorted(PACKAGE.rglob("*.py")), *sorted(SHELL.rglob("*.py"))]:
        allowed = ALLOWED if path.parent == PACKAGE else SHELL_ALLOWED
        offenders += [f"{path.name}: {p}" for p in problems(path.read_text(encoding="utf-8"))
                      if (path.name, p) not in allowed]
    assert offenders == []


CLIPBOARD = SHELL / "clipboard.py"
# What of `subprocess` clipboard.py may name, each only as `subprocess.<attr>`.
SUBPROCESS_ATTRS = {"run", "DEVNULL", "TimeoutExpired"}


def _clipboard_tree() -> ast.Module:
    return ast.parse(CLIPBOARD.read_text(encoding="utf-8"))


def test_the_clipboard_names_subprocess_only_plainly():
    """`import subprocess` once, no alias, no `from subprocess import`; every use of the name
    is `subprocess.<one of SUBPROCESS_ATTRS>`; no `getattr` on it; `subprocess.run` is never
    bound to another name, only called (review of #71, finding 3)."""
    tree = _clipboard_tree()
    imports = [a for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
               if a.name.split(".")[0] == "subprocess"]
    assert [(a.name, a.asname) for a in imports] == [("subprocess", None)]
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                and (n.module or "").split(".")[0] == "subprocess"]
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "subprocess":
            parent = parents[node]
            assert isinstance(parent, ast.Attribute) and parent.attr in SUBPROCESS_ATTRS, \
                ast.dump(parent)
            if parent.attr == "run":
                assert isinstance(parents[parent], ast.Call) and \
                    parents[parent].func is parent, "subprocess.run is only called"
    runs = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "run"
            and getattr(n.value, "id", "") == "subprocess"]
    assert len(runs) == 1


def test_the_clipboard_runner_is_one_call_with_a_timeout_stdin_and_no_shell():
    """The one call is inside `_run`, which takes a table entry and never a program: it
    refuses a tool not of the table, finds the program itself (`locate`, the only binding of
    `program`) and starts `[str(program), *tool.args]` (review of #71 at 768af4e, item 1);
    the text goes by `input=data`; standard output and error go to DEVNULL;
    `timeout=TIMEOUT_S`; the environment is `tool_env`; no `shell`, `stdin`, `cwd` or
    `executable`."""
    tree = _clipboard_tree()
    [runner] = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run"]
    assert [a.arg for a in runner.args.args] == ["tool", "data", "search", "refused"]
    assert not runner.args.kwonlyargs and runner.args.vararg is None and \
        runner.args.kwarg is None
    body = runner.body[1:] if isinstance(runner.body[0], ast.Expr) else runner.body
    assert isinstance(body[0], ast.If) and ast.unparse(body[0].test) == "tool not in TOOLS"
    assert "program = locate(tool, search, refused)" in [ast.unparse(s) for s in body[:3]]
    bindings = [n for n in ast.walk(runner) if isinstance(n, ast.Name) and n.id == "program"
                and isinstance(n.ctx, ast.Store)]
    assert len(bindings) == 1
    [call] = [n for n in ast.walk(runner) if isinstance(n, ast.Call)
              and isinstance(n.func, ast.Attribute) and n.func.attr == "run"]
    assert ast.unparse(call.args[0]) == "[str(program), *tool.args]" and len(call.args) == 1
    keywords = {k.arg: ast.unparse(k.value) for k in call.keywords}
    assert keywords == {"input": "data", "stdout": "subprocess.DEVNULL",
                        "stderr": "subprocess.DEVNULL", "timeout": "TIMEOUT_S",
                        "env": "tool_env(tool, search)", "check": "False"}
    calls_elsewhere = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                       and isinstance(n.func, ast.Attribute) and n.func.attr == "run"
                       and getattr(n.func.value, "id", "") == "subprocess"
                       and n is not call]
    assert calls_elsewhere == []


def test_only_the_clipboard_reaches_its_runner():
    """No module of the harness but clipboard.py names `_run` of the clipboard: no import of
    it, no `clipboard._run`, no `Clipboard(run=...)`, no `subprocess` from clipboard."""
    offenders = []
    for path in sorted((REPO_ROOT / "harness").rglob("*.py")):
        if path == CLIPBOARD:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("clipboard"):
                offenders += [f"{path.name}: import {a.name}" for a in node.names
                              if a.name in ("_run", "subprocess", "*")]
            elif isinstance(node, ast.Attribute) and node.attr in ("_run", "subprocess") \
                    and getattr(node.value, "id", "") == "clipboard":
                offenders.append(f"{path.name}: clipboard.{node.attr}")
            elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Clipboard":
                offenders += [f"{path.name}: Clipboard({k.arg}=)" for k in node.keywords
                              if k.arg in ("run", None)]  # None: **kwargs
    assert offenders == []


def test_the_clipboard_tools_are_the_table_with_its_fixed_words():
    from harness.shell import clipboard

    assert [(t.name, t.where, t.args) for t in clipboard.TOOLS] == [
        ("pbcopy", clipboard.USR_BIN, ()), ("clip", clipboard.SYSTEM32, ()),
        ("wl-copy", clipboard.ON_PATH, ()), ("xclip", clipboard.ON_PATH, ("-selection", "clipboard"))]
    seen: list[str] = []
    board = clipboard.Clipboard(search=clipboard.Search(),
                                run=lambda tool, data, search, refused:
                                seen.append(tool.name) or 1)
    clipboard.to_clipboard("texto; rm -rf x", board)
    assert seen == ["pbcopy", "clip", "wl-copy", "xclip"]


def test_the_command_is_started_exactly_once_with_a_list():
    source = (PACKAGE / "run.py").read_text(encoding="utf-8")
    assert problems(source).count("call _create_platform_compatible_process") == 1
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
             and getattr(node.func, "id", "") == "_create_platform_compatible_process"]
    keywords = {k.arg: k.value for k in calls[0].keywords}
    assert isinstance(keywords["args"], ast.Call) and keywords["args"].func.id == "list"
    assert "shell" not in keywords


@pytest.mark.parametrize("sample", [
    "import subprocess",
    "from subprocess import run",
    "import os\nos.system('x')",
    "import os\nos.popen('x')",
    "import os\nos.execv('x', [])",
    "import subprocess\nsubprocess.run('x', shell=True)",
    "f(shell=True)",
    "import asyncio\nasyncio.create_subprocess_shell('x')",
    "import anyio\nanyio.open_process('x')",
    "import pty",
    # review of #71 at 768af4e, item 3: the gaps of the scanner
    "__import__('subprocess')",
    "import importlib",
    "from importlib import import_module",
    "importlib.import_module('subprocess')",
    "import os\nos.fork()",
    "import os\nos.forkpty()",
    "import os\nos.spawnle(0, 'x', 'x', {})",
    "import os\nos.spawnlpe(0, 'x', 'x', {})",
    "import os\nos.spawnvpe(0, 'x', [], {})",
    "import os\nos.execle('x', 'x', {})",
    "import os\nos.execlpe('x', 'x', {})",
    "import os\nos.execvpe('x', [], {})",
    "import webbrowser",
    "webbrowser.open('https://example.invalid/')",
    "webbrowser.open_new_tab('https://example.invalid/')",
])
def test_the_oracle_flags_every_form(sample):
    assert problems(sample)
