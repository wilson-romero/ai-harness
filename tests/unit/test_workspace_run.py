"""The command model and the bounded run of `code-run` (design D1-D7): argv only, no shell, a
program found on the PATH pinned at start, a working directory confined to the work folder,
an allow-listed environment, stdin closed, a timeout that ends the whole process tree and
output kept within caps. Synthetic scripts in `tmp_path`, run with this interpreter, offline.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from harness.mcp.client import StopSignal
from harness.workspace import run
from harness.workspace.root import check_root
from tests.conftest import PRIVATE_KEY_SAMPLE, make_symlink
from tests.workspace_support import HOME_ENVIRON, lookup_environ, run_environ

PYTHON = Path(sys.executable)
PATH = os.pathsep.join([str(PYTHON.parent), *os.environ.get("PATH", "").split(os.pathsep)])


@pytest.fixture
def folder(tmp_path):
    base = tmp_path / "work"
    (base / "src").mkdir(parents=True)
    (base / "src" / "app.py").write_text("print('hola')\n", encoding="utf-8")
    return base


@pytest.fixture
def root(folder, tmp_path):
    return check_root(str(folder), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def script(folder: Path, name: str, body: str) -> str:
    (folder / name).write_text(body, encoding="utf-8")
    return name


def command(root, argv, *, cwd=None, timeout_s=10, environ=None):
    return run.prepare(root, list(argv), cwd=cwd, timeout_s=timeout_s,
                       environ=environ if environ is not None else run_environ(PATH))


def execute(cmd, stop=None):
    return run.run_bounded(cmd, stop=stop or StopSignal())


# -- argv: a list, never a shell string (D1) ------------------------------------------------------


@pytest.mark.parametrize(("argv", "code"), [
    ([], "argv_empty"),
    ([""], "argv_empty"),
    (["python"] * (run.ARGV_MAX_ITEMS + 1), "argv_too_long"),
    (["python", "x" * (run.ARG_MAX_CHARS + 1)], "argv_too_long"),
    (["python", *(["y" * 1000] * 9)], "argv_too_long"),
    (["python", "a\x00b"], "argv_invalid_character"),
    (["python", "a\nb"], "argv_invalid_character"),
    (["python", "a\x1b[2Jb"], "argv_invalid_character"),
    (["python", "evil\u202etxt.py"], "argv_invalid_character"),
    (["python", "zero\u200bwidth"], "argv_invalid_character"),
    (["python", "cafe\u0301"], "argv_invalid_character"),
    (["python", "\udcff"], "argv_invalid_character"),
    (["python", "-m", "pytest", "|", "tee", "out"], "shell_syntax"),
    (["python", "x.py", ">", "out.txt"], "shell_syntax"),
    (["python", "x.py", "&&", "rm"], "shell_syntax"),
    (["python", "x.py", ";"], "shell_syntax"),
    (["python", "x.py", "2>&1"], "shell_syntax"),
])
def test_argv_outside_its_shape_is_refused(argv, code):
    with pytest.raises(run.RunRefused) as refused:
        run.check_argv(argv)
    assert refused.value.code == code


def test_shell_characters_inside_a_word_are_plain_text():
    assert run.check_argv(["python", "a|b", "*.py", "$HOME", "x>y"]) == (
        "python", "a|b", "*.py", "$HOME", "x>y")


# -- the environment: an allow-list (D4) ----------------------------------------------------------


def test_only_the_allow_list_reaches_the_command():
    environ = {
        "PATH": f"{PYTHON.parent}{os.pathsep}relative/bin{os.pathsep}.",
        "HOME": "/home/demo", "LANG": "es_CO.UTF-8", "TMPDIR": "/tmp/demo",
        "GITHUB_TOKEN": "ghp_" + "a" * 36, "HARNESS_DATA_DIR": "/data", "HTTPS_PROXY": "http://p",
        "http_proxy": "http://p", "VIRTUAL_ENV": "/v", "PYTHONPATH": "/x", "AWS_SECRET": "s",
        "BASH_FUNC_x%%": "() { evil; }", "TERM": "xterm-256color",
        # Windows' lookup extensions: copied on every platform (absent where none is set),
        # named here so the exact set is the same on macOS and Windows (Windows run 14, A).
        "PATHEXT": ".COM;.EXE",
    }
    env = run.command_env(environ)
    assert env == {"PATH": str(PYTHON.parent), "HOME": "/home/demo", "LANG": "es_CO.UTF-8",
                   "TMPDIR": "/tmp/demo", "PATHEXT": ".COM;.EXE", **run.FIXED_ENV}
    assert env["TERM"] == "dumb"


def test_the_tests_start_environment_carries_what_the_lookup_needs(root, folder):
    """Windows run 14, A: the tests handed `/run` `{"PATH": ...}` alone, so on Windows the
    bare `python` was looked up without PATHEXT and the file `python.exe` was never found
    (37 failures). Simulated here on any system: a program whose file has the `.EXE` suffix
    and a process environment with PATHEXT."""
    (folder / "bin").mkdir()
    tool = folder / "bin" / "tool.EXE"
    tool.write_text(f"#!{PYTHON}\n", encoding="utf-8")
    tool.chmod(0o755)
    process = {"PATHEXT": ".COM;.EXE", "GITHUB_TOKEN": "ghp_" + "e" * 36}
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["tool"], environ={"PATH": str(folder / "bin")})
    assert refused.value.code == "command_not_found"
    environ = {"PATH": str(folder / "bin"), **lookup_environ(process)}
    assert environ == {"PATH": str(folder / "bin"), "PATHEXT": ".COM;.EXE"}
    assert command(root, ["tool"], environ=environ).program.found == tool
    # The helper itself, with an injected process environment (review of #80: on macOS
    # `LOOKUP_ENVIRON` is empty, so comparing with it proved nothing there).
    assert run_environ(str(folder / "bin"), process=process) == environ
    assert run_environ("p", process=process, HOME="h") == {
        "PATH": "p", "PATHEXT": ".COM;.EXE", "HOME": "h"}
    assert command(root, ["tool"], environ=run_environ(str(folder / "bin"),
                                                       process=process)).program.found == tool
    assert run_environ("p", process={}) == {"PATH": "p"}


SINGLE_BYTE = {"LANG": "en_US.ISO8859-1", "LC_ALL": "en_US.ISO8859-1"}


def test_a_python_child_writes_its_pipes_in_utf8_whatever_the_code_page(root, folder):
    """Windows run 14, product point 1: the child's pipes took the ANSI code page (cp1252)
    there, and a script printing U+202E died with UnicodeEncodeError under `/run` while it
    worked in a console. `PYTHONIOENCODING=utf-8:backslashreplace` is in the fixed
    environment: a single-byte locale (ISO-8859-1 here, standing in for cp1252) leaves its
    pipes in UTF-8."""
    assert run.FIXED_ENV["PYTHONIOENCODING"] == "utf-8:backslashreplace"
    name = script(folder, "utf8.py", "import sys\nprint(sys.stdout.encoding, "
                  "sys.stderr.encoding)\nprint('fake \\u202e bidi')\n")
    result = execute(command(root, ["python", name], environ=run_environ(PATH, **SINGLE_BYTE)))
    assert result.exit_code == 0, run.render(result).text
    assert result.stdout.text().splitlines()[0] == "utf-8 utf-8"
    assert "<U+202E>" in run.render(result).text


def test_the_harness_leaves_a_python_child_s_file_encoding_alone(root, folder, monkeypatch):
    """Review of #80, owner decision: only the pipes are UTF-8. A child's default file
    encoding and UTF-8 mode are what they would be without the harness's fixed variable, and
    a single-byte file it reads with `open()` is read as before (`PYTHONUTF8=1` broke it).
    `errors='replace'` keeps a system whose own default is UTF-8 from failing both runs."""
    (folder / "data.txt").write_bytes(b"caf\xe9\n")
    name = script(folder, "files.py", "import locale, sys\nprint(locale.getpreferredencoding("
                  "False), sys.flags.utf8_mode)\nprint(ascii(open('data.txt', errors='replace').read()))\n")
    seen = {}
    for label, fixed in (("harness", dict(run.FIXED_ENV)),
                         ("without", {k: v for k, v in run.FIXED_ENV.items()
                                      if k != "PYTHONIOENCODING"})):
        monkeypatch.setattr(run, "FIXED_ENV", fixed)
        result = execute(command(root, ["python", name],
                                 environ=run_environ(PATH, **SINGLE_BYTE)))
        assert result.exit_code == 0, (label, run.render(result).text)
        seen[label] = result.stdout.text().splitlines()
    assert seen["harness"] == seen["without"]
    assert seen["harness"][0].endswith(" 0")  # not in UTF-8 mode


C_LOCALE = {"LANG": "C", "LC_ALL": "C"}


def test_a_name_that_is_not_utf8_never_breaks_a_python_child_and_stays_visible(root, folder):
    """Second review of #80, owner decision: in a C/POSIX locale (a start from an IDE, cron,
    Docker) a Python child's stdout keeps `surrogateescape` on its own, and plain
    `PYTHONIOENCODING=utf-8` made it `strict`: printing a file name that is not UTF-8 went
    from exit 0 to UnicodeEncodeError. With `:backslashreplace` it exits 0, the byte is shown
    as a visible escape, and the output still goes through the credential redaction.

    The name is decoded as POSIX decodes a file name (`surrogateescape`), on every platform:
    `os.fsdecode` is strict UTF-8 on Windows, where it raised before printing anything (CI on
    windows-latest, PR #82)."""
    token = "ghp_" + "d" * 36
    name = script(folder, "name.py", "import sys\nprint(sys.stdout.errors)\n"
                  "print(b'caf\\xff.txt'.decode('utf-8', 'surrogateescape'), "
                  f"'token {token}')\n")
    result = execute(command(root, ["python", name], environ=run_environ(PATH, **C_LOCALE)))
    shown = run.render(result)
    assert result.exit_code == 0, shown.text
    assert result.stdout.text().splitlines()[0] == "backslashreplace"
    assert "caf\\udcff.txt" in shown.text
    assert token not in shown.text and shown.redactions >= 1


def test_a_shell_function_value_is_never_copied():
    assert "HOME" not in run.command_env({"HOME": "() { :; }"})


def test_the_child_sees_exactly_the_allow_listed_environment(root, folder):
    name = script(folder, "env.py", "import os\nprint(sorted(os.environ))\n")
    environ = run_environ(PATH, HOME=str(folder), GITHUB_TOKEN="ghp_" + "b" * 36,
                          HARNESS_DATA_DIR="/data")
    result = execute(command(root, ["python", name], environ=environ))
    seen = result.stdout.text()
    assert "GITHUB_TOKEN" not in seen and "HARNESS_DATA_DIR" not in seen
    assert "'HOME'" in seen and "'PATH'" in seen and "'NO_COLOR'" in seen


# -- the program: found on the PATH pinned at start, shown absolute (D2) -------------------------


def test_a_bare_name_is_found_on_the_pinned_path_and_shown_absolute(root):
    cmd = command(root, ["python", "-c", "pass"])
    assert cmd.program.found.is_absolute()
    assert cmd.program.found.parent == PYTHON.parent
    assert cmd.argv[0] == "python"


def test_a_name_not_on_the_path_is_not_found(root):
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["no-such-program-xyz"])
    assert refused.value.code == "command_not_found"
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["python"], environ={})  # no PATH at start: no bare name is found
    assert refused.value.code == "command_not_found"


