"""One run from its box to its rows (code-run design D8, D9): nothing runs without a grant of
the exact command shown, answered in time on an interactive terminal; every outcome leaves its
rows, with the argv as a keyed hash; a run cut by a dead process becomes `uncertain`.
Synthetic scripts in `tmp_path`, run with this interpreter, offline."""

from __future__ import annotations

import asyncio
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness.mcp.audit import call_lock
from harness.storage.database import MIGRATIONS_DIR
from harness.workspace import run, run_flow
from harness.workspace.root import check_root
from harness.workspace.server import Folder
from harness.workspace.write_flow import Asker
from tests.plan_support import rows
from tests.shell_support import CODE, ScriptedTerminal
from tests.workspace_support import HOME_ENVIRON, LOOKUP_ENVIRON, run_environ

KEY = b"k" * 32
SESSION = "00000000-0000-4000-8000-000000000002"
PATH = str(Path(sys.executable).parent)
ENVIRON = run_environ(PATH, HOME="/home/demo", GITHUB_TOKEN="ghp_" + "d" * 36)
# Its output as bytes, never `print`: a text stream on Windows writes "\r\n" (one byte more).
MARK = ("import pathlib, sys\npathlib.Path('ran.txt').write_text('yes')\n"
        "sys.stdout.buffer.write(b'ran\\n')\n")


@pytest.fixture
def session(conn):
    conn.execute("INSERT INTO sessions (session_id, name, provider, status, created_at, "
                 "updated_at) VALUES (?, 'demo', 'mock', 'active', 'now', 'now')", (SESSION,))
    conn.commit()
    return SESSION


@pytest.fixture
def work(tmp_path):
    base = tmp_path / "work"
    (base / "src").mkdir(parents=True)
    (base / "mark.py").write_text(MARK, encoding="utf-8")
    return base


@pytest.fixture
def folder(work, tmp_path):
    return Folder(check_root(str(work), data_dir=tmp_path / "data", environ=HOME_ENVIRON))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def asker(answers, *, interactive=True, clock=None, after_show=None):
    terminal = ScriptedTerminal([], list(answers), interactive=interactive)
    shown: list[str] = []

    def show(header, content, details=()):
        text = "\n".join([*header, *content, *details])
        shown.append(text)
        if after_show is not None:
            after_show()
        return text

    return Asker(terminal=terminal, show=show, say=lambda _: None, ttl_s=60,
                 **({"clock": clock} if clock is not None else {})), shown, terminal


def go(conn, data_dir, folder, argv, the_asker, **options):
    request = run_flow.RunRequest(tuple(argv), cwd=options.pop("cwd", None),
                                  timeout_s=options.pop("timeout_s", 10))
    return asyncio.run(run_flow.run_command(
        conn, request, key=KEY, data_dir=data_dir, session_id=SESSION, folder=folder,
        environ=options.pop("environ", ENVIRON), asker=the_asker, **options))


def ran(work: Path) -> bool:
    return (work / "ran.txt").exists()


# -- the box --------------------------------------------------------------------------------------


def test_the_box_shows_the_exact_command_and_says_there_is_no_sandbox(conn, data_dir, session,
                                                                      folder, work):
    the_asker, shown, _ = asker([None])
    outcome = go(conn, data_dir, folder, ["python", "mark.py", "--flag", "x y"], the_asker)
    assert outcome.status == "not_approved" and not ran(work)
    box = shown[0]
    assert box.startswith("Run approval requested")
    assert 'command: python mark.py --flag "x y"' in box
    assert f"program: {Path(PATH, 'python')}" in box
    assert "(found on the PATH of the start)" in box
    assert f"cwd:     . in {work.resolve()}" in box
    # Exactly the names this platform's start environment gives: HOME and PATH, and on
    # Windows PATHEXT (`LOOKUP_ENVIRON`), which the lookup needs (Windows run 14, A).
    copied = " ".join(["HOME", "PATH", *LOOKUP_ENVIRON])
    assert (f"env:      {copied}, and TERM=dumb NO_COLOR=1 GIT_TERMINAL_PROMPT=0 "
            "PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8:backslashreplace; nothing else") in box
    assert "GITHUB_TOKEN" not in box and "ghp_" not in box
    assert ("timeout 10 s, then its process group is ended (a program that leaves the group "
            "is not tracked); stdin closed") in box
    assert "NO sandbox" in box and "your account" in box
    assert "pytest" in box and "approving the command approves that code too" in box
    assert "source:   /run, typed by you" in box
    assert "output:   its output is shown here only, sent nowhere" in box
    assert 'argv[0]  "python"' in box and 'argv[3]  "x y"' in box  # one JSON string each
    assert outcome.code == "undecided"


