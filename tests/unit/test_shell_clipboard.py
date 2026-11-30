"""Copying what the conversation shows (shell-tui D7, revised): to the system's clipboard by
its own tool, else to an owner-only file under the data directory.

No test reaches a real clipboard tool. The lookup is tested on a temporary folder of fake
programs; the runner is tested with the test's own program (this Python reading a script on
its stdin), never `pbcopy`, `clip`, `wl-copy` or `xclip`.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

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
)

TEXT = "línea uno\nlínea dos ✓"
PROBE = "AIH_SYNTHETIC_PROBE"  # an environment variable that must never reach a tool
BY_NAME = {tool.name: tool for tool in TOOLS}


class FakeRun:
    """Which tools are found (their path) and what each run returns."""

    def __init__(self, outcomes: dict[str, object]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, Path, bytes, dict[str, str]]] = []

    def locate(self, tool: Tool) -> Path | None:
        return Path(f"/fake/bin/{tool.name}") if tool.name in self.outcomes else None

    def run(self, tool: Tool, program: Path, data: bytes, env: dict[str, str]) -> int:
        self.calls.append((tool.name, program, data, env))
        outcome = self.outcomes[tool.name]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome  # type: ignore[return-value]

    def board(self, env: dict[str, str] | None = None) -> Clipboard:
        return Clipboard(search=Search(env=env or {"PATH": "/usr/bin"}),
                         find=self.locate, run=self.run)


# -- the order, the encodings, the reasons -----------------------------------------------------


def test_the_first_tool_found_takes_the_text():
    tools = FakeRun({"pbcopy": 0, "clip": 0})
    assert to_clipboard(TEXT, tools.board()) is None
    [(name, program, data, env)] = tools.calls
    assert (name, program) == ("pbcopy", Path("/fake/bin/pbcopy"))
    assert data == TEXT.encode("utf-8")
    assert env.get("LC_CTYPE") == "UTF-8"  # pbcopy reads its bytes by the locale


def test_clip_takes_utf16_with_its_mark():
    tools = FakeRun({"clip": 0})
    assert to_clipboard(TEXT, tools.board()) is None
    [(_, _, data, _)] = tools.calls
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


def test_the_environment_passed_is_the_whitelist_frozen_at_start():
    environ = {"PATH": f"{os.sep}usr{os.sep}bin{os.pathsep}.{os.pathsep}{os.pathsep}rel",
               "LANG": "es_ES.UTF-8", "HOME": "/home/x", "DISPLAY": ":0", PROBE: "abc",
               "HARNESS_DATA_DIR": "/d", "PYTHONPATH": "/p"}
    search = search_at_start(environ, cwd=Path.cwd())
    assert PROBE not in search.env and "HARNESS_DATA_DIR" not in search.env
    assert "PYTHONPATH" not in search.env
    assert search.env["PATH"] == f"{os.sep}usr{os.sep}bin"  # only the absolute entries
    assert search.env["LANG"] == "es_ES.UTF-8" and search.env["DISPLAY"] == ":0"
    tools = FakeRun({"pbcopy": 0})
    to_clipboard(TEXT, Clipboard(search=search, find=tools.locate, run=tools.run))
    [(_, _, _, env)] = tools.calls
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


def test_pbcopy_and_clip_come_only_from_their_system_folder(tmp_path):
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


# -- the runner, with the test's own program -------------------------------------------------------


def _script(out: Path) -> bytes:
    """A script for `python` read on its stdin: it writes its argv and environment to `out`
    and prints to its own stdout and stderr (which must go nowhere)."""
    return (f"import json, os, sys\n"
            f"open({str(out)!r}, 'w').write(json.dumps({{'argv': sys.argv, "
            f"'env': dict(os.environ)}}))\n"
            f"print('to stdout'); print('to stderr', file=sys.stderr)\n").encode("utf-8")


def test_the_runner_starts_the_program_alone_with_the_text_on_stdin(tmp_path, capfd):
    out = tmp_path / "seen.json"
    env = {**search_at_start({**os.environ, PROBE: "abc"}, cwd=tmp_path / "w").env}
    code = clipboard._run(BY_NAME["pbcopy"], Path(sys.executable), _script(out),
                          {**env, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")})
    assert code == 0
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["argv"] == [""]  # the program alone: no word of the text in argv
    assert PROBE not in seen["env"] and seen["env"].get("PATH") == env["PATH"]
    captured = capfd.readouterr()
    assert "to stdout" not in captured.out and "to stderr" not in captured.err


def test_the_runner_keeps_its_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(clipboard, "TIMEOUT_S", 0.5)
    with pytest.raises(subprocess.TimeoutExpired):
        clipboard._run(BY_NAME["pbcopy"], Path(sys.executable),
                       b"import time\ntime.sleep(30)\n", dict(os.environ))


def test_the_runner_takes_only_a_tool_of_the_table(tmp_path):
    with pytest.raises(ValueError):
        clipboard._run(Tool("sh", ("-c", "x")), Path(sys.executable), b"", {})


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


def test_the_default_board_uses_the_frozen_lookup_and_the_private_runner():
    board = Clipboard()
    assert board.find is None and board.run is clipboard._run  # locate() over board.search
