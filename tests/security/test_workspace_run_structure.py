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
                   "_create_platform_compatible_process"}
# `run` is also a method name elsewhere (asyncio.run, anyio.run, Click): only these receivers
# of `.run` are checked as processes.
PROCESS_RECEIVERS = {"subprocess", "os"}


def problems(source: str) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [f"import {a.name}" for a in node.names
                      if a.name.split(".")[0] in ("subprocess", "multiprocessing", "pty")]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in ("subprocess", "multiprocessing", "pty"):
                found += [f"from {module} import {a.name}" for a in node.names]
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                called = func.attr
                receiver = getattr(func.value, "id", "")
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


def test_the_clipboard_runs_only_its_fixed_tools():
    """One `subprocess.run`, in `run_tool`, with no shell; its program comes only from
    `clipboard.TOOLS` (a name looked up with `which`) plus that tool's fixed arguments, and
    the text goes on stdin, never into the words."""
    from harness.shell import clipboard

    source = (SHELL / "clipboard.py").read_text(encoding="utf-8")
    assert problems(source).count("call run") == 1
    [call] = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
              and getattr(node.func.value, "id", "") == "subprocess"]
    keywords = {k.arg for k in call.keywords}
    assert "shell" not in keywords and "input" in keywords
    assert [t.name for t in clipboard.TOOLS] == ["pbcopy", "clip", "wl-copy", "xclip"]
    seen: list[list[str]] = []
    board = clipboard.Clipboard(which=lambda name: f"/x/{name}",
                                run=lambda argv, data, timeout, env: seen.append(argv) or 1)
    clipboard.to_clipboard("texto; rm -rf x", board)
    assert seen == [["/x/pbcopy"], ["/x/clip"], ["/x/wl-copy"],
                    ["/x/xclip", "-selection", "clipboard"]]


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
])
def test_the_oracle_flags_every_form(sample):
    assert problems(sample)
