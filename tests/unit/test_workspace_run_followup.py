"""Follow-ups of the third independent review of PR #63 (`edf1a4a` merged), each as the test
that failed first (BAJA-1, the settled layout of the box, is in `test_approval_box_settled.py`;
BAJA-6, migration 020, in `test_workspace_runs_migration.py`):

- MEDIA-1: the usual `.env` shapes are caught (`PGPASSWORD=`, `MYSQL_PWD=`, `ADMIN_PW=`, `KEY=`,
  `PIN=`, a DSN with a key, `.netrc`, a lone hex token, JSON and YAML forms), and a model's
  command with a pattern that can match a never-read name (`find . -name .e*`) is refused.
- MEDIA-2: ordinary output of tests and linters goes back; only the lines that look like a
  credential are withheld, the whole output only with a private key or many such lines.
- BAJA-2: the person is told what was withheld and why, and the plan's line says so.
- BAJA-3: an absolute path inside a `file://` URL or after an option's `-` is hidden.
- BAJA-4: every argv row is ASCII: a look-alike quote is `\\uff02`.

Synthetic folder in `tmp_path`, scripted Mock, this interpreter, offline."""

from __future__ import annotations

import json

import pytest

from harness.mcp.loop import no_absolute_paths
from harness.workspace import run_flow
from harness.workspace.run_step import (
    WITHHELD_LINE,
    WITHHOLD_ALL_LINES,
    credential_line,
    scan_output,
)
from tests.credential_table import MUST_CATCH, MUST_PASS, V
from tests.unit.test_workspace_run_loop import (  # noqa: F401 - `folder` is a fixture
    boxes,
    folder,
    runs,
)
from tests.unit.test_workspace_run_review2 import _go, _notice, _step, root  # noqa: F401

# -- MEDIA-1 and MEDIA-2: the table ---------------------------------------------------------


@pytest.mark.parametrize(("why", "line"), MUST_CATCH, ids=[w for w, _ in MUST_CATCH])
def test_a_line_that_holds_a_credential_is_caught(why, line):
    assert credential_line(line), why
    assert credential_line("| " + line), why  # as a line of foreign text shows it


@pytest.mark.parametrize(("why", "line"), MUST_PASS, ids=[w for w, _ in MUST_PASS])
def test_an_ordinary_line_goes_back(why, line):
    assert not credential_line(line), why


def test_only_the_matching_lines_are_withheld():
    text = "\n".join(["| 3 passed in 0.10s", "| " + MUST_CATCH[0][1], "| done"])
    sent, withheld, whole = scan_output(text)
    assert (withheld, whole) == (1, False)
    assert sent.split("\n") == ["| 3 passed in 0.10s", WITHHELD_LINE, "| done"]


def test_a_private_key_or_many_lines_withhold_everything():
    key = "| [REDACTED:private-key]"
    sent, withheld, whole = scan_output("\n".join(["| ok", key, "| PGPASSWORD=" + V]))
    assert whole and "| ok" not in sent and "output withheld" in sent
    many = "\n".join(["| ok", *("| " + line for _, line in MUST_CATCH[:WITHHOLD_ALL_LINES + 1])])
    sent, withheld, whole = scan_output(many)
    assert whole and withheld == WITHHOLD_ALL_LINES + 1 and "| ok" not in sent


# -- MEDIA-1 (a): a pattern that can match a never-read name ---------------------------------

@pytest.mark.parametrize("word", [".e*", "*.pem", "id_*", ".g?t/config", "[.]env", "*",
                                  "--include=.env*", "sub/*.key"])
def test_a_pattern_that_can_match_a_never_read_name_is_one(word):
    assert run_flow.names_never_read(word)


@pytest.mark.parametrize("word", ["*.py", "tests/test_[ab].py", "src/*.js", "test_x[1]",
                                  "-k", "test_*"])
def test_a_pattern_that_cannot_is_not(word):
    assert not run_flow.names_never_read(word)


def test_the_reviewer_case_find_with_a_pattern_is_refused(conn, data_dir, folder):
    """`.env` with `PGPASSWORD=` and `KEY=`; the model proposes `find . -name .e* -exec cat {}
    ;`: refused before its box, nothing runs, nothing of the file goes back."""
    (folder.root / ".env").write_text(f"PGPASSWORD={V}\nKEY={V}\n", encoding="utf-8")
    terminal, provider, _ = _go(conn, data_dir, folder,
                                _step("find", ".", "-name", ".e*", "-exec", "cat", "{}", ";"))
    assert boxes(terminal) == 0 and runs(folder) == 0
    assert "refused: denied_name_in_argv:" in provider.prompts[1]
    assert V not in provider.prompts[1]