def test_a_relative_path_entry_never_finds_a_program(root, folder, monkeypatch):
    target = folder / "tool"
    target.write_text("#!/bin/sh\n", encoding="utf-8")
    target.chmod(0o755)
    monkeypatch.chdir(folder)
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["tool"], environ={"PATH": "."})
    assert refused.value.code == "command_not_found"


def test_a_program_of_the_folder_is_found_and_marked_inside(root, folder):
    tool = folder / "src" / "tool.py"
    tool.write_text(f"#!{PYTHON}\nprint('tool')\n", encoding="utf-8")
    tool.chmod(0o755)
    cmd = command(root, ["src/tool.py"])
    assert cmd.program.inside == "src/tool.py"
    assert command(root, ["python"]).program.inside is None


@pytest.mark.parametrize("name", ["sh", "bash", "zsh", "cmd", "cmd.exe", "powershell", "pwsh",
                                  "sudo", "su"])
def test_shells_elevation_and_escapes_are_refused(root, folder, name):
    fake = folder / name
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    with pytest.raises(run.RunRefused) as refused:
        command(root, [f"./{name}"])
    assert refused.value.code == "program_refused"


def test_a_link_to_a_shell_under_another_name_is_refused(root, folder):
    shell = folder / "bash"
    shell.write_text("#!/bin/sh\n", encoding="utf-8")
    shell.chmod(0o755)
    make_symlink(folder / "harmless", shell)
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["./harmless"])
    assert refused.value.code == "program_refused"


