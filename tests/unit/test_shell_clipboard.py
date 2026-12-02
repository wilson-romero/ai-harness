"""Copying what the conversation shows (shell-tui D7, revised): to the system's clipboard by
its own tool, else to an owner-only file under the data directory.

No test reaches a real clipboard tool. The lookup is tested on a temporary folder of fake
programs; the runner is tested with the test's own program (this Python reading a script on
its stdin), never `pbcopy`, `clip`, `wl-copy` or `xclip`.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import os
import stat
import subprocess
import sys
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import pytest

from harness.shell import clipboard
from harness.shell.clipboard import (
    FILE_MAX_CHARS,
    TOOLS,
    Clipboard,
    Search,
    Tool,
    deliver,
    locate,
    save_copy,
    search_at_start,
    to_clipboard,
    tool_env,
)

TEXT = "línea uno\nlínea dos ✓"
PROBE = "AIH_SYNTHETIC_PROBE"  # an environment variable that must never reach a tool
BY_NAME = {tool.name: tool for tool in TOOLS}


class FakeRun:
    """A stand-in for the whole runner: which tools it finds and what each run returns. It
    gets a table entry and the text, never a program (review of #71 at 768af4e, item 1)."""

    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, bytes, Search, tuple[Path, ...]]] = []

    def run(self, tool: Tool, data: bytes, search: Search,
            refused: tuple[Path, ...]) -> int | None:
        if tool.name not in self.outcomes:
            return None  # not found
        self.calls.append((tool.name, data, search, refused))
        outcome = self.outcomes[tool.name]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome  # type: ignore[return-value]

    def board(self) -> Clipboard:
        return Clipboard(search=Search(env={"PATH": "/usr/bin"}), run=self.run)


# -- the order, the encodings, the reasons -----------------------------------------------------


def test_the_first_tool_found_takes_the_text():
    tools = FakeRun({"pbcopy": 0, "clip": 0})
    assert to_clipboard(TEXT, tools.board(), refused=(Path("/w"),)) is None
    [(name, data, _, refused)] = tools.calls
    assert name == "pbcopy" and data == TEXT.encode("utf-8") and refused == (Path("/w"),)


def test_pbcopy_gets_a_utf8_locale():
    env = tool_env(BY_NAME["pbcopy"], Search(env={"PATH": "/usr/bin", "LANG": "C"}))
    assert env == {"PATH": "/usr/bin", "LANG": "C", "LC_CTYPE": "UTF-8"}
    assert "LC_CTYPE" not in tool_env(BY_NAME["xclip"], Search(env={"PATH": "/usr/bin"}))


def test_clip_takes_utf16_with_its_mark():
    tools = FakeRun({"clip": 0})
    assert to_clipboard(TEXT, tools.board()) is None
    [(_, data, _, _)] = tools.calls
    assert data.startswith((b"\xff\xfe", b"\xfe\xff")) and data.decode("utf-16") == TEXT


def test_xclip_is_told_the_clipboard_selection():
    assert BY_NAME["xclip"].args == ("-selection", "clipboard")


def test_a_tool_that_fails_or_hangs_gives_way_to_the_next():
    tools = FakeRun({"pbcopy": 1, "clip": subprocess.TimeoutExpired("clip", 3),
                     "wl-copy": OSError(2, "No such file or directory"), "xclip": 0})
    assert to_clipboard(TEXT, tools.board()) is None
    assert [call[0] for call in tools.calls] == ["pbcopy", "clip", "wl-copy", "xclip"]


def test_no_tool_that_works_says_why():
    reason = to_clipboard(TEXT, FakeRun({"pbcopy": 1,
                                         "clip": subprocess.TimeoutExpired("clip", 3)}).board())
    assert reason is not None
    assert "pbcopy ended with 1" in reason and "clip took more than" in reason
    none = to_clipboard(TEXT, FakeRun({}).board())
    assert none is not None and "no clipboard tool" in none


