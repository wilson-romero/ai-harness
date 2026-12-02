"""Findings of the second independent review of PR #63 (`157ae4c`), each as the test that
failed first (BLOQUEA-1, the box on the full screen, is in `test_approval_box_seen.py`):

- ALTA-1: a command the model proposes may not name a file the harness never reads (`.env`,
  keys, `.git/...`), in any relative form: refused before any box (`denied_name_in_argv`);
  typed by the person it runs, and its box says so. Output that looks like it holds a
  credential (a known form, an assignment of a secret-looking name, a long base64 block) is
  withheld from the provider: the model gets its exit code and duration only. The box of a
  model's run says a command can read what the harness never reads.
- BAJA-1: with `/workspace send off` and a provider outside the machine, the plan's line does
  not promise that how it ended goes back.
- BAJA-2: a private key whose BEGIN line is cut by the head bound shows no body line.
- BAJA-3: only real absolute paths are blanked: not a slash command, not a URL, not the `;`
  after a path.
- BAJA-4: a rejected command is known by its real program: `python` and `python3` are one.
- BAJA-5: a word naming a file the agent wrote in this session says so in the box.
- BAJA-6: a database failure after an approved run (or write) does not end the conversation.
- BAJA-7: the box's grammar, and one argv row per word that no word can fake.

Synthetic folder in `tmp_path`, scripted Mock, this interpreter, offline. Every credential
below is synthetic, built by parts so that the repository holds none."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

from harness.mcp.loop import no_absolute_paths
from harness.workspace import run, run_flow
from harness.workspace.root import check_root
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE
from tests.unit.test_workspace_run_loop import (  # noqa: F401 - `folder` is a fixture
    ASK,
    FINAL,
    REJECT,
    RUN,
    _loops,
    _run,
    _runs,
    boxes,
    folder,
    runs,
)
from tests.unit.test_workspace_shell import turn
from tests.workspace_support import HOME_ENVIRON, run_environ

PYTHON = Path(sys.executable)
PATH = str(PYTHON.parent)
PASSWORD_VALUE = "hunter2-" + "sintetico"
BEGIN_RSA = "-----BEGIN " + "RSA PRIVATE KEY-----"


def _step(*argv: str, **more) -> dict:
    return {**RUN, "args": {"argv": list(argv), **more}}


def _go(conn, data_dir, folder, step, approvals=(CODE,), lines=(ASK,), **options):
    return _run(conn, data_dir, folder, {turn(1): plan_reply(step), turn(2): FINAL},
                list(lines), list(approvals), **options)


# -- ALTA-1 a: a never-read name in a model's command ----------------------------------------

NEVER = [".env", "./.env", "sub/../.env", ".//.env", ".ENV", ".env.", ".git/config",
         ".git", "id_rsa", "deploy.pem", "server.key", "--env-file=.env", "@.env",
         "HEAD:.env", "a,.env", "--key=id_rsa", "HEAD:.git/config", "a,id_rsa", "C:\\w\\.env",
         ".ssh\\config", "/srv/x/.aws/credentials"]


@pytest.mark.parametrize("word", NEVER)
def test_a_model_command_naming_a_never_read_file_is_refused_before_any_box(conn, data_dir,
                                                                          folder, word):
    (folder.root / ".env").write_text(f"DB_PASSWORD={PASSWORD_VALUE}\n", encoding="utf-8")
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "mark.py", word))
    assert boxes(terminal) == 0 and runs(folder) == 0
    assert "refused: denied_name_in_argv:" in provider.prompts[1]
    assert PASSWORD_VALUE not in provider.prompts[1]
    assert _runs(conn) == [("model", "not_asked", "refused", "denied_name_in_argv")]


def test_a_model_command_whose_folder_is_a_never_read_one_is_refused(conn, data_dir, folder):
    (folder.root / ".git").mkdir(exist_ok=True)
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "mark.py", cwd=".git"))
    assert boxes(terminal) == 0 and runs(folder) == 0
    assert "refused: denied_name_in_argv:" in provider.prompts[1]


@pytest.mark.parametrize("word", ["envoy.py", ".env.example", "src/app.py", "keys.md",
                                  "--verbose", "x=1"])
def test_an_ordinary_word_is_not_a_never_read_name(conn, data_dir, folder, word):
    """Negative control: the refusal is for the names the harness never reads only."""
    terminal, _, _ = _go(conn, data_dir, folder, _step("python", "mark.py", word))
    assert boxes(terminal) == 1 and runs(folder) == 1


def test_the_person_may_run_a_command_naming_one_and_the_box_says_so(conn, data_dir, folder):
    terminal, provider, _ = _run(conn, data_dir, folder, {}, ["/run python mark.py .env"],
                                 [CODE])
    assert runs(folder) == 1 and boxes(terminal) == 1
    assert "names:    word 2 names a file the harness never reads" in terminal.text
    assert provider.prompts == []  # sent nowhere


# -- ALTA-1 b: output that looks like a credential is withheld from the provider ----------------

LEAKS = {
    "assignment": f"print('DB_PASSWORD={PASSWORD_VALUE}')",
    "aws": f"print('AWS_SECRET_ACCESS_KEY={PASSWORD_VALUE}')",
    "plain": f"print('PASSWORD={PASSWORD_VALUE}')",
    "camel": f"print('clientSecret: {PASSWORD_VALUE}')",
    "export": f"print('export GITHUB_TOKEN={PASSWORD_VALUE}')",
    "header": f"print('Authorization: Bearer {PASSWORD_VALUE}abcdefgh')",
    "known": "print('sk_' + 'live_' + 'A1b2C3d4' * 3)",
    "base64": "print('MIIEow' + 'IBAAKCAQEA1b2C3d4E5f6G7h8I9j0K' * 3)",
}


@pytest.mark.parametrize("kind", sorted(LEAKS))
def test_output_that_looks_like_a_credential_is_withheld_from_the_provider(conn, data_dir,
                                                                          folder, kind):
    (folder.root / "leak.py").write_text(f"print('una linea normal')\n{LEAKS[kind]}\n",
                                         encoding="utf-8")
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "leak.py"))
    back = provider.prompts[1]
    assert "run: exit 0 in" in back  # the exit code and the duration still go back
    # Third review of #63, MEDIA-2: only the line that matched is withheld; the rest goes.
    assert "[withheld: looked like a credential]" in back and "una linea normal" in back
    assert PASSWORD_VALUE[:8] not in back and "IBAAKCAQEA" not in back
    # The person still sees the output here, as redacted as ever.
    assert any("una linea normal" in line for line in terminal.foreign())


def test_ordinary_output_still_goes_back(conn, data_dir, folder):
    """Negative control: a commit hash, a path and plain words are no credential."""
    (folder.root / "ok.py").write_text(
        "print('commit 3f786850e387550fdab836ed7e6dc881de23001b')\n"
        "print('5 passed; key ordering: stable; token count 12')\n", encoding="utf-8")
    _, provider, _ = _go(conn, data_dir, folder, _step("python", "ok.py"))
    assert "3f786850e387550fdab836ed7e6dc881de23001b" in provider.prompts[1]
    assert "withheld" not in provider.prompts[1]


# -- ALTA-1 c: the box of a model's run says what a command can read ----------------------------


def test_the_box_of_a_model_run_says_it_can_read_what_the_harness_never_reads(conn, data_dir,
                                                                             folder):
    terminal, _, _ = _go(conn, data_dir, folder, _step("python", "mark.py"))
    assert ("output:   its output is sent to mock as data in the next turn of this loop; a "
            "command can read any file your account can, including ones the harness itself "
            "never reads") in terminal.text


# -- BAJA-1: the plan's line with send off and a provider outside the machine -------------------


def test_with_send_off_the_plan_line_does_not_promise_the_next_turn(conn, data_dir, folder):
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "mark.py"),
                                lines=["/workspace send off", ASK], synthetic=False)
    assert runs(folder) == 1 and len(provider.prompts) == 1
    assert "how it ended goes back to" not in terminal.text
    assert "nothing of it is sent: /workspace send off holds it back from mock, and the loop " \
           "stops" in terminal.text


# -- BAJA-2: a BEGIN line cut by the head bound -------------------------------------------------


@pytest.mark.parametrize("cut", [3, 11, 20, len(BEGIN_RSA) - 1])
def test_a_key_whose_begin_line_is_cut_by_the_head_bound_shows_no_body(cut):
    body = [("MIIEow" + "IBAAKCAQEA1b2C3d4E5f6G7h8I9j0K" * 2)[:64] for _ in range(200)]
    filler = "x" * (run.STREAM_HEAD_BYTES - cut - 1) + "\n"
    capture = run.Capture()
    capture.feed((filler + BEGIN_RSA + "\n" + "\n".join(body) + "\n").encode())
    assert len(capture.head) == run.STREAM_HEAD_BYTES and capture.dropped > 0
    result = run.RunResult(None, "timeout", 1, capture, run.Capture(), True)
    shown = run.render(result).text
    assert "IBAAKCAQEA" not in shown and "[REDACTED:private-key]" in shown


# -- BAJA-3: only real absolute paths are blanked -----------------------------------------------


@pytest.mark.parametrize(("text", "expected"), [
    ("plan mode runs nothing; ask without /plan to run commands",
     "plan mode runs nothing; ask without /plan to run commands"),
    ("see https://example.org/a/b and http://x.test", "see https://example.org/a/b and "
                                                      "http://x.test"),
    ("/workspace send on turns it back on", "/workspace send on turns it back on"),
    ("in /srv/someone/work; then", "in <path>; then"),
    ("at /tmp, done", "at <path>, done"),
    ("file /var/x/y.py: line", "file <path>: line"),
    ("D:\\data\\someone\\w ok", "<path> ok"),
    ("relative src/app.py stays", "relative src/app.py stays"),
    ("cwd /private/var/folders/x", "cwd <path>"),
])
def test_only_real_absolute_paths_are_blanked(text, expected):
    assert no_absolute_paths(text) == expected


# -- BAJA-4: the same real program in another word ----------------------------------------------


def test_a_rejected_command_is_known_by_its_real_program(conn, data_dir, folder):
    if not (PYTHON.parent / "python3").exists():
        pytest.skip("no python3 next to this interpreter")
    turns = {turn(1): plan_reply(_step("python", "mark.py")),
             turn(2): plan_reply({**_step("python3", "mark.py"), "id": "r2"}), turn(3): FINAL}
    terminal, _, _ = _run(conn, data_dir, folder, turns, [ASK], [*REJECT, CODE])
    assert boxes(terminal) == 1 and runs(folder) == 0
    assert _runs(conn)[-1] == ("model", "not_asked", "not_approved", "ok")


# -- BAJA-5: a script the agent wrote in this session ------------------------------------------


def test_a_word_naming_a_file_the_agent_wrote_says_so(conn, data_dir, folder):
    write = {"id": "w", "server": "workspace", "tool": "write",
             "args": {"path": "nuevo.py", "lines": ["print('nuevo')"]}}
    turns = {turn(1): plan_reply(write), turn(2): plan_reply(_step("python", "nuevo.py")),
             turn(3): FINAL}
    terminal, _, _ = _run(conn, data_dir, folder, turns, [ASK], [CODE, CODE])
    assert "word 1 names a file of the folder written by the agent in this session" \
        in terminal.text


def test_a_file_not_written_here_is_not_said_to_be(conn, data_dir, folder):
    terminal, _, _ = _go(conn, data_dir, folder, _step("python", "mark.py"))
    assert "files:    word 1 names a file of the folder" in terminal.text
    assert "written by the agent" not in terminal.text


# -- BAJA-6: a database failure after an approved step ------------------------------------------


def _broken(*_args, **_kwargs):
    raise sqlite3.OperationalError("disk I/O error")


def test_a_database_failure_after_an_approved_run_does_not_end_the_conversation(
        conn, data_dir, folder, monkeypatch):
    from harness.workspace import write_flow

    monkeypatch.setattr(write_flow, "_plan_finished", _broken)
    terminal, _, _ = _go(conn, data_dir, folder, _step("python", "mark.py"),
                         approvals=[CODE, CODE], lines=[ASK, "/run python mark.py dos"])
    assert runs(folder) == 2  # the line after the loop was still read and run
    assert "uncertain: the plan's own row could not be closed (OperationalError)" \
        in terminal.text
    assert rows(conn, "SELECT state FROM workspace_runs") == [("completed",), ("completed",)]


def test_a_database_failure_after_an_approved_write_does_not_end_the_conversation(
        conn, data_dir, folder, monkeypatch):
    from harness.workspace import write_flow

    monkeypatch.setattr(write_flow, "_plan_finished", _broken)
    write = {"id": "w", "server": "workspace", "tool": "write",
             "args": {"path": "nuevo.py", "lines": ["print('nuevo')"]}}
    terminal, _, _ = _go(conn, data_dir, folder, write, approvals=[CODE, CODE],
                         lines=[ASK, "/run python mark.py"])
    assert (folder.root / "nuevo.py").exists() and runs(folder) == 1
    assert "uncertain: the plan's own row could not be closed (OperationalError)" \
        in terminal.text


# -- BAJA-7: the box's grammar and its argv rows ------------------------------------------------


@pytest.fixture
def root(folder, tmp_path):
    return check_root(str(folder.root), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def _notice(root, argv, source="person"):
    command = run.prepare(root, list(argv), cwd=None, timeout_s=5, environ=run_environ(PATH))
    request = run_flow.RunRequest(tuple(argv), source=source, source_label="x", output_to="y")
    notice = run_flow.header_lines(command, request, folder="f" * 64, approval_hash="h" * 64,
                                   expires="e", written=False,
                                   files=run_flow.file_words(command, root))
    return command, notice


@pytest.mark.parametrize(("argv", "line"), [
    (("python", "mark.py", "/etc/x"),
     "paths:    word 2 names a path outside the work folder (best-effort)"),
    (("python", "/etc/x", "../y"),
     "paths:    words 1, 2 name paths outside the work folder (best-effort)"),
])
def test_the_paths_line_has_its_articles(root, argv, line):
    _, notice = _notice(root, argv)
    assert f"  {line}" in notice.lines


def test_each_argv_row_is_one_json_string_no_word_can_fake_another_row(root):
    fake = "a" + " " * 30 + "argv[3]  b"
    command, _ = _notice(root, ("python", "mark.py", fake, 'q"uote'))
    content = run_flow.content_rows(command, where="w")
    argv_rows = [row for row in content if row.startswith("argv[")]
    assert len(argv_rows) == 4
    for n, row in enumerate(argv_rows):
        match = re.fullmatch(r"argv\[(\d+)\]  (\".*\")", row)
        assert match and int(match.group(1)) == n
        assert json.loads(match.group(2)) == command.argv[n]
    assert argv_rows[2] == f"argv[2]  {json.dumps(fake)}"
