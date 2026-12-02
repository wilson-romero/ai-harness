"""Findings of the independent review of PR #63 (`496db91`), each as the test that failed
first: the program lookup never searches the working directory nor the live PATHEXT; a
private key cut by the head/tail bound never shows its body; the status line says what was
ended; the identity of the program includes its change time; a box says which words name
files read at run time; spaces other than U+0020 are refused; an approval code of one box
never approves another; `find -exec ... ;` is a command, not shell syntax; an outside path
after `=` or `@` is noticed. Synthetic files in `tmp_path`, this interpreter, offline."""

from __future__ import annotations

import asyncio
import base64
import os
import random
import shutil
import sys
from pathlib import Path

import pytest

from harness.mcp.client import StopSignal
from harness.workspace import run, run_flow
from harness.workspace.root import check_root
from harness.workspace.server import Folder
from harness.workspace.write_flow import Asker
from tests.plan_support import rows
from tests.shell_support import CODE, ScriptedTerminal
from tests.workspace_support import HOME_ENVIRON, run_environ

PYTHON = Path(sys.executable)
PATH = str(PYTHON.parent)
KEY = b"r" * 32
SESSION = "00000000-0000-4000-8000-000000000063"
# Split so that the repository holds no key block (scripts/check_public_safety.py).
BEGIN_RSA = "-----BEGIN " + "RSA PRIVATE KEY-----"
END_RSA = "-----END " + "RSA PRIVATE KEY-----"
BEGIN_PLAIN = "-----BEGIN " + "PRIVATE KEY-----"
MARK = "import pathlib\npathlib.Path('ran.txt').write_text('yes')\n"


@pytest.fixture
def folder(tmp_path):
    base = tmp_path / "work"
    (base / "src").mkdir(parents=True)
    (base / "mark.py").write_text(MARK, encoding="utf-8")
    return base