def _usr_bin(root: PurePath) -> PurePath:
    """`usr/bin` under the root `root` names, with its drive where the platform has one."""
    return root / "usr" / "bin"


@pytest.mark.parametrize("flavour, root", [(PurePosixPath, "/"), (PureWindowsPath, "C:\\")])
def test_the_entry_of_the_whitelist_test_is_absolute_on_each_platform(flavour, root):
    """Windows run 15: `\\usr\\bin` has no drive, so it is not absolute on Windows and the
    search dropped it (`'' == '\\usr\\bin'`). The test's entry is built from the root of the
    current folder of the running platform (its drive included), absolute on both."""
    assert not PureWindowsPath("\\usr\\bin").is_absolute()  # what the test used to write
    assert _usr_bin(flavour(root)).is_absolute()


def test_the_environment_passed_is_the_whitelist_frozen_at_start():
    absolute = str(_usr_bin(Path(Path.cwd().anchor)))
    assert Path(absolute).is_absolute()
    environ = {"PATH": f"{absolute}{os.pathsep}.{os.pathsep}{os.pathsep}rel",
               "LANG": "es_ES.UTF-8", "HOME": "/home/x", "DISPLAY": ":0", PROBE: "abc",
               "HARNESS_DATA_DIR": "/d", "PYTHONPATH": "/p"}
    search = search_at_start(environ, cwd=Path.cwd())
    assert PROBE not in search.env and "HARNESS_DATA_DIR" not in search.env
    assert "PYTHONPATH" not in search.env
    assert search.env["PATH"] == absolute  # only the absolute entries
    assert search.env["LANG"] == "es_ES.UTF-8" and search.env["DISPLAY"] == ":0"
    env = tool_env(BY_NAME["pbcopy"], search)
    assert PROBE not in env and env["LC_CTYPE"] == "UTF-8"


# -- where a program may come from ----------------------------------------------------------------