def test_a_rejected_box_runs_nothing_and_leaves_its_row(conn, data_dir, session, folder, work):
    the_asker, _, _ = asker(["n", "reject"])
    outcome = go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert outcome.status == "not_approved" and outcome.code == "rejected" and not ran(work)
    assert rows(conn, "SELECT state, approval, code FROM workspace_runs") == [
        ("not_approved", "rejected", "ok")]


def test_a_non_interactive_terminal_shows_the_box_and_runs_nothing(conn, data_dir, session,
                                                                   folder, work):
    the_asker, shown, terminal = asker([CODE, CODE], interactive=False)
    outcome = go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert outcome.status == "not_approved" and outcome.code == "undecided" and not ran(work)
    assert "Run approval requested" in terminal.text


def test_a_box_answered_after_it_expired_runs_nothing(conn, data_dir, session, folder, work):
    clock = Clock()

    def later():
        clock.now += timedelta(seconds=61)

    the_asker, _, _ = asker([CODE], clock=clock, after_show=later)
    outcome = go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert outcome.code == "expired" and not ran(work)


def test_a_granted_box_runs_the_command_and_records_no_argument(conn, data_dir, session,
                                                                folder, work):
    the_asker, _, _ = asker([CODE])
    outcome = go(conn, data_dir, folder, ["python", "mark.py", "secret-arg-value"], the_asker)
    assert outcome.status == "completed" and outcome.code == "ok" and ran(work)
    assert outcome.result.exit_code == 0 and "| ran" in outcome.shown.text
    row = conn.execute("SELECT * FROM workspace_runs").fetchone()
    assert row["state"] == "completed" and row["approval"] == "granted"
    assert row["means"] == "code" and row["exit_code"] == 0 and row["stop_reason"] == "exit"
    # The file name as found, the extension included where the lookup added one (Windows:
    # `python.EXE`, as PATHEXT spells it; Windows run 14, B): the product keeps what it ran.
    found = run.find_on_path("python", entries=(PATH,), pathext=ENVIRON.get("PATHEXT", ""))
    assert found is not None and row["program"] == found.name
    assert row["argv_items"] == 3 and row["source"] == "person"
    assert len(row["argv_hmac"]) == 64 and len(row["cwd_hmac"]) == 64
    assert row["tree_ended"] == 1 and row["stdout_bytes"] == 4
    everything = " ".join(str(v) for v in tuple(row)) + " ".join(
        str(v) for v in tuple(conn.execute("SELECT * FROM tool_calls").fetchone()))
    assert "secret-arg-value" not in everything and "mark.py" not in everything
    assert str(work) not in everything
    tool = conn.execute("SELECT server, tool, operation, status, server_stopped FROM "
                        "tool_calls").fetchone()
    assert tuple(tool) == ("workspace", "run", "write", "completed", 1)