@pytest.fixture
def root(folder, tmp_path):
    return check_root(str(folder), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def tool(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f"#!{PYTHON}\nprint('{name}')\n", encoding="utf-8")
    path.chmod(0o755)
    return path


# -- 2. the lookup: by hand, over the frozen absolute entries and the frozen PATHEXT ------------


def test_the_lookup_never_uses_shutil_which(root, folder, monkeypatch):
    """`shutil.which` on Windows tries the current directory first, even with `path=`, and
    reads the live PATHEXT: simulated here by a `which` that does exactly that."""
    tool(folder, "python")

    def windows_which(name, mode=os.F_OK | os.X_OK, path=None):
        here = Path.cwd() / name
        return str(here) if here.exists() else None

    monkeypatch.setattr(shutil, "which", windows_which)
    monkeypatch.chdir(folder)
    found = run.prepare(root, ["python"], cwd=None, timeout_s=5, environ=run_environ(PATH))
    assert found.program.found.parent == PYTHON.parent  # never the folder's `python`


def test_the_frozen_pathext_finds_a_windows_program_and_the_live_one_is_ignored(
        root, tmp_path, monkeypatch):
    bin_one, bin_two = tmp_path / "bin1", tmp_path / "bin2"
    tool(bin_one, "lint.EVIL")  # first on the PATH, with an extension only the live list has
    tool(bin_two, "lint.EXE")
    monkeypatch.setenv("PATHEXT", ".EVIL")
    environ = {"PATH": os.pathsep.join([str(bin_one), str(bin_two)]), "PATHEXT": ".COM;.EXE"}
    found = run.prepare(root, ["lint"], cwd=None, timeout_s=5, environ=environ)
    assert found.program.found == bin_two / "lint.EXE"


def test_a_name_with_its_extension_is_looked_up_as_it_is(root, tmp_path):
    # The file is named as the word is written: a case-sensitive file system (Linux) has no
    # `lint.exe` when the file is `lint.EXE`. The extension still differs in case from PATHEXT.
    tool(tmp_path / "bin", "lint.exe")
    environ = {"PATH": str(tmp_path / "bin"), "PATHEXT": ".EXE"}
    found = run.prepare(root, ["lint.exe"], cwd=None, timeout_s=5, environ=environ)
    assert found.program.found.name.casefold() == "lint.exe"


def test_a_hit_is_always_in_one_of_the_frozen_entries(root, folder, tmp_path):
    tool(folder, "only-here")
    with pytest.raises(run.RunRefused) as refused:
        run.prepare(root, ["only-here"], cwd=None, timeout_s=5,
                    environ={"PATH": str(tmp_path / "empty")})
    assert refused.value.code == "command_not_found"
    assert run.find_on_path("only-here", entries=(str(folder),), pathext="") == \
        folder / "only-here"
    assert run.find_on_path("../work/only-here", entries=(str(tmp_path / "bin"),),
                            pathext="") is None


# -- 3. a private key cut by the head/tail bound ------------------------------------------------


def _key_lines(count: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    return [base64.b64encode(bytes(rng.randrange(256) for _ in range(48))).decode("ascii")
            for _ in range(count)]


def _shown(root, folder, text: str) -> str:
    (folder / "out.txt").write_text(text, encoding="utf-8")
    (folder / "cat.py").write_text("import sys\nsys.stdout.write(open('out.txt').read())\n",
                                   encoding="utf-8")
    command = run.prepare(root, ["python", "cat.py"], cwd=None, timeout_s=10,
                          environ=run_environ(PATH))
    return run.render(run.run_bounded(command, stop=StopSignal())).text


def test_a_key_whose_middle_is_cut_shows_no_body_line_and_no_end(root, folder):
    """The reviewer's shape: BEGIN, body, ~25 KB of filler, body, END."""
    first, last = _key_lines(10, 1), _key_lines(10, 2)
    filler = [f"filler line {n:05d} " + "." * 40 for n in range(420)]
    text = "\n".join([BEGIN_RSA, *first, *filler, *last,
                      END_RSA, "after the key"]) + "\n"
    shown = _shown(root, folder, text)
    assert not any(line in shown for line in first + last)
    assert "-----END" not in shown and "[REDACTED:private-key]" in shown
    assert "after the key" in shown


def test_a_realistic_key_across_the_cut_shows_no_body_line(root, folder):
    """1.5 KB of noise, a 3.2 KB RSA key, 4 KB more: BEGIN in the head, END in the tail."""
    noise = [f"collected {n} items " + "-" * 50 for n in range(22)]
    body = _key_lines(52, 3)
    more = [f"PASSED tests/test_{n}.py::test_case " + "=" * 20 for n in range(70)]
    text = "\n".join([*noise, BEGIN_RSA, *body,
                      END_RSA, *more]) + "\n"
    shown = _shown(root, folder, text)
    assert not any(line in shown for line in body)
    assert "-----END" not in shown and "[REDACTED:private-key]" in shown
    assert noise[0] in shown and more[-1] in shown


def test_body_lines_right_after_the_cut_of_an_open_key_are_masked(root, folder):
    """A key that never ends: its BEGIN in the head, only body lines in the tail."""
    body = _key_lines(400, 4)
    text = "\n".join([BEGIN_PLAIN, *body, "trailing text"]) + "\n"
    shown = _shown(root, folder, text)
    assert not any(line in shown for line in body)
    assert "trailing text" in shown


# -- 4. the truth about what was ended ----------------------------------------------------------


def test_the_status_line_says_the_group_was_ended_not_the_tree():
    command = run.Command(("python",), run.Program(PYTHON, PYTHON, (0, 0, 0, 0, 0), None),
                          Path("."), ".", (0, 0), {}, 5)
    result = run.RunResult(0, "exit", 10, run.Capture(), run.Capture(), True)
    line = run.status_line(command, result)
    assert "its process group was ended; a program that left the group is not tracked" in line
    assert "tree" not in line


# -- 5. the identity includes the change time ---------------------------------------------------


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="st_ctime is the change time on POSIX only")
def test_a_program_rewritten_in_place_with_its_size_and_mtime_kept_does_not_run(root, folder):
    path = tool(folder, "build-tool")
    command = run.prepare(root, ["./build-tool"], cwd=None, timeout_s=5,
                          environ=run_environ(PATH))
    before = os.stat(path)
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("print", "PRINT"), encoding="utf-8")  # same size
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert os.stat(path).st_size == before.st_size
    assert os.stat(path).st_mtime_ns == before.st_mtime_ns
    with pytest.raises(run.RunRefused) as refused:
        run.recheck(root, command)
    assert refused.value.code == "executable_changed"


# -- 7. spaces other than U+0020 ----------------------------------------------------------------


@pytest.mark.parametrize("space", [" ", " ", " ", " ", " ", "　",
                                   " ", "⠀"])