def _program(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_a_tool_in_the_current_folder_is_never_found(tmp_path, monkeypatch):
    work = tmp_path / "repo"
    _program(work, "wl-copy")
    monkeypatch.chdir(work)
    for path in (".", "", "repo", f".{os.pathsep}{os.pathsep}"):
        search = search_at_start({"PATH": path}, cwd=work)
        assert locate(BY_NAME["wl-copy"], search) is None, path


def test_a_tool_inside_the_launch_or_work_folder_is_refused(tmp_path):
    work = tmp_path / "repo"
    bin_inside = work / "tools"
    _program(bin_inside, "wl-copy")
    search = search_at_start({"PATH": str(bin_inside)}, cwd=work)
    assert locate(BY_NAME["wl-copy"], search) is None  # under the launch folder
    elsewhere = search_at_start({"PATH": str(bin_inside)}, cwd=tmp_path / "other")
    assert locate(BY_NAME["wl-copy"], elsewhere) == bin_inside / "wl-copy"  # control
    assert locate(BY_NAME["wl-copy"], elsewhere, refused=(work,)) is None  # the work folder


def test_a_batch_file_is_never_a_tool(tmp_path):
    folder = tmp_path / "bin"
    _program(folder, "wl-copy.cmd")
    _program(folder, "xclip.bat")
    search = search_at_start({"PATH": str(folder), "PATHEXT": ".COM;.EXE;.BAT;.CMD"},
                             cwd=tmp_path / "w")
    assert locate(BY_NAME["wl-copy"], search) is None
    assert locate(BY_NAME["xclip"], search) is None


def test_pbcopy_and_clip_come_only_from_their_system_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(clipboard, "SYSTEM_ROOT_DIR", None)  # its own planted SYSTEMROOT
    folder = tmp_path / "bin"
    _program(folder, "pbcopy")
    _program(folder, "clip")
    _program(folder, "clip.exe")
    search = search_at_start({"PATH": str(folder), "SYSTEMROOT": str(tmp_path / "win")},
                             cwd=tmp_path / "w")
    # the one on the PATH never: only /usr/bin's, where this system has it
    assert locate(BY_NAME["pbcopy"], search) in (None, Path("/usr/bin/pbcopy"))
    assert locate(BY_NAME["clip"], search) is None  # on the PATH, not in System32
    system32 = tmp_path / "win" / "System32"
    _program(system32, "clip.exe")
    assert locate(BY_NAME["clip"], search) == system32 / "clip.exe"
    relative = search_at_start({"SYSTEMROOT": "win"}, cwd=tmp_path / "w")
    assert locate(BY_NAME["clip"], relative) is None  # a relative SYSTEMROOT is no folder


def test_the_search_is_frozen_at_start(tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    _program(folder, "xclip")
    search = search_at_start({"PATH": "/nowhere"}, cwd=tmp_path / "w")
    monkeypatch.setenv("PATH", str(folder))
    assert locate(BY_NAME["xclip"], search) is None


def test_a_link_on_the_path_into_the_work_folder_is_refused(tmp_path):
    """The real path is compared too (review of #71 at 768af4e, item 2): a link in an absolute
    PATH folder outside the work folder, pointing to a program planted inside it."""
    work = tmp_path / "repo"
    planted = _program(work / "tools", "xclip")
    on_path = tmp_path / "bin"
    on_path.mkdir()
    try:
        (on_path / "xclip").symlink_to(planted)
    except OSError:
        pytest.skip("this system does not let the test make a link")
    search = search_at_start({"PATH": str(on_path)}, cwd=tmp_path / "elsewhere")
    assert locate(BY_NAME["xclip"], search) == on_path / "xclip"  # control
    assert locate(BY_NAME["xclip"], search, refused=(work,)) is None
    launched_there = search_at_start({"PATH": str(on_path)}, cwd=work)
    assert locate(BY_NAME["xclip"], launched_there) is None
    named_by_a_link = tmp_path / "work-link"
    named_by_a_link.symlink_to(work)  # the work folder given by a link to it
    assert locate(BY_NAME["xclip"], search, refused=(named_by_a_link,)) is None


def test_no_test_reaches_the_system_pbcopy():
    """The suite's guard (conftest `_no_real_clipboard`) reaches every search, a default one
    too: `pbcopy` is looked for in an empty folder of the suite, never /usr/bin."""
    assert Search().usr_bin == clipboard.USR_BIN_DIR != "/usr/bin"
    assert search_at_start().usr_bin == clipboard.USR_BIN_DIR
    assert locate(BY_NAME["pbcopy"], Search()) is None


def _windows_root(tmp_path: Path) -> Path:
    """A Windows-shaped system folder with a `clip.exe` that runs: the real lookup's target,
    simulated on any system."""
    root = tmp_path / "Windows"
    _program(root / "System32", "clip.exe")
    return root


def test_no_test_reaches_the_system_clip_even_with_systemroot_set(tmp_path, monkeypatch):
    """Windows run 15: the guard used to delete SYSTEMROOT. It now points the lookup of
    `clip` at an empty folder of the suite, so a search from the real environment, which on
    Windows holds SYSTEMROOT, never finds the real `clip.exe`; the variable stays set."""
    root = _windows_root(tmp_path)
    monkeypatch.setenv("SYSTEMROOT", str(root))
    assert clipboard.SYSTEM_ROOT_DIR is not None and Path(clipboard.SYSTEM_ROOT_DIR) != root
    # The real environment, as the screen takes it, without PATH: on PATH are `wl-copy` and
    # `xclip`, which this test is not about (second review of #80; the guard covers them).
    search = search_at_start({k: v for k, v in os.environ.items() if k != "PATH"})
    assert search.system_root == clipboard.SYSTEM_ROOT_DIR
    assert locate(BY_NAME["clip"], search) is None
    assert search.env["SYSTEMROOT"] == str(root)  # still handed to a tool it might start
    seen: list[str] = []
    board = Clipboard(search=search, run=lambda tool, data, s, refused: (
        seen.append(tool.name), clipboard._run(tool, data, s, refused))[1])
    assert to_clipboard("x", board) is not None and "clip" in seen  # tried, found nothing
    # control: without the guard the same search finds the planted `clip.exe`
    monkeypatch.setattr(clipboard, "SYSTEM_ROOT_DIR", None)
    assert locate(BY_NAME["clip"], search_at_start({"SYSTEMROOT": str(root)})) == \
        root / "System32" / "clip.exe"


def _search_finding(tool: Tool, folder: Path) -> tuple[Search, Path]:
    """A search that finds `tool` as a program planted in `folder`, whatever its kind; the
    program's path. A kind the table gains later fails here until the guard's test knows it."""
    if tool.where == clipboard.USR_BIN:
        program, search = folder / tool.name, Search(usr_bin=str(folder))
    elif tool.where == clipboard.SYSTEM32:
        program, search = folder / "System32" / f"{tool.name}.exe", Search(system_root=str(folder))
    elif tool.where == clipboard.ON_PATH:
        program, search = folder / tool.name, Search(entries=(str(folder),))
    else:
        raise AssertionError(f"a kind of tool the guard's test does not know: {tool.where}")
    return search, program


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.name)
def test_no_test_can_start_any_tool_of_the_table_outside_its_own_folders(tool, tmp_path,
                                                                        _no_real_clipboard):
    """Second review of #80: the suite's guard covers every tool of the table, not one by
    one: each, found where a system would have it (a folder outside the suite's own temporary
    folders, standing in for /usr/bin, System32 or a PATH entry), is never started, by the
    runner or by `to_clipboard`, and the test that tried fails. The control: the lookup does
    find it (the runner tests below start a program planted in the suite's folders)."""
    import tempfile

    with tempfile.TemporaryDirectory() as outside:
        folder = Path(outside)
        assert not str(Path(os.path.realpath(folder))).startswith(str(_no_real_clipboard.allowed))
        search, program = _search_finding(tool, folder)
        marker = folder / "ran"
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text(f"#!{sys.executable}\nopen({str(marker)!r}, 'w').write('ran')\n",
                           encoding="utf-8")
        program.chmod(0o755)
        assert locate(tool, search) == program  # the control: it is found
        with pytest.raises(AssertionError, match="real clipboard tool"):
            clipboard._run(tool, b"x", search, ())
        with pytest.raises(AssertionError, match="real clipboard tool"):
            to_clipboard("x", Clipboard(search=search))
        assert not marker.exists()
        assert _no_real_clipboard.reached == [str(program)] * 2
        _no_real_clipboard.reached.clear()  # this test's own attempts, not a failure


INNER = """
import os, subprocess, sys

def test_inner():
    expected = os.environ["AIH_EXPECTED_SYSTEMROOT"]
    assert expected and os.environ.get("SYSTEMROOT") == expected
    done = subprocess.run([sys.executable, "-c",
                           "import os; print(os.environ.get('SYSTEMROOT', 'MISSING'))"],
                          capture_output=True, text=True, check=True)
    assert done.stdout.strip() == expected
"""


def test_the_guard_leaves_systemroot_for_the_children(tmp_path):
    """Windows run 15: the guard deleted SYSTEMROOT, and on Windows every child started from
    `os.environ` died (WinError 10106; Node's `entropy source strength too weak`). A pytest of
    its own, with SYSTEMROOT set from its start as on Windows and this suite's conftest (so
    the autouse guard runs), checks that a test and a child it starts still see it.

    Where the system has SYSTEMROOT (Windows), its real value is kept: a made-up one makes
    the inner pytest's own children fail to start (WinError 10106, run 15 again). Elsewhere
    a synthetic value stands in for it."""
    from tests.conftest import REPO_ROOT

    test = tmp_path / "test_inner_systemroot.py"
    test.write_text(INNER, encoding="utf-8", newline="\n")
    env = {"SYSTEMROOT": "C:\\Windows-synthetic", **os.environ}
    env["AIH_EXPECTED_SYSTEMROOT"] = env["SYSTEMROOT"]
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "-p", "tests.conftest", "--rootdir", str(tmp_path), str(test)],
                          cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "1 passed" in done.stdout