@pytest.mark.parametrize("name", ["build.bat", "build.CMD"])
def test_batch_files_are_refused(root, folder, name):
    batch = folder / name
    batch.write_text("@echo off\n", encoding="utf-8")
    batch.chmod(0o755)
    with pytest.raises(run.RunRefused) as refused:
        command(root, [f"./{name}"])
    assert refused.value.code == "program_refused"


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="the execute bit is POSIX only")
def test_a_file_without_the_execute_bit_is_not_executable(root, folder):
    (folder / "plain.py").write_text("print(1)\n", encoding="utf-8")
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["./plain.py"])
    assert refused.value.code == "not_executable"
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["./src"])
    assert refused.value.code == "not_executable"


# -- the working directory: inside the work folder (D3) ------------------------------------------


def test_the_working_directory_is_the_folder_or_a_folder_inside_it(root, folder):
    assert command(root, ["python"]).cwd == root.path
    assert command(root, ["python"], cwd="src").cwd == root.path / "src"
    assert command(root, ["python"], cwd=".").cwd_relative == "."


@pytest.mark.parametrize(("cwd", "code"), [
    ("..", "cwd_outside"),
    ("../other", "cwd_outside"),
    ("src/../..", "cwd_outside"),
    ("/tmp", "cwd_outside"),
    ("missing", "cwd_not_found"),
    ("src/app.py", "cwd_invalid"),
    (".git", "cwd_invalid"),
    ("src\\x", "cwd_invalid"),
])
def test_a_working_directory_outside_or_odd_is_refused(root, folder, cwd, code):
    (folder / ".git").mkdir()
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["python"], cwd=cwd)
    assert refused.value.code == code


