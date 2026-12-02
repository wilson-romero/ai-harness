"""`glob` and `grep` over the work folder (workspace-search): patterns, rules, bounds, order.

The oracles: the rows and counts `harness.workspace.search` returns, and the text the server
builds from them. The folder is the synthetic fixture of `tests/fixtures/workspace/`, built in
`tmp_path`; nothing real is read.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from harness.workspace import matcher, search
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.search import compile_glob, glob_files, glob_match, grep_files
from harness.workspace.server import run_tool
from harness.workspace.tools import read_file
from tests.workspace_support import built, root  # noqa: F401 - fixtures

REPO = Path(__file__).resolve().parents[2]


def refused(call) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call()
    return caught.value.code


# -- the glob pattern --------------------------------------------------------------------------


@pytest.mark.parametrize("pattern, path, matches", [
    ("*.py", "src/app.py", True),          # no slash: the name, at any depth
    ("*.py", "app.py", True),
    ("*.py", "src/app.pyc", False),
    ("app.?y", "src/app.py", True),
    ("src/*.py", "src/app.py", True),
    ("src/*.py", "src/sub/app.py", False),  # * never crosses a /
    ("src/**/*.py", "src/app.py", True),    # ** is zero or more folders
    ("src/**/*.py", "src/a/b/app.py", True),
    ("**/guide.md", "docs/guide.md", True),
    ("**", "a/b/c", True),
    ("docs/*", "docs/guide.md", True),
    ("*.PY", "src/app.py", False),          # case-sensitive
    ("*a*a*a*a*a*a*a*b", "a" * 200, False),  # no backtracking blow-up
])
def test_the_glob_pattern(pattern, path, matches):
    assert glob_match(compile_glob(pattern), tuple(path.split("/"))) is matches


@pytest.mark.parametrize("pattern", ["", "/etc/*", "../*", "a/../b", "./a", "a//b", "a/",
                                     "a/**b", "**x/a", "a\\b", "C:*"])
def test_a_glob_pattern_outside_the_grammar_is_pattern_invalid(pattern):
    assert refused(lambda: compile_glob(pattern)) == "pattern_invalid"


@pytest.mark.serial
def test_glob_matching_takes_linear_time_on_a_hostile_pattern():
    started = time.monotonic()
    assert not glob_match(compile_glob("*a*a*a*a*a*a*a*a*a*a*a*a*a*a*b"), ("a" * 255,))
    assert time.monotonic() - started < 0.5


# -- glob ---------------------------------------------------------------------------------------


def test_a_pattern_without_a_slash_matches_at_any_depth(root):
    found = glob_files(root, "*.py")
    # Listed by name only: settings.py is never opened by glob (grep skips it, read refuses
    # it); the link src/escape.py is not listed.
    assert found.rows == ("config/settings.py", "src/app.py", "src/util.py")
    assert found.total == 3 and found.stopped is None


def test_two_stars_cross_folders(root):
    assert glob_files(root, "docs/**/*.md").rows == ("docs/guide.md",)
    assert glob_files(root, "**/*.yml").rows == (".github/workflows/ci.yml",)


def test_glob_is_relative_to_path_and_answers_relative_to_the_folder(root):
    assert glob_files(root, "*.py", "src").rows == ("src/app.py", "src/util.py")
    assert glob_files(root, "app.py", "src").rows == ("src/app.py",)


def test_glob_never_lists_a_denied_name(root):
    found = glob_files(root, "*")
    names = set(found.rows)
    assert ".env" not in names and "deploy.pem" not in names
    assert not any(row.startswith(".git/") for row in found.rows)
    assert ".env.example" in names and ".github/workflows/ci.yml" in names
    assert found.skipped["denied_name"] == 2 and found.skipped["denied_component"] == 1


def test_glob_takes_a_folder(root):
    assert refused(lambda: glob_files(root, "*", "src/app.py")) == "not_a_directory"


def test_a_glob_pattern_outside_the_folder_walks_nothing(root, monkeypatch):
    walked = []
    monkeypatch.setattr(search, "_listed", lambda folder, checked: walked.append(folder) or [])
    assert refused(lambda: glob_files(root, "../*")) == "pattern_invalid"
    assert walked == []


# -- grep ---------------------------------------------------------------------------------------


def test_a_match_is_quoted_with_its_path_and_read_s_line_number(root):
    found = grep_files(root, "def greet")
    assert found.rows == ("src/app.py:4: def greet(name: str) -> str:",)
    shown = read_file(root, "src/app.py", 4, 1).rows[0]
    assert shown.endswith("def greet(name: str) -> str:") and shown.lstrip().startswith("4")


def test_the_glob_argument_filters_the_files(root):
    found = grep_files(root, "demo", glob="*.md")
    assert found.rows and all(row.split(":", 1)[0].endswith(".md") for row in found.rows)
    assert found.rows[0] == "README.md:1: # demo-alpha (synthetic work folder)"


def test_grep_takes_one_file_as_its_path(root):
    assert grep_files(root, "return", "src/util.py").rows == ("src/util.py:2:     return a + b",)


def test_a_pattern_that_does_not_compile_opens_nothing(root, monkeypatch):
    monkeypatch.setattr(search, "_listed", lambda folder, checked: pytest.fail("walked"))
    assert refused(lambda: grep_files(root, "def (")) == "pattern_invalid"
    assert refused(lambda: grep_files(root, "x", glob="../*")) == "pattern_invalid"


def test_a_file_with_a_credential_is_skipped_and_counted(root):
    found = grep_files(root, "AWS_KEY")
    assert found.rows == () and found.total == 0
    assert found.skipped["credential_in_file"] == 1


def test_files_read_refuses_are_skipped_never_quoted(root):
    found = grep_files(root, ".")
    quoted = {row.split(":", 1)[0] for row in found.rows}
    assert not quoted & {"image.bin", "latin1.txt", "big.txt", "config/settings.py", ".env",
                         "deploy.pem", ".git/config", "notes.txt", "notes-again.txt"}
    assert found.skipped["binary"] == 2  # image.bin (NUL) and latin1.txt (not UTF-8)
    assert found.skipped["too_large"] == 1


def test_a_hostile_line_is_made_visible(root):
    found = grep_files(root, "fake red", "hostile.txt")
    assert len(found.rows) == 1 and "<U+001B>" in found.rows[0] and "\x1b" not in found.rows[0]


def test_crlf_files_are_matched_on_their_lf_view(root):
    assert grep_files(root, "^two$", "crlf.txt").rows == ("crlf.txt:2: two",)


# -- bounds, order ------------------------------------------------------------------------------


def test_the_bounds_are_the_design_s(root):
    """The literal table of design D5: a bound multiplied by ten fails here."""
    assert (search.SEARCH_MAX_ENTRIES, search.SEARCH_MAX_DEPTH, search.GLOB_MAX_RESULTS,
            search.GREP_MAX_FILES, search.GREP_MAX_BYTES, search.GREP_MAX_MATCHES,
            search.GREP_LINE_MAX_CHARS, search.SEARCH_MAX_OUTPUT_BYTES, search.SEARCH_SECONDS,
            matcher.PATTERN_FILE_SECONDS, search.PATTERN_MAX_CHARS) == (
        5000, 32, 200, 2000, 8 * 1024 * 1024, 100, 300, 16 * 1024, 5.0, 1.0, 64)


def test_more_files_than_the_bound_says_how_many_more(root):
    many = root.path / "many"
    many.mkdir()
    for n in range(250):
        (many / f"f{n:03d}.txt").write_text("x\n", encoding="utf-8")
    found = glob_files(root, "*.txt", "many")
    assert len(found.rows) == 200 and found.total == 250
    text = run_tool(root, "glob", {"pattern": "*.txt", "path": "many"}).text
    assert "[truncated: 50 more not shown; narrow the pattern or the path]" in text


def test_more_matches_than_the_bound_says_how_many_more(root):
    (root.path / "hits.txt").write_text("hit\n" * 150, encoding="utf-8")
    found = grep_files(root, "hit", "hits.txt")
    assert len(found.rows) == 100 and found.total == 150
    text = run_tool(root, "grep", {"pattern": "hit", "path": "hits.txt"}).text
    assert "[truncated: 50 more not shown; narrow the pattern or the path]" in text


def test_a_long_line_is_cut_with_its_marker(root):
    (root.path / "wide.txt").write_text("k" * 1000 + "\n", encoding="utf-8")
    (row,) = grep_files(root, "k", "wide.txt").rows
    assert row == "wide.txt:1: " + "k" * 300 + " … [line cut at 300 characters]"


def test_the_walk_stops_at_its_bound_and_says_so(root, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_MAX_ENTRIES", 10)
    found = glob_files(root, "*")
    assert found.stopped == "entries"
    text = run_tool(root, "glob", {"pattern": "*"}).text
    assert "[stopped: 10 entries walked; there may be more; search a subfolder with path]" \
        in text


@pytest.mark.parametrize("nested, found", [(32, True), (33, False)])
def test_the_walk_enters_thirty_two_nested_folders(root, nested, found):
    # D4: "32 folders" deep below the start (review of #55, finding 5).
    deep = root.path.joinpath(*["d"] * nested)
    deep.mkdir(parents=True)
    (deep / "bottom.txt").write_text("greet\n", encoding="utf-8")
    listed = glob_files(root, "bottom.txt")
    assert (listed.rows == ("/".join(["d"] * nested + ["bottom.txt"]),)) is found
    assert listed.skipped.get("too_deep") == (None if found else 1)


def test_grep_stops_at_its_file_and_byte_bounds(root, monkeypatch):
    monkeypatch.setattr(search, "GREP_MAX_FILES", 2)
    assert grep_files(root, "zzz").stopped == "files"
    monkeypatch.setattr(search, "GREP_MAX_FILES", 2000)
    monkeypatch.setattr(search, "GREP_MAX_BYTES", 100)
    assert grep_files(root, "zzz").stopped == "bytes"


def test_the_call_stops_at_its_time_bound(root, monkeypatch):
    ticks = iter(range(0, 1000, 3))
    monkeypatch.setattr(search, "clock", lambda: float(next(ticks)))
    found = glob_files(root, "*")
    assert found.stopped == "time"
    assert "[stopped: 5 s; there may be more; narrow the pattern or the path]" in \
        search.notes(found, "glob")


def test_the_output_is_cut_at_sixteen_kib(root):
    (root.path / "fat.txt").write_text(("y" * 290 + "\n") * 90, encoding="utf-8")
    text = run_tool(root, "grep", {"pattern": "y", "path": "fat.txt"}).text
    assert len(text.encode("utf-8")) <= search.SEARCH_MAX_OUTPUT_BYTES + 1024
    assert "[output cut at 16384 bytes;" in text and "more not shown" in text


def test_two_calls_answer_the_same_bytes(root):
    first = run_tool(root, "grep", {"pattern": "e"}).text
    assert first == run_tool(root, "grep", {"pattern": "e"}).text
    assert run_tool(root, "glob", {"pattern": "*"}).text == run_tool(
        root, "glob", {"pattern": "*"}).text


def test_the_harness_lines_name_counts_never_file_text(root):
    text = run_tool(root, "grep", {"pattern": "greet"}).text
    head, *rest = text.split("\n")
    assert head.startswith("grep: 2 matches in 1 file of ") and "skipped:" in head
    assert all(line.startswith("| ") or line.startswith("[") for line in rest)


# -- a slow pattern (design D1) ----------------------------------------------------------------


@pytest.fixture
def started(monkeypatch):
    processes = []
    monkeypatch.setattr(matcher, "on_start", processes.append)
    yield processes
    for process in processes:  # never left spinning, even when a test fails
        if process.poll() is None:
            process.kill()
            process.wait()


def test_catastrophic_backtracking_is_cut_and_its_process_is_gone(root, started):
    (root.path / "evil.txt").write_text("a" * 40 + "!\n", encoding="utf-8")
    began = time.monotonic()
    assert refused(lambda: grep_files(root, "(a+)+$", "evil.txt")) == "pattern_too_slow"
    assert time.monotonic() - began < 3
    assert len(started) == 1 and started[0].poll() is not None


def test_a_slow_pattern_without_groups_is_cut_too(root, started):
    (root.path / "evil.txt").write_text("a" * 200 + "!\n", encoding="utf-8")
    assert refused(lambda: grep_files(root, r"\w*\w*\w*\w*\w*\w*b", "evil.txt")) == \
        "pattern_too_slow"
    assert started[0].poll() is not None


def test_the_session_keeps_answering_while_a_pattern_is_slow(root):
    (root.path / "evil.txt").write_text("a" * 40 + "!\n", encoding="utf-8")
    worker = threading.Thread(target=lambda: refused(
        lambda: grep_files(root, "(a+)+$", "evil.txt")))
    worker.start()
    time.sleep(0.2)  # the worker is inside the slow search by now
    began = time.monotonic()
    time.sleep(0.05)
    assert time.monotonic() - began < 0.5  # the GIL is free: the regex is elsewhere
    worker.join()


def test_a_matcher_that_cannot_start_is_search_failed(root, monkeypatch):
    monkeypatch.setattr(matcher, "PYTHON", str(root.path / "no-such-python"))
    assert refused(lambda: grep_files(root, "greet")) == "search_failed"


def test_a_matcher_that_dies_is_search_failed(root, monkeypatch, started):
    monkeypatch.setattr(matcher, "SOURCE", "import sys; sys.exit(3)")
    assert refused(lambda: grep_files(root, "greet")) == "search_failed"
    assert started[0].poll() is not None


def test_a_matcher_that_dies_while_searching_is_never_read_as_no_match(root, monkeypatch,
                                                                         started):
    monkeypatch.setattr(matcher, "SOURCE", (
        "import sys\nsys.stdin.buffer.readline()\n"
        "sys.stdout.buffer.write(b'{\"ready\": true}\\n')\nsys.stdout.buffer.flush()\n"
        "sys.stdin.buffer.readline()\nsys.exit(3)\n"))
    # One file: its answer is the end of the stream, which must never read as "no match".
    assert refused(lambda: grep_files(root, "greet", "src/app.py")) == "search_failed"
    assert started[0].poll() is not None


def test_no_matcher_starts_when_no_file_is_searched(root, started):
    assert grep_files(root, "x", glob="*.nothing").rows == ()
    assert started == []


def test_the_matcher_only_ever_answers_line_numbers(root):
    with matcher.Matcher("greet", deadline=time.monotonic() + 5) as running:
        assert running.match(["a", "greet x", "b", "greet"]) == [1, 3]


def test_a_slow_pattern_is_cut_at_what_is_left_of_the_call(root, monkeypatch, started):
    # The call's own time is shorter than a file's: the matcher must be given it (finding 4).
    (root.path / "evil.txt").write_text("a" * 40 + "!\n", encoding="utf-8")
    monkeypatch.setattr(search, "SEARCH_SECONDS", 0.6)
    monkeypatch.setattr(matcher, "PATTERN_FILE_SECONDS", 6.0)
    monkeypatch.setattr(matcher, "CHILD_BUSY_SECONDS", 30.0)
    began = time.monotonic()
    found = grep_files(root, "(a+)+$", "evil.txt")
    assert found.stopped == "time" and time.monotonic() - began < 2.5


def test_a_credential_in_the_start_path_is_shown_redacted(root):
    # The only way a credential name reaches a row: the model gave it as the path (finding 4).
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    (root.path / key).mkdir()
    (root.path / key / "inside.txt").write_text("greet\n", encoding="utf-8")
    listed = glob_files(root, "*", key)
    assert listed.rows == ("[REDACTED:aws]/inside.txt",) and listed.redactions == 1
    found = grep_files(root, "greet", key)
    assert found.rows == ("[REDACTED:aws]/inside.txt:1: greet",) and found.redactions == 1


# -- a matcher nobody kills ends by itself (review of #55, finding 1) ----------------------------
# The harness may leave in the middle of a slow search (its last thread is a daemon), or be
# killed. The process's own limits end it then: these tests make the harness wait longer than
# them, so only the process can be what ended it.

EVIL = "a" * 60 + "!"  # `^(a|aa)*$` on it runs for hours


def test_a_matcher_left_searching_ends_itself(monkeypatch, started):
    monkeypatch.setattr(matcher, "PATTERN_FILE_SECONDS", 8.0)
    monkeypatch.setattr(matcher, "CHILD_BUSY_SECONDS", 0.5)
    began = time.monotonic()
    with matcher.Matcher(r"^(a|aa)*$", deadline=began + 20) as running:
        assert refused(lambda: running.match([EVIL])) == "search_failed"  # it died, alone
    assert time.monotonic() - began < 4


def test_a_matcher_out_of_processor_time_ends_itself(monkeypatch, started):
    pytest.importorskip("resource")  # the processor limit exists where `resource` does
    monkeypatch.setattr(matcher, "PATTERN_FILE_SECONDS", 8.0)
    monkeypatch.setattr(matcher, "CHILD_BUSY_SECONDS", 60.0)
    monkeypatch.setattr(matcher, "CHILD_CPU_SECONDS", 1)
    began = time.monotonic()
    with matcher.Matcher(r"^(a|aa)*$", deadline=began + 20) as running:
        assert refused(lambda: running.match([EVIL])) == "search_failed"
    assert time.monotonic() - began < 5


def test_an_idle_matcher_ends_itself_after_its_idle_time(monkeypatch, started):
    monkeypatch.setattr(matcher, "CHILD_IDLE_SECONDS", 0.5)
    with matcher.Matcher("greet", deadline=time.monotonic() + 20):
        assert started[0].wait(timeout=4) != 0  # nobody closed its input


def test_an_idle_matcher_ends_when_its_input_closes(started):
    with matcher.Matcher("greet", deadline=time.monotonic() + 20):
        started[0].stdin.close()  # what a harness that is gone leaves behind
        assert started[0].wait(timeout=2) == 0


def test_leaving_kills_a_matcher_still_searching(monkeypatch, started):
    monkeypatch.setattr(matcher, "PATTERN_FILE_SECONDS", 30.0)
    monkeypatch.setattr(matcher, "CHILD_BUSY_SECONDS", 30.0)
    outcome = []

    def search() -> None:
        with matcher.Matcher(r"^(a|aa)*$", deadline=time.monotonic() + 60) as running:
            outcome.append(refused(lambda: running.match([EVIL])))

    worker = threading.Thread(target=search, daemon=True)
    worker.start()
    time.sleep(0.5)  # inside the slow search by now
    matcher.kill_live()  # what `atexit` calls on the way out
    assert started[0].wait(timeout=3) is not None
    worker.join(timeout=3)
    assert outcome == ["search_failed"]


@pytest.mark.skipif(not hasattr(os, "getuid"),
                    reason="no harmless liveness probe for a process that is not ours")
def test_a_harness_that_exits_mid_search_leaves_no_matcher_behind(tmp_path):
    # The reviewer's repro: the search in a daemon thread, the interpreter leaves after 0.4 s.
    script = tmp_path / "leave.py"
    script.write_text(
        "import threading, time\n"
        "from harness.workspace import matcher\n"
        "pids = []\n"
        "matcher.on_start = lambda process: pids.append(process.pid)\n"
        "matcher.PATTERN_FILE_SECONDS = matcher.CHILD_BUSY_SECONDS = 60.0\n"
        "def search():\n"
        "    with matcher.Matcher(r'^(a|aa)*$', deadline=time.monotonic() + 100) as m:\n"
        f"        m.match([{EVIL!r}])\n"
        "threading.Thread(target=search, daemon=True).start()\n"
        "time.sleep(0.4)\n"
        "print(pids[0], flush=True)\n", encoding="utf-8")
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True,
                          timeout=30, check=True,
                          env={**os.environ, "PYTHONPATH": str(REPO)})
    pid = int(done.stdout)
    gone_by = time.monotonic() + 2
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        if time.monotonic() > gone_by:
            os.kill(pid, signal.SIGKILL)
            pytest.fail("the matcher outlived the harness")
        time.sleep(0.05)


# -- what the matcher sees of the harness's environment (finding 3) ------------------------------


def test_the_matcher_sees_no_variable_of_the_harness(monkeypatch, started):
    monkeypatch.setenv("AI_HARNESS_FAKE_TOKEN", "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8")
    monkeypatch.setattr(matcher, "SOURCE", (  # answers line 0 when it sees the variable
        "import os, sys\nsys.stdin.buffer.readline()\n"
        "sys.stdout.buffer.write(b'{\"ready\": true}\\n')\nsys.stdout.buffer.flush()\n"
        "sys.stdin.buffer.readline()\n"
        "seen = b'[0]' if 'AI_HARNESS_FAKE_TOKEN' in os.environ else b'[]'\n"
        "sys.stdout.buffer.write(b'{\"hits\": ' + seen + b'}\\n')\nsys.stdout.buffer.flush()\n"))
    with matcher.Matcher("x", deadline=time.monotonic() + 5) as running:
        assert running.match(["line"]) == []
    assert set(matcher.child_environment()) <= {"SYSTEMROOT"}