def test_a_timeout_is_recorded_as_such(conn, data_dir, session, folder, work):
    (work / "slow.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    the_asker, _, _ = asker([CODE])
    outcome = go(conn, data_dir, folder, ["python", "slow.py"], the_asker, timeout_s=1)
    assert outcome.status == "completed" and outcome.code == "timeout"
    assert rows(conn, "SELECT state, code, stop_reason, exit_code FROM workspace_runs") == [
        ("completed", "timeout", "timeout", None)]
    assert rows(conn, "SELECT status, error_code FROM tool_calls") == [("timeout", "timeout")]


# -- refusals: a closed code, a row, no box -------------------------------------------------------


@pytest.mark.parametrize(("argv", "options", "code"), [
    (["no-such-program-xyz"], {}, "command_not_found"),
    (["python", "x.py", "|", "tee"], {}, "shell_syntax"),
    (["python", "a‮b"], {}, "argv_invalid_character"),
    ([], {}, "argv_empty"),
    (["python"], {"cwd": "../"}, "cwd_outside"),
    (["python"], {"timeout_s": 0}, "timeout_invalid"),
    (["python"], {"busy": True}, "workspace_busy"),
    (["python"], {"plan_mode": True}, "plan_mode"),
])
def test_a_refusal_has_its_code_and_row_and_shows_no_box(conn, data_dir, session, folder, work,
                                                         argv, options, code):
    the_asker, shown, _ = asker([CODE])
    outcome = go(conn, data_dir, folder, argv, the_asker, **options)
    assert outcome.status == "refused" and outcome.code == code and not shown and not ran(work)
    assert rows(conn, "SELECT state, code, approval FROM workspace_runs") == [
        ("refused", code, "not_asked")]


def test_no_work_folder_is_a_refusal(conn, data_dir, session):
    the_asker, shown, _ = asker([CODE])
    outcome = go(conn, data_dir, None, ["python"], the_asker)
    assert outcome.code == "no_workspace" and not shown


def test_a_suspended_folder_is_a_refusal(conn, data_dir, session, folder, work):
    folder.suspended = True
    the_asker, shown, _ = asker([CODE])
    outcome = go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert outcome.code == "workspace_changed" and not shown and not ran(work)


def test_another_run_in_course_is_a_refusal(conn, data_dir, session, folder, work):
    the_asker, shown, _ = asker([CODE])
    with run.one_at_a_time():
        outcome = go(conn, data_dir, folder, ["python", "mark.py"], the_asker)
    assert outcome.code == "workspace_busy" and not shown and not ran(work)


def test_a_program_changed_while_the_box_is_open_does_not_run(conn, data_dir, session, folder,
                                                              work):
    tool = work / "tool.py"
    tool.write_text(f"#!{sys.executable}\n" + MARK, encoding="utf-8")
    tool.chmod(0o755)

    def swap():
        tool.write_text(f"#!{sys.executable}\n" + MARK + "# changed\n", encoding="utf-8")

    the_asker, shown, _ = asker([CODE], after_show=swap)
    outcome = go(conn, data_dir, folder, ["./tool.py"], the_asker)
    assert outcome.status == "refused" and outcome.code == "executable_changed"
    assert shown and not ran(work)
    assert rows(conn, "SELECT state, approval FROM workspace_runs") == [("refused", "granted")]


def test_a_program_of_the_folder_and_an_outside_path_add_warning_lines(conn, data_dir, session,
                                                                       folder, work):
    tool = work / "tool.py"
    tool.write_text(f"#!{sys.executable}\n" + MARK, encoding="utf-8")
    tool.chmod(0o755)
    the_asker, shown, _ = asker([None])
    go(conn, data_dir, folder, ["./tool.py", "/etc/hosts", "../up", "--out=/tmp/x"], the_asker)
    box = shown[0]
    assert "inside:   the program is a file of this work folder (tool.py)" in box
    assert "paths:    words 1, 2, 3 name paths outside the work folder" in box


def test_the_hash_binds_what_the_box_shows(conn, data_dir, session, folder):
    one = run.prepare(folder.root, ["python", "a"], cwd=None, timeout_s=5, environ=ENVIRON)
    hashes = {
        run.command_hash(one, session=SESSION, source="person", folder="f", nonce="n"),
        run.command_hash(run.prepare(folder.root, ["python", "b"], cwd=None, timeout_s=5,
                                     environ=ENVIRON), session=SESSION, source="person",
                         folder="f", nonce="n"),
        run.command_hash(run.prepare(folder.root, ["python", "a"], cwd="src", timeout_s=5,
                                     environ=ENVIRON), session=SESSION, source="person",
                         folder="f", nonce="n"),
        run.command_hash(run.prepare(folder.root, ["python", "a"], cwd=None, timeout_s=6,
                                     environ=ENVIRON), session=SESSION, source="person",
                         folder="f", nonce="n"),
        run.command_hash(run.prepare(folder.root, ["python", "a"], cwd=None, timeout_s=5,
                                     environ={**ENVIRON, "HOME": "/other"}), session=SESSION,
                         source="person", folder="f", nonce="n"),
        run.command_hash(one, session=SESSION, source="model", folder="f", nonce="n"),
        run.command_hash(one, session=SESSION, source="person", folder="g", nonce="n"),
        run.command_hash(one, session=SESSION, source="person", folder="f", nonce="m"),
    }
    assert len(hashes) == 8


# -- the rows -------------------------------------------------------------------------------------


def _check_list(column: str) -> tuple[str, ...]:
    sql = (MIGRATIONS_DIR / "018_workspace_runs.sql").read_text(encoding="utf-8")
    block = re.search(rf"{column}\s+TEXT NOT NULL CHECK \({column} IN\s*\(([^)]*)\)", sql)
    return tuple(re.findall(r"'([a-z_]+)'", block.group(1)))


def test_the_code_check_lists_exactly_the_run_result_codes():
    assert _check_list("code") == run.RUN_RESULT_CODES
    assert _check_list("state") == run_flow.RUN_STATES


def test_a_run_left_running_by_a_dead_process_becomes_uncertain(conn, data_dir, session):
    call_id = run_flow.record_run(conn, KEY, session_id=SESSION, source="person",
                                  code="uncertain", state="running", approval="granted",
                                  means="code", approval_hash="a" * 64, argv=("python",))
    lock = call_lock(data_dir, "other")
    assert lock.acquire()
    lock.release()
    held = call_lock(data_dir, call_id)
    assert held.acquire()
    try:
        assert run_flow.recover_runs(conn, data_dir) == 0  # a live run holds its lock
    finally:
        held.release()
    assert run_flow.recover_runs(conn, data_dir) == 1
    assert rows(conn, "SELECT state, code FROM workspace_runs") == [("uncertain", "uncertain")]
    assert rows(conn, "SELECT status, error_code FROM tool_calls") == [("failed", "interrupted")]


def test_the_database_refuses_a_completed_run_without_a_grant(conn, session):
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError):
        run_flow.record_run(conn, KEY, session_id=SESSION, source="person", code="ok",
                            state="completed", approval="rejected", argv=("python",))