def test_a_link_as_working_directory_is_refused(root, folder, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_symlink(folder / "away", outside)
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["python"], cwd="away")
    assert refused.value.code == "cwd_outside"


@pytest.mark.parametrize("timeout_s", [0, -1, run.TIMEOUT_MAX_S + 1])
def test_a_timeout_outside_its_bounds_is_refused(root, timeout_s):
    with pytest.raises(run.RunRefused) as refused:
        command(root, ["python"], timeout_s=timeout_s)
    assert refused.value.code == "timeout_invalid"


# -- the run: argv as given, stdin closed, exit code, cwd (D5) -----------------------------------


def test_arguments_reach_the_program_literally_with_no_shell(root, folder):
    name = script(folder, "args.py", "import sys\nprint(sys.argv[1:])\n")
    result = execute(command(root, ["python", name, "$HOME", "*.py", "a|b", "`id`", "x y"]))
    assert result.exit_code == 0 and result.stop == "exit"
    assert result.stdout.text().strip() == "['$HOME', '*.py', 'a|b', '`id`', 'x y']"


def test_exit_code_both_streams_and_the_working_directory(root, folder):
    name = script(folder, "both.py",
                  "import os, sys\nprint(os.getcwd())\nprint('bad', file=sys.stderr)\n"
                  "sys.exit(3)\n")
    result = execute(command(root, ["python", f"../{name}"], cwd="src"))
    assert result.exit_code == 3
    assert Path(result.stdout.text().strip()).resolve() == (root.path / "src").resolve()
    assert result.stderr.text().strip() == "bad"
    assert result.duration_ms >= 0 and result.tree_ended is True


