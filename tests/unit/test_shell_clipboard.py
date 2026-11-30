"""Copying what the conversation shows (shell-tui D7, revised): to the system's clipboard by
its own tool, else to an owner-only file under the data directory.

No test reaches a real clipboard tool: `which` and `run` are fakes, and a guard makes any
real `subprocess.run` of this module fail the test.
"""

from __future__ import annotations

import os
import stat
import subprocess

import pytest

from harness.shell import clipboard
from harness.shell.clipboard import Clipboard, deliver, save_copy, to_clipboard

TEXT = "línea uno\nlínea dos ✓"


class FakeTools:
    """Which tools exist and what each run returns (an exit code or an exception)."""

    def __init__(self, present: dict[str, object]) -> None:
        self.present = present
        self.calls: list[tuple[list[str], bytes, float, dict[str, str]]] = []

    def which(self, name: str) -> str | None:
        return f"/fake/bin/{name}" if name in self.present else None

    def run(self, argv: list[str], data: bytes, timeout: float, env: dict[str, str]) -> int:
        self.calls.append((argv, data, timeout, env))
        outcome = self.present[argv[0].rsplit("/", 1)[-1]]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome  # type: ignore[return-value]

    def clipboard(self) -> Clipboard:
        return Clipboard(which=self.which, run=self.run)


@pytest.fixture(autouse=True)
def _no_real_tool(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"a test reached a real program: {args!r}")
    monkeypatch.setattr(clipboard.subprocess, "run", refuse)


def test_the_first_tool_found_takes_the_text_on_stdin_without_a_shell():
    tools = FakeTools({"pbcopy": 0, "clip": 0})
    assert to_clipboard(TEXT, tools.clipboard()) is None
    [(argv, data, timeout, env)] = tools.calls
    assert argv == ["/fake/bin/pbcopy"]
    assert data == TEXT.encode("utf-8")
    assert 0 < timeout <= 5
    assert env.get("LC_CTYPE") == "UTF-8"  # pbcopy reads its bytes by the locale


def test_clip_takes_utf16_with_its_mark():
    tools = FakeTools({"clip": 0})
    assert to_clipboard(TEXT, tools.clipboard()) is None
    [(argv, data, _, _)] = tools.calls
    assert argv == ["/fake/bin/clip"]
    assert data.startswith((b"\xff\xfe", b"\xfe\xff")) and data.decode("utf-16") == TEXT


def test_xclip_is_told_the_clipboard_selection():
    tools = FakeTools({"xclip": 0})
    assert to_clipboard(TEXT, tools.clipboard()) is None
    assert tools.calls[0][0] == ["/fake/bin/xclip", "-selection", "clipboard"]


def test_a_tool_that_fails_or_hangs_gives_way_to_the_next():
    tools = FakeTools({"pbcopy": 1, "clip": subprocess.TimeoutExpired("clip", 3),
                       "wl-copy": OSError(2, "No such file or directory"), "xclip": 0})
    assert to_clipboard(TEXT, tools.clipboard()) is None
    assert [call[0][0].rsplit("/", 1)[-1] for call in tools.calls] == [
        "pbcopy", "clip", "wl-copy", "xclip"]


def test_no_tool_that_works_says_why():
    tools = FakeTools({"pbcopy": 1, "clip": subprocess.TimeoutExpired("clip", 3)})
    reason = to_clipboard(TEXT, tools.clipboard())
    assert reason is not None
    assert "pbcopy ended with 1" in reason and "clip took more than" in reason
    none = to_clipboard(TEXT, FakeTools({}).clipboard())
    assert none is not None and "no clipboard tool" in none


def test_the_copy_file_is_owner_only_under_the_given_folder(tmp_path):
    folder = tmp_path / "datos" / "copies" / "sesion"
    first = save_copy(TEXT, folder)
    second = save_copy(TEXT, folder)
    assert first != second and first.parent == folder == second.parent
    assert first.read_bytes() == TEXT.encode("utf-8")
    if os.name == "posix":  # the mode bits mean nothing on Windows (storage/private.py)
        assert stat.S_IMODE(first.stat().st_mode) == 0o600
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_deliver_says_in_one_line_what_happened(tmp_path):
    ok = deliver(TEXT, FakeTools({"pbcopy": 0}).clipboard(), lambda: tmp_path / "c")
    assert ok == f"copy: copied {len(TEXT)} chars to the clipboard"
    assert not (tmp_path / "c").exists()  # nothing written when the clipboard took it

    failed = deliver(TEXT, FakeTools({}).clipboard(), lambda: tmp_path / "c")
    assert failed.startswith("copy: could not reach the clipboard: no clipboard tool")
    assert "\n" not in failed
    [saved] = list((tmp_path / "c").iterdir())
    assert failed.endswith(f"; saved to {saved}")
    assert saved.read_text(encoding="utf-8") == TEXT


def test_deliver_to_a_file_only_when_asked(tmp_path):
    tools = FakeTools({"pbcopy": 0})
    said = deliver(TEXT, tools.clipboard(), lambda: tmp_path / "c", to_file=True)
    [saved] = list((tmp_path / "c").iterdir())
    assert said == f"copy: saved {len(TEXT)} chars to {saved}"
    assert tools.calls == []


def test_deliver_never_raises_when_nothing_works(tmp_path):
    blocker = tmp_path / "c"
    blocker.write_text("not a folder", encoding="utf-8")
    said = deliver(TEXT, FakeTools({}).clipboard(), lambda: blocker / "sesion")
    assert said.startswith("copy: could not reach the clipboard: ")
    assert "could not save it either" in said
    assert deliver(TEXT, FakeTools({}).clipboard(), None).startswith(
        "copy: could not reach the clipboard: ")


def test_nothing_to_copy():
    assert deliver("", FakeTools({"pbcopy": 0}).clipboard(), None) == \
        "copy: nothing shown to copy yet"
