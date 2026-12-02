"""`main.py workspace write|edit --root` (workspace-write D10), end to end through `main`.

The terminal is scripted (`_StderrTerminal` replaced): the box goes to stderr, the code is
typed, and only then is the file written. The work folder is the synthetic fixture, built in
`tmp_path`.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from harness.cli import main
from harness.storage.database import DATABASE_NAME
from harness.workspace import commands
from tests.workspace_support import built, builder  # noqa: F401 - fixtures

# Every input file is written with `newline="\n"`: `write_text` alone writes CRLF on Windows,
# which the command refuses (Windows run 14, C; the CRLF case has its own test below).


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("HARNESS_DATA_DIR", str(data))
    monkeypatch.delenv("HARNESS_VAULT_ROOT", raising=False)
    monkeypatch.delenv("HARNESS_PROVIDER", raising=False)
    return data


class Scripted:
    """Answers the approval prompt with the code of the box it was shown, or a given word."""

    def __init__(self, answers, interactive=True):
        self.answers, self.interactive, self.shown = list(answers), interactive, []

    def is_interactive(self):
        return self.interactive

    def show(self, text):
        self.shown.append(text)
        print(text, file=__import__("sys").stderr)

    def ask(self, question):
        answer = self.answers.pop(0) if self.answers else None
        if answer == "CODE":
            line = next(l for l in reversed("\n".join(self.shown).splitlines())
                        if l.strip().startswith("hash:"))
            return line.split()[-1][:8]
        return answer

    def identity(self):
        return "tester"


def _terminal(monkeypatch, answers, interactive=True):
    monkeypatch.setattr(commands, "_StderrTerminal", lambda: Scripted(answers, interactive))


def run(capsys, *args):
    code = main(["workspace", *args])
    out, err = capsys.readouterr()
    return code, out, err


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_write_shows_the_whole_content_and_creates_the_file(built, env, capsys, tmp_path,
                                                           monkeypatch):
    source = tmp_path / "todo.txt"
    source.write_text("# Pendiente\n- probar\n", encoding="utf-8", newline="\n")
    _terminal(monkeypatch, ["CODE"])
    code, out, err = run(capsys, "write", "docs/todo.md", "--root", str(built.root),
                         "--from", str(source))
    assert code == 0 and out == ""
    assert "Write approval requested" in err and "| +# Pendiente" in err
    assert (built.root / "docs" / "todo.md").read_bytes() == b"# Pendiente\n- probar\n"
    assert "written: workspace.write docs/todo.md" in err


def test_write_never_overwrites(built, env, capsys, tmp_path, monkeypatch):
    source = tmp_path / "x.txt"
    source.write_text("x\n", encoding="utf-8", newline="\n")
    before = _sha(built.root / "README.md")
    _terminal(monkeypatch, ["CODE"])
    code, _, err = run(capsys, "write", "README.md", "--root", str(built.root),
                       "--from", str(source))
    assert code == 1 and "refused: workspace.write README.md: exists" in err
    assert _sha(built.root / "README.md") == before


def test_edit_needs_the_sha_that_read_printed(built, env, capsys, tmp_path, monkeypatch):
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text('    return f"hello, {name}"\n', encoding="utf-8", newline="\n")
    new.write_text('    return f"hola, {name}"\n', encoding="utf-8", newline="\n")
    target = built.root / "src" / "app.py"
    before = target.read_bytes()
    _terminal(monkeypatch, ["CODE"])
    code, _, err = run(capsys, "edit", "src/app.py", "--root", str(built.root), "--old",
                       str(old), "--new", str(new), "--read-sha256", "0" * 12)
    assert code == 1 and "changed_since_read" in err and target.read_bytes() == before
    _terminal(monkeypatch, ["CODE"])
    code, _, err = run(capsys, "edit", "src/app.py", "--root", str(built.root), "--old",
                       str(old), "--new", str(new), "--read-sha256", _sha(target)[:12])
    assert code == 0 and target.read_bytes() == before.replace(b"hello", b"hola")
    assert '| -    return f"hello, {name}"' in err


def test_without_an_interactive_terminal_nothing_is_written(built, env, capsys, tmp_path,
                                                           monkeypatch):
    source = tmp_path / "x.txt"
    source.write_text("x\n", encoding="utf-8", newline="\n")
    _terminal(monkeypatch, ["CODE"], interactive=False)
    code, _, err = run(capsys, "write", "docs/x.md", "--root", str(built.root),
                       "--from", str(source))
    assert code == 1 and not (built.root / "docs" / "x.md").exists()
    assert "not written: workspace.write docs/x.md: undecided" in err


def test_a_rejection_writes_nothing_and_the_audit_holds_no_text(built, env, capsys, tmp_path,
                                                               monkeypatch):
    source = tmp_path / "x.txt"
    source.write_text(f"{builder.SENTINEL}\n", encoding="utf-8", newline="\n")
    _terminal(monkeypatch, ["n"])
    code, _, err = run(capsys, "write", "docs/x.md", "--root", str(built.root),
                       "--from", str(source))
    assert code == 1 and not (built.root / "docs" / "x.md").exists()
    assert "not written: workspace.write docs/x.md: rejected" in err
    database = (env / DATABASE_NAME).read_bytes()
    assert builder.SENTINEL.encode() not in database and b"docs/x.md" not in database
    conn = sqlite3.connect(env / DATABASE_NAME)
    assert conn.execute("SELECT approval, state FROM workspace_writes").fetchall() == [
        ("rejected", "not_approved")]


def test_a_tab_in_the_new_content_is_refused(built, env, capsys, tmp_path, monkeypatch):
    source = tmp_path / "x.txt"
    source.write_text("a\tb\n", encoding="utf-8", newline="\n")
    _terminal(monkeypatch, ["CODE"])
    code, _, err = run(capsys, "write", "docs/x.md", "--root", str(built.root),
                       "--from", str(source))
    assert code == 1 and "invisible_in_content" in err
    assert not (built.root / "docs" / "x.md").exists()


def test_a_crlf_source_is_refused_with_a_reason_that_names_crlf(built, env, capsys, tmp_path,
                                                                monkeypatch):
    """Windows run 14, C: a `--from` file with CRLF line ends (what `write_text` and most
    editors save there) is refused before any box, and the line says why and what to do."""
    for raw, said in [
        (b"# Nota\r\n- sintetica\r\n", "CRLF (Windows) line ends; save it as UTF-8 and LF"),
        # what PowerShell 5.1 writes with its UTF8 encoding (review of #80)
        (b"\xef\xbb\xbf# Nota\r\n- x\r\n", "it starts with a byte order mark (BOM); CRLF "
         "(Windows) line ends; save it as UTF-8 without a BOM and LF line ends"),
        (b"# Nota\r", "1 carriage return(s) with no line feed after (a lone CR)"),
        (b"# Nota\r\n- x\n", "mixed line ends (1 CRLF, 1 LF)"),
    ]:
        source = tmp_path / "nota.txt"
        source.write_bytes(raw)
        _terminal(monkeypatch, ["CODE"])
        code, out, err = run(capsys, "write", "docs/x.md", "--root", str(built.root),
                             "--from", str(source))
        assert code == 1 and out == "" and "approval requested" not in err, raw
        assert ("refused: workspace.write docs/x.md: invisible_in_content: the new content "
                "cannot be shown as it would be written: ") in err, raw
        assert said in err, (raw, err)
        assert not (built.root / "docs" / "x.md").exists()


def test_a_bad_read_sha_is_a_usage_error(built, env, capsys, tmp_path):
    old = tmp_path / "old.txt"
    old.write_text("x\n", encoding="utf-8", newline="\n")
    code, _, err = run(capsys, "edit", "src/app.py", "--root", str(built.root), "--old",
                       str(old), "--new", str(old), "--read-sha256", "abc")
    assert code == 2 and "nothing was written" in err


@pytest.mark.parametrize("command", ["write", "edit"])
def test_the_root_rules_of_develop_refuse_a_write_too(built, env, capsys, tmp_path,
                                                      monkeypatch, command):
    # windows-parity-5: without a home folder the rule that protects it cannot be checked,
    # so the folder is refused (`home_unknown`) before any box, and nothing is written.
    from harness.workspace import root as root_module

    def no_home(cls):
        raise RuntimeError("Could not determine home directory.")

    source = tmp_path / "x.txt"
    source.write_text("x\n", encoding="utf-8", newline="\n")
    for name in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", classmethod(no_home))
    monkeypatch.setattr(root_module, "account_home", lambda: "")
    _terminal(monkeypatch, ["CODE"])
    before = _sha(built.root / "src" / "app.py")
    args = (["docs/x.md", "--from", str(source)] if command == "write" else
            ["src/app.py", "--old", str(source), "--new", str(source), "--read-sha256",
             before[:12]])
    status, out, err = run(capsys, command, args[0], "--root", str(built.root), *args[1:])
    assert status == 1 and out == "" and "approval requested" not in err
    assert err.startswith("error: refused: home_unknown")
    assert not (built.root / "docs" / "x.md").exists()
    assert _sha(built.root / "src" / "app.py") == before