def test_an_edit_of_the_same_size_in_the_same_second_is_seen_by_the_next_run(root, folder):
    """Found by the demo: Python's bytecode cache keys on the source's mtime in seconds and
    its size, so an edit like `a - b` -> `a + b` right after a run was hidden by a stale
    `.pyc`. Commands run with PYTHONDONTWRITEBYTECODE=1: they write no cache to go stale."""
    (folder / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    name = script(folder, "use.py", "import calc\nprint(calc.add(2, 3))\n")
    first = execute(command(root, ["python", name]))
    (folder / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    second = execute(command(root, ["python", name]))
    assert (first.stdout.text().strip(), second.stdout.text().strip()) == ("-1", "5")
    assert not (folder / "__pycache__").exists()


def test_stdin_is_closed(root, folder):
    name = script(folder, "ask.py", "import sys\ndata = sys.stdin.read()\nprint(repr(data))\n")
    started = time.monotonic()
    result = execute(command(root, ["python", name], timeout_s=20))
    assert result.stdout.text().strip() == "''"
    assert time.monotonic() - started < 10


def test_a_program_that_cannot_start_raises_start_failed(root, folder, monkeypatch):
    cmd = command(root, ["python", "-c", "pass"])
    monkeypatch.setattr(run, "_create_platform_compatible_process", _refuse_start)
    with pytest.raises(run.RunRefused) as refused:
        execute(cmd)
    assert refused.value.code == "start_failed"


async def _refuse_start(**_kwargs):
    raise PermissionError("denied")


# -- the timeout ends the whole tree (D6) ---------------------------------------------------------

TREE = """\
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", '''
import pathlib, time
beat = pathlib.Path("beat.txt")
n = 0
while True:
    n += 1
    beat.write_text(str(n))
    time.sleep(0.05)
'''])
print("started", flush=True)
time.sleep(600)
"""


def _beats(folder: Path) -> int:
    try:
        return int((folder / "beat.txt").read_text() or 0)
    except (OSError, ValueError):
        return 0


def test_the_timeout_ends_the_command_and_its_children(root, folder):
    name = script(folder, "tree.py", TREE)
    started = time.monotonic()
    result = execute(command(root, ["python", name], timeout_s=2))
    took = time.monotonic() - started
    assert result.stop == "timeout" and result.exit_code is None
    assert result.tree_ended is True
    assert took < 2 + run.TREE_END_BOUND_S
    assert "started" in result.stdout.text()
    before = _beats(folder)
    assert before > 0  # the grandchild did run
    time.sleep(0.5)
    assert _beats(folder) == before  # and no longer does


def test_a_stop_ends_the_tree_as_interrupted(root, folder):
    name = script(folder, "tree.py", TREE)
    stop = StopSignal()
    import threading

    threading.Timer(1.5, stop.set).start()
    result = execute(command(root, ["python", name], timeout_s=30), stop)
    assert result.stop == "interrupted" and result.tree_ended is True
    before = _beats(folder)
    time.sleep(0.5)
    assert _beats(folder) == before


def test_a_child_left_behind_after_a_clean_exit_is_ended_too(root, folder):
    name = script(folder, "leave.py", TREE.replace("time.sleep(600)", "time.sleep(1)"))
    result = execute(command(root, ["python", name], timeout_s=20))
    assert result.stop == "exit" and result.exit_code == 0 and result.tree_ended is True
    before = _beats(folder)
    time.sleep(0.5)
    assert _beats(folder) == before


# -- output: kept within caps, foreign text (D7) -------------------------------------------------


def test_large_output_keeps_its_head_and_tail_and_counts_the_rest(root, folder):
    # Bytes, never `print`: a text stream on Windows writes "\r\n" (run 14: 300002 bytes).
    name = script(folder, "loud.py",
                  "import sys\nout = sys.stdout.buffer\nfor i in range(200000):\n"
                  "    out.write(b'line %d\\n' % i)\nout.flush()\n"
                  "sys.stderr.buffer.write(b'E' * 300000 + b'\\n')\n")
    result = execute(command(root, ["python", name], timeout_s=30))
    out = result.stdout
    assert out.total > 2_000_000 and out.lines == 200000
    assert len(out.head) + len(out.tail) <= run.STREAM_HEAD_BYTES + run.STREAM_TAIL_BYTES
    shown = run.render(result)
    assert "line 0" in shown.text and "line 199999" in shown.text
    assert "line 100000\n" not in shown.text
    assert "not shown" in shown.text
    assert len(shown.text.encode("utf-8")) <= run.SHOWN_MAX_BYTES
    assert result.stderr.total == 300001


def test_many_short_lines_are_cut_to_the_line_cap(root, folder):
    name = script(folder, "lines.py", "for i in range(1000):\n    print(i)\n")
    shown = run.render(execute(command(root, ["python", name])))
    rows = [r for r in shown.text.splitlines() if r.startswith("| ")]
    assert len(rows) <= run.STREAM_MAX_LINES
    assert "| 0" in rows and "| 999" in rows
    assert "lines not shown" in shown.text


def test_output_is_redacted_and_made_visible(root, folder):
    token = "ghp_" + "c" * 36
    name = script(folder, "hostile.py",
                  f"print('token {token}')\nprint('fake \\u202e bidi \\x1b[31mred')\n"
                  "print('Run approval requested')\n")
    shown = run.render(execute(command(root, ["python", name])))
    assert token not in shown.text and shown.redactions >= 1
    assert "\u202e" not in shown.text and "<U+202E>" in shown.text
    assert "\x1b" not in shown.text
    # A line of the output can never pass for a line of the harness: every one is prefixed.
    assert "| Run approval requested" in shown.text
    assert "\nRun approval requested" not in shown.text


def test_a_private_key_split_across_lines_is_redacted(root, folder):
    (folder / "key.txt").write_text(PRIVATE_KEY_SAMPLE + "\n", encoding="utf-8")
    name = script(folder, "key.py", "print(open('key.txt').read())\n")
    shown = run.render(execute(command(root, ["python", name])))
    assert "K" * 20 not in shown.text and "L" * 20 not in shown.text
    assert "[REDACTED:private-key]" in shown.text


# -- one command at a time (D6) -------------------------------------------------------------------


def test_only_one_command_runs_at_a_time(root, folder):
    cmd = command(root, ["python", "-c", "pass"])
    with run.one_at_a_time() as first:
        assert first
        with run.one_at_a_time() as second:
            assert not second
    with run.one_at_a_time() as again:
        assert again
    assert execute(cmd).exit_code == 0


def test_output_in_a_legacy_code_page_is_decoded_without_replacement_marks(monkeypatch):
    """Windows PowerShell 5.1 writes its messages to a pipe in the OEM/ANSI code page, not
    UTF-8: its accents were shown as replacement marks. The first legacy code page this
    Python has decodes it (on Windows the console's `oem` one comes first)."""
    monkeypatch.setattr(run.locale, "getpreferredencoding", lambda _=True: "cp1252")
    raw = "El t\u00e9rmino no se reconoce".encode("cp1252")
    legacy = run._legacy_encodings()
    assert "cp1252" in legacy
    assert run.decode_output(raw) == raw.decode(legacy[0])
    assert "\ufffd" not in run.decode_output(raw)
    assert run.decode_output("t\u00e9rmino".encode()) == "t\u00e9rmino"
    # A character cut by the head bound is still UTF-8, not two letters of a legacy page.
    assert run.decode_output("t\u00e9".encode()[:2]) == "t\ufffd"


def test_undecodable_output_never_raises(monkeypatch):
    monkeypatch.setattr(run, "_legacy_encodings", lambda: ["ascii"])
    assert run.decode_output(b"caf\xff\xfe") == "caf\\xff\\xfe"