# -- the runner, with the test's own program -------------------------------------------------------
#
# `_run` takes a table entry, never a program: it finds the program itself with `locate`
# (review of #71 at 768af4e, item 1). These tests plant the test's own program under the
# name `xclip` in a folder of a frozen search: a script whose first line is this Python,
# which POSIX starts by that line. Windows does not, so they run on POSIX only.

posix_only = pytest.mark.skipif(os.name != "posix" or " " in sys.executable,
                                reason="needs a script started by its #! line")


def _plant(folder: Path, out: Path, body: str = "") -> Path:
    """`folder/xclip`: writes its argv, environment and standard input to `out`, prints to
    its own stdout and stderr (which must go nowhere), then runs `body`."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "xclip"
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        f"open({str(out)!r}, 'w').write(json.dumps({{'argv': sys.argv[1:], "
        "'env': dict(os.environ), 'stdin': data}))\n"
        "print('to stdout'); print('to stderr', file=sys.stderr)\n" + body,
        encoding="utf-8")
    path.chmod(0o755)
    return path


@posix_only
def test_the_runner_starts_the_tool_alone_with_the_text_on_stdin(tmp_path, capfd):
    out = tmp_path / "seen.json"
    _plant(tmp_path / "bin", out)
    search = search_at_start({**os.environ, "PATH": str(tmp_path / "bin"), PROBE: "abc"},
                             cwd=tmp_path / "w")
    assert clipboard._run(BY_NAME["xclip"], TEXT.encode("utf-8"), search, ()) == 0
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["argv"] == ["-selection", "clipboard"]  # its fixed words, no word of the text
    assert seen["stdin"] == TEXT
    assert PROBE not in seen["env"] and seen["env"]["PATH"] == str(tmp_path / "bin")
    captured = capfd.readouterr()
    assert "to stdout" not in captured.out and "to stderr" not in captured.err


@posix_only
def test_the_runner_keeps_its_timeout(tmp_path, monkeypatch):
    _plant(tmp_path / "bin", tmp_path / "seen.json", "import time\ntime.sleep(30)\n")
    monkeypatch.setattr(clipboard, "TIMEOUT_S", 0.5)
    search = search_at_start({"PATH": str(tmp_path / "bin")}, cwd=tmp_path / "w")
    with pytest.raises(subprocess.TimeoutExpired):
        clipboard._run(BY_NAME["xclip"], b"x", search, ())


@posix_only
def test_the_runner_never_starts_a_planted_tool_in_a_refused_folder(tmp_path):
    out = tmp_path / "seen.json"
    _plant(tmp_path / "repo" / "bin", out)
    search = search_at_start({"PATH": str(tmp_path / "repo" / "bin")}, cwd=tmp_path / "w")
    assert clipboard._run(BY_NAME["xclip"], b"x", search, (tmp_path / "repo",)) is None
    assert not out.exists()


def test_the_runner_takes_no_program_and_only_a_tool_of_the_table(tmp_path):
    """The reviewer's call, `_run(TOOLS[0], Path("/bin/sh"), b"echo ...", {})`, cannot be
    made: `_run` has no program to take. A shell planted in the search runs under no name."""
    assert "program" not in inspect.signature(clipboard._run).parameters
    with pytest.raises(TypeError):
        clipboard._run(TOOLS[0], Path("/bin/sh"), b"echo x", {})  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        clipboard._run(Tool("sh", ("-c", "x")), b"", Search(), ())
    shells = tmp_path / "bin"
    for name in ("sh", "bash", "cmd.exe"):
        _program(shells, name)
    search = Search(entries=(str(shells),), env={"PATH": str(shells)})
    assert [clipboard._run(tool, b"echo x", search, ()) for tool in TOOLS
            if tool.where == clipboard.ON_PATH] == [None, None]


def test_the_board_has_no_way_to_name_a_program():
    """No `find`: the only stand-in is the whole runner, which gets a table entry and the
    text, never a program, and has no way to the real runner but with a table entry."""
    names = {f.name for f in dataclasses.fields(Clipboard)}
    assert names == {"search", "run"}
    assert Clipboard().run is None  # the real runner


# -- the file, and the one line ---------------------------------------------------------------


def test_the_copy_file_is_owner_only_under_the_given_folder(tmp_path):
    folder = tmp_path / "datos" / "copies" / "sesion"
    first, cut = save_copy(TEXT, folder)
    second, _ = save_copy(TEXT, folder)
    assert first != second and first.parent == folder == second.parent and not cut
    assert first.read_bytes() == TEXT.encode("utf-8")
    if os.name == "posix":  # the mode bits mean nothing on Windows (storage/private.py)
        assert stat.S_IMODE(first.stat().st_mode) == 0o600
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_a_linked_copies_folder_is_refused(tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / "datos").mkdir()
    try:
        (tmp_path / "datos" / "copies").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not let the test make a link")
    with pytest.raises(OSError):
        save_copy(TEXT, tmp_path / "datos" / "copies" / "sesion")
    assert list(target.iterdir()) == []
    session = tmp_path / "d2" / "copies"
    session.mkdir(parents=True)
    (session / "sesion").symlink_to(target, target_is_directory=True)
    with pytest.raises(OSError):
        save_copy(TEXT, session / "sesion")
    assert list(target.iterdir()) == []


def test_the_copy_file_is_capped_and_says_so(tmp_path):
    big = "x" * (FILE_MAX_CHARS + 10)
    path, cut = save_copy(big, tmp_path / "c")
    assert cut and len(path.read_text(encoding="utf-8")) == FILE_MAX_CHARS
    said = deliver(big, FakeRun({}).board(), lambda: tmp_path / "d", to_file=True)
    assert f"saved the first {FILE_MAX_CHARS} of {len(big)} chars to " in said


def test_deliver_says_in_one_line_what_happened(tmp_path):
    ok = deliver(TEXT, FakeRun({"pbcopy": 0}).board(), lambda: tmp_path / "c")
    assert ok == f"copy: copied {len(TEXT)} chars to the clipboard"
    assert not (tmp_path / "c").exists()  # nothing written when the clipboard took it

    failed = deliver(TEXT, FakeRun({}).board(), lambda: tmp_path / "c")
    assert failed.startswith("copy: could not reach the clipboard: no clipboard tool")
    assert "\n" not in failed
    [saved] = list((tmp_path / "c").iterdir())
    assert failed.endswith(f"; saved to {saved}")
    assert saved.read_text(encoding="utf-8") == TEXT


def test_deliver_to_a_file_only_when_asked(tmp_path):
    tools = FakeRun({"pbcopy": 0})
    said = deliver(TEXT, tools.board(), lambda: tmp_path / "c", to_file=True)
    [saved] = list((tmp_path / "c").iterdir())
    assert said == f"copy: saved {len(TEXT)} chars to {saved}"
    assert tools.calls == []


def test_deliver_never_raises_when_nothing_works(tmp_path):
    blocker = tmp_path / "c"
    blocker.write_text("not a folder", encoding="utf-8")
    said = deliver(TEXT, FakeRun({}).board(), lambda: blocker / "sesion")
    assert said.startswith("copy: could not reach the clipboard: ")
    assert "could not save it either" in said
    assert deliver(TEXT, FakeRun({}).board(), None).startswith(
        "copy: could not reach the clipboard: ")


def test_nothing_to_copy():
    assert deliver("", FakeRun({"pbcopy": 0}).board(), None) == "copy: nothing shown to copy yet"