def test_a_space_other_than_the_ascii_one_is_refused(space):
    with pytest.raises(run.RunRefused) as refused:
        run.check_argv(["python", f"a{space}b"])
    assert refused.value.code == "argv_invalid_character"


# -- 9. find's own terminator -------------------------------------------------------------------


def test_find_exec_terminator_is_a_word_and_a_lone_semicolon_still_is_not():
    argv = ["find", ".", "-name", "*.pyc", "-exec", "rm", "{}", ";"]
    assert run.check_argv(argv) == tuple(argv)
    assert run.check_argv(["find", ".", "-execdir", "ls", ";", "-ok", "x", ";"])
    for refused in (["python", "x.py", ";"], ["find", ".", "-exec", "rm", "{}", ";", ";"]):
        with pytest.raises(run.RunRefused) as raised:
            run.check_argv(refused)
        assert raised.value.code == "shell_syntax"


def test_the_refused_names_are_the_shells_and_the_elevations_only():
    assert run.REFUSED_PROGRAMS == frozenset({
        "sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "cmd", "powershell", "pwsh",
        "sudo", "doas", "su", "runas"})


# -- 6, 8, 10, 12: the box ----------------------------------------------------------------------


@pytest.fixture
def session(conn):
    conn.execute("INSERT INTO sessions (session_id, name, provider, status, created_at, "
                 "updated_at) VALUES (?, 'demo', 'mock', 'active', 'now', 'now')", (SESSION,))
    conn.commit()
    return SESSION


def _ask(answers):
    terminal = ScriptedTerminal([], list(answers))
    shown: list[str] = []

    def show(header, content, details=()):
        shown.append("\n".join([*header, *content, *details]))
        return shown[-1]

    return Asker(terminal=terminal, show=show, say=lambda _: None, ttl_s=60), shown


def _go(conn, data_dir, folder, argv, the_asker):
    work = Folder(check_root(str(folder), data_dir=data_dir, environ=HOME_ENVIRON))
    return asyncio.run(run_flow.run_command(
        conn, run_flow.RunRequest(tuple(argv), timeout_s=10), key=KEY, data_dir=data_dir,
        session_id=SESSION, folder=work, environ=run_environ(PATH, HOME="/home/demo"),
        asker=the_asker))


def test_an_approval_code_of_one_box_never_approves_another(conn, data_dir, session, folder):
    first, shown = _ask(["n", "reject"])
    _go(conn, data_dir, folder, ["python", "mark.py"], first)
    old = next(line.split()[-1] for line in shown[0].splitlines() if "hash:" in line)
    second, shown_again = _ask([old[:8], "n", "reject"])
    outcome = _go(conn, data_dir, folder, ["python", "mark.py"], second)
    assert outcome.status == "not_approved" and not (folder / "ran.txt").exists()
    new = next(line.split()[-1] for line in shown_again[0].splitlines() if "hash:" in line)
    assert new != old
    assert rows(conn, "SELECT state FROM workspace_runs") == [("not_approved",),
                                                               ("not_approved",)]


def test_a_word_that_names_a_file_of_the_folder_is_said_to_be_read_at_run_time(
        conn, data_dir, session, folder):
    the_asker, shown = _ask([None])
    _go(conn, data_dir, folder, ["python", "mark.py", "-q", "src"], the_asker)
    assert ("files:    word 1 names a file of the folder, read when the command runs: its "
            "content is not part of this approval") in shown[0]


@pytest.mark.parametrize("word", ["x=/etc", "@/etc/passwd", "--out=~/x", "name=../up"])
def test_an_outside_path_after_an_equals_or_an_at_is_noticed(word):
    assert run_flow.outside_words(("python", word)) == [1]


def test_the_box_says_the_home_files_are_readable(conn, data_dir, session, folder):
    the_asker, shown = _ask([None])
    _go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert "~/.ssh" in shown[0] and "~/.aws" in shown[0]
    assert "its process group is ended" in shown[0]
    assert "the refused names (shells, sudo) are a convenience, not a control" in shown[0]


def test_the_header_holds_no_path_so_any_path_length_fits(conn, data_dir, session, folder):
    the_asker, shown = _ask([None])
    _go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    header, _, content = shown[0].partition("command: ")
    assert str(PYTHON.parent) not in header and str(folder.resolve()) not in header
    assert f"program: {PYTHON.parent / 'python'}" in content
    assert f"cwd:     . in {folder.resolve()}" in content