def test_what_a_recursive_read_prints_does_not_go_back_whole(conn, data_dir, folder):
    """The route the refusal cannot see (a program that reads the file itself): its two
    lines are withheld, the rest of the output goes back, and the person is told."""
    (folder.root / "dump.py").write_text(
        f"print('3 passed')\nprint('PGPASSWORD={V}')\nprint('KEY={V}')\nprint('done')\n",
        encoding="utf-8")
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "dump.py"))
    back = provider.prompts[1]
    assert V not in back and back.count(WITHHELD_LINE) == 2
    assert "3 passed" in back and "done" in back
    # BAJA-2: the person reads what was held back and why, and the plan's line says so.
    assert ("withheld from mock: 2 lines of it, because it looked like a credential (2 lines); "
            "you see all of it here") in terminal.text
    assert "goes back to mock in the next turn, without the withheld lines (above)" in \
        terminal.text
    assert any("PGPASSWORD" in line for line in terminal.foreign())  # the person sees it


def test_ordinary_test_output_goes_back_whole(conn, data_dir, folder):
    lines = ["tests/test_auth.py::test_password_reset PASSED",
             "FAILED tests/test_auth.py::test_token_refresh - assert 401 == 200",
             "app/auth.py:3:1: F401 'os' imported but unused", "E       assert token == expected"]
    (folder.root / "report.py").write_text("".join(f"print({json.dumps(line)})\n"
                                                   for line in lines), encoding="utf-8")
    terminal, provider, _ = _go(conn, data_dir, folder, _step("python", "report.py"))
    back = provider.prompts[1]
    assert all(line in back for line in lines) and "withheld" not in back
    assert "withheld from" not in terminal.text


# -- BAJA-3: paths in `file:` URLs and after an option's dash --------------------------------

@pytest.mark.parametrize(("text", "sent"), [
    ("open file:///srv/acct/w/a.py now", "open file://<path> now"),
    ("FILE://C:/data/x.txt", "file://<path>"),
    ("-/srv/acct/x", "-<path>"),
    ("-I/srv/acct/include", "-I<path>"),
    ("see https://example.org/a/b", "see https://example.org/a/b"),
    ("/run python x", "/run python x"),
])
def test_a_path_in_a_file_url_or_after_a_dash_is_hidden(text, sent):
    assert no_absolute_paths(text) == sent


# -- BAJA-4: argv rows in ASCII ---------------------------------------------------------------

def test_every_argv_row_is_ascii_so_no_quote_can_be_faked(root):
    fake = "a" + " " * 40 + "\uff02 \u201cargv[3]  \u201db\u201d"
    command, _ = _notice(root, ("python", "mark.py", fake))
    rows = [row for row in run_flow.content_rows(command, where="w") if row.startswith("argv[")]
    assert all(row.isascii() for row in rows)
    assert rows[2] == f"argv[2]  {json.dumps(fake, ensure_ascii=True)}"
    assert "\\uff02" in rows[2] and "\\u201c" in rows[2]


# -- review of #65 (`c73b3ed`) ----------------------------------------------------------------

def test_coloured_output_of_a_recursive_grep_does_not_go_back(conn, data_dir, folder):
    """ALTA-1: what `grep -rn --color=always PASSWORD .` prints, written by a script (no grep
    needed): the escapes before the name hid the assignment, and the line went back."""
    (folder.root / "colour.py").write_text(
        "E = chr(27)\n"
        f"print(E + '[35m./.env' + E + '[m' + E + '[36m:' + E + '[m1:' + E + '[01;31m' + E"
        f" + '[KPGPASSWORD' + E + '[m' + E + '[K=' + {V!r})\n"
        "print('2 passed')\n", encoding="utf-8")
    _, provider, _ = _go(conn, data_dir, folder, _step("python", "colour.py"))
    back = provider.prompts[1]
    assert V not in back and WITHHELD_LINE in back and "2 passed" in back


def test_an_unmasked_private_key_header_withholds_everything():
    """A BEGIN header that redaction left as it is (no END near it) still withholds all of
    the output, not only its line."""
    text = "\n".join(["| ok", "| -----BEGIN OPENSSH " + "PRIVATE KEY-----", "| more"])
    sent, _, whole = scan_output(text)
    assert whole and "| more" not in sent


@pytest.mark.parametrize("argv", [
    ("find", ".", "-regex", ".+/.+nv", "-exec", "cat", "{}", ";"),
    ("find", ".", "-iregex", ".*/[.]ENV", "-print"),
    ("find", ".", "-regex", r".*\.pem"),
])
def test_a_find_regex_that_can_match_a_never_read_name_is_one(argv):
    assert run_flow.never_read_words(argv)


@pytest.mark.parametrize("argv", [
    ("find", ".", "-regex", "src/.+[.]py"),
    ("find", ".", "-regex", "("),  # not a regular expression: not this check's to refuse
])
def test_a_find_regex_that_cannot_is_not(argv):
    assert not run_flow.never_read_words(argv)


@pytest.mark.parametrize(("text", "sent"), [
    ("open file:/srv/acct/a now", "open file:<path> now"),
    ("file:C:/data/x", "file:<path>"),
    ("file://host/srv/acct/a", "file://<path>"),
    ("--out/srv/acct/x", "--out<path>"),
    ("--help/usage", "--help/usage"),  # one component after an option: no place on the disk
])
def test_more_file_urls_and_glued_options_are_hidden(text, sent):
    assert no_absolute_paths(text) == sent
