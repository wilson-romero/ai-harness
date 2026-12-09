"""Creating and editing a file of the work folder: prepare, show, bind and apply
(workspace-write D2-D5, D7, D9).

The oracles are bytes on disk (SHA-256 before and after), the refusal codes, and the shown diff.
The folder is the synthetic fixture of `tests/fixtures/workspace/`, built in `tmp_path`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import stat
from pathlib import Path

import pytest

from harness.workspace import write as w
from harness.workspace.codes import WorkspaceRefused
from tests.workspace_support import builder, built, root  # noqa: F401 - fixtures

FOLDER = "f" * 64
GREET = "def greet(name: str) -> str:"  # whole lines of src/app.py (edit matches whole lines)
HOLA = "def hola(name: str) -> str:"
SALUDA = "def saluda(name: str) -> str:"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_of(call) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        call()
    return caught.value.code


def reads_of(root, *relatives: str) -> w.Reads:
    reads = w.Reads()
    for relative in relatives:
        path = root.path / relative
        info = os.lstat(path)
        reads.record(relative, sha(path), info.st_dev, info.st_ino)
    return reads


def temps(folder: Path) -> list[str]:
    return [p.name for p in folder.rglob("*") if w.TEMP_INFIX in p.name]


# -- write: only a new file --------------------------------------------------------------------


def test_a_new_file_is_created_with_the_approved_bytes(root):
    change = w.prepare_write(root, "docs/todo.txt", ["primera", "segunda"])
    assert change.kind == "create" and change.old_raw is None
    assert change.new_raw == b"primera\nsegunda\n"
    assert change.diff[:2] == ("--- /dev/null", "+++ b/docs/todo.txt")
    assert "+primera" in change.diff and "+segunda" in change.diff
    applied = w.apply_change(root, change)
    assert (root.path / "docs" / "todo.txt").read_bytes() == b"primera\nsegunda\n"
    assert applied.sha256 == change.new_sha256 == sha(root.path / "docs" / "todo.txt")
    assert temps(root.path) == []


def test_write_never_overwrites_an_existing_file(root):
    before = sha(root.path / "src" / "app.py")
    assert code_of(lambda: w.prepare_write(root, "src/app.py", ["x = 1"])) == "exists"
    assert sha(root.path / "src" / "app.py") == before


def test_a_name_that_differs_only_in_case_is_a_collision(root):
    assert code_of(lambda: w.prepare_write(root, "src/APP.py", ["x = 1"])) == "name_collision"


def test_without_its_folder_nothing_is_created(root):
    assert code_of(lambda: w.prepare_write(root, "nueva/a.txt", ["x"])) == "parent_missing"
    assert not (root.path / "nueva").exists()


def test_a_name_that_appears_while_the_box_is_open_is_not_overwritten(root):
    change = w.prepare_write(root, "docs/todo.txt", ["mine"])
    (root.path / "docs" / "todo.txt").write_bytes(b"theirs\n")
    assert code_of(lambda: w.apply_change(root, change)) == "changed_since_prepare"
    assert (root.path / "docs" / "todo.txt").read_bytes() == b"theirs\n"
    assert temps(root.path) == []


def test_a_name_that_appears_just_before_publishing_is_not_overwritten(root, monkeypatch):
    change = w.prepare_write(root, "docs/todo.txt", ["mine"])

    def plant(target: Path) -> None:
        target.write_bytes(b"theirs\n")

    monkeypatch.setattr(w, "before_publish", plant)
    assert code_of(lambda: w.apply_change(root, change)) == "changed_since_prepare"
    assert (root.path / "docs" / "todo.txt").read_bytes() == b"theirs\n"
    assert temps(root.path) == []


def test_an_empty_write_is_no_change(root):
    assert code_of(lambda: w.prepare_write(root, "docs/empty.txt", [])) == "no_change"


# -- edit: exact and unique, read before ---------------------------------------------------------


def test_a_unique_match_is_replaced_and_the_rest_is_kept(root):
    path = root.path / "src" / "app.py"
    before = path.read_bytes()
    change = w.prepare_edit(root, "src/app.py", ['    return f"hello, {name}"'],
                            ['    return f"hola, {name}"'], reads_of(root, "src/app.py"))
    assert '-    return f"hello, {name}"' in change.diff
    assert '+    return f"hola, {name}"' in change.diff
    w.apply_change(root, change)
    assert path.read_bytes() == before.replace(b"hello, {name}", b"hola, {name}")


def test_two_matches_are_refused_with_their_number(root):
    (root.path / "docs" / "twice.txt").write_bytes(b"a\nsame\nb\nsame\n")
    with pytest.raises(WorkspaceRefused) as caught:
        w.prepare_edit(root, "docs/twice.txt", ["same"], ["other"],
                       reads_of(root, "docs/twice.txt"))
    assert caught.value.code == "ambiguous_match" and "2" in caught.value.detail


def test_no_match_and_no_change_are_refused(root):
    reads = reads_of(root, "src/app.py")
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", ["nowhere"], ["x"], reads)) \
        == "no_match"
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET], [GREET],
                                          reads)) == "no_change"
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [], ["x"], reads)) == "no_change"


def test_a_file_not_read_is_not_edited(root):
    before = sha(root.path / "src" / "app.py")
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                                          w.Reads())) == "not_read"
    assert sha(root.path / "src" / "app.py") == before


def test_a_file_changed_since_it_was_read_is_not_edited(root):
    reads = reads_of(root, "src/app.py")
    path = root.path / "src" / "app.py"
    path.write_bytes(path.read_bytes() + b"# changed by someone else\n")
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                                          reads)) == "changed_since_read"


def test_a_file_replaced_by_a_copy_since_it_was_read_is_not_edited(root):
    """Another file with a new identity at the same path is refused. The original is moved
    aside, so on Linux this no longer exercises delete-and-recreate, which (st_dev, st_ino)
    cannot tell apart there (known debt 25)."""
    reads = reads_of(root, "src/app.py")
    path = root.path / "src" / "app.py"
    data = path.read_bytes()
    # Moved aside, not deleted, so the copy cannot get the old inode number back: ext4 (Linux)
    # reuses a freed number at once, and then (st_dev, st_ino) is equal.
    path.rename(path.with_name(path.name + ".old"))
    path.write_bytes(data)  # the same bytes, another file
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                                          reads)) == "changed_since_read"


def test_an_applied_edit_is_recorded_so_a_chained_edit_is_accepted(root):
    reads = reads_of(root, "src/app.py")
    first = w.prepare_edit(root, "src/app.py", [GREET], [HOLA], reads)
    applied = w.apply_change(root, first)
    reads.record("src/app.py", applied.sha256, applied.device, applied.inode)
    second = w.prepare_edit(root, "src/app.py", [HOLA], [SALUDA], reads)
    w.apply_change(root, second)
    assert b"def saluda" in (root.path / "src" / "app.py").read_bytes()


def test_a_file_changed_while_the_box_is_open_is_not_written(root):
    path = root.path / "src" / "app.py"
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))
    path.write_bytes(path.read_bytes() + b"# edited meanwhile\n")
    changed = sha(path)
    assert code_of(lambda: w.apply_change(root, change)) == "changed_since_prepare"
    assert sha(path) == changed and temps(root.path) == []


# -- the format is kept ------------------------------------------------------------------------


def test_crlf_stays_crlf(root):
    change = w.prepare_edit(root, "crlf.txt", ["two"], ["dos"], reads_of(root, "crlf.txt"))
    assert change.newline == "crlf"
    w.apply_change(root, change)
    assert (root.path / "crlf.txt").read_bytes() == b"one\r\ndos\r\n"


def test_the_bom_is_kept(root):
    change = w.prepare_edit(root, "bom.txt", ["with a bom"], ["con bom"],
                            reads_of(root, "bom.txt"))
    w.apply_change(root, change)
    assert (root.path / "bom.txt").read_bytes() == b"\xef\xbb\xbfcon bom\n"


def test_a_missing_final_newline_stays_missing(root):
    (root.path / "docs" / "nofinal.txt").write_bytes(b"uno\ndos")
    change = w.prepare_edit(root, "docs/nofinal.txt", ["dos"], ["tres"],
                            reads_of(root, "docs/nofinal.txt"))
    assert change.final_newline is False
    w.apply_change(root, change)
    assert (root.path / "docs" / "nofinal.txt").read_bytes() == b"uno\ntres"


def test_mixed_newlines_are_refused(root):
    (root.path / "docs" / "mixed.txt").write_bytes(b"a\r\nb\nc\n")
    assert code_of(lambda: w.prepare_edit(root, "docs/mixed.txt", ["b"], ["x"],
                                          reads_of(root, "docs/mixed.txt"))) == "mixed_newlines"


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="needs POSIX permission bits (capability)")
def test_the_permission_bits_are_kept_and_a_read_only_file_is_refused(root):
    script = root.path / "docs" / "run.sh"
    script.write_bytes(b"echo uno\n")
    script.chmod(0o750)
    change = w.prepare_edit(root, "docs/run.sh", ["echo uno"], ["echo dos"],
                            reads_of(root, "docs/run.sh"))
    w.apply_change(root, change)
    assert stat.S_IMODE(script.stat().st_mode) == 0o750
    locked = root.path / "docs" / "locked.txt"
    locked.write_bytes(b"x\n")
    locked.chmod(0o444)
    try:
        assert code_of(lambda: w.prepare_edit(root, "docs/locked.txt", ["x"], ["y"],
                                              reads_of(root, "docs/locked.txt"))) == "read_only"
    finally:
        locked.chmod(0o644)


# -- what may be written ------------------------------------------------------------------------


@pytest.mark.parametrize("line, code", [
    ("con\ttabulador", "invisible_in_content"),
    ("abc‮dcba", "invisible_in_content"),
    ("antes despues", "invisible_in_content"),
    ("retorno\rsuelto", "invisible_in_content"),
    ("nul\x00", "invisible_in_content"),
    ("é", "not_nfc_content"),
])
def test_a_line_that_cannot_be_shown_as_it_is_is_refused(root, line, code):
    assert code_of(lambda: w.prepare_write(root, "docs/new.txt", ["ok", line])) == code
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET], [line],
                                          reads_of(root, "src/app.py"))) == code


def _refusal(action) -> WorkspaceRefused:
    with pytest.raises(WorkspaceRefused) as refused:
        action()
    return refused.value


def test_crlf_line_ends_are_refused_with_a_reason_that_names_them(root):
    """Windows run 14, C: a `--from` file saved with CRLF gave lines ending in CR, refused as
    `invisible_in_content` by a message that never said why. Still refused, same code; the
    detail names CRLF and what to do. Nothing is converted or written."""
    lines = ["# Nota\r", "- sintetica\r"]
    refused = _refusal(lambda: w.prepare_write(root, "docs/new.txt", lines))
    assert refused.code == "invisible_in_content"
    assert refused.detail.startswith(w.LINE_ENDS_LEAD)
    assert "every line ends in a carriage return (CRLF line ends or a lone CR)" in refused.detail
    assert "save it as UTF-8 and LF line ends" in refused.detail and "BOM" not in refused.detail
    assert not (root.path / "docs" / "new.txt").exists()
    edit = _refusal(lambda: w.prepare_edit(root, "src/app.py", [GREET], ["x\r"],
                                           reads_of(root, "src/app.py")))
    assert edit.code == "invisible_in_content" and "carriage return" in edit.detail


# Review of #80: the bytes PowerShell 5.1 writes (a BOM and CRLF), a lone CR and mixed line
# ends, each named for what it is from the file's own bytes; the lines alone say less.
LINE_END_FILES = {
    "crlf": (b"# Nota\r\n- x\r\n", ["CRLF (Windows) line ends"], ["BOM", "lone", "mixed"]),
    "bom-crlf": (b"\xef\xbb\xbf# Nota\r\n- x\r\n",
                 ["byte order mark (BOM)", "CRLF (Windows) line ends", "without a BOM"],
                 ["lone", "mixed"]),
    "bom-lf": (b"\xef\xbb\xbf# Nota\n- x\n", ["byte order mark (BOM)", "without a BOM"],
               ["CRLF", "carriage"]),
    "lone-cr": (b"# Nota\r", ["1 carriage return(s) with no line feed after (a lone CR)"],
                ["CRLF", "BOM"]),
    "mixed": (b"# Nota\r\n- x\n", ["mixed line ends (1 CRLF, 1 LF)"], ["BOM", "lone"]),
    "lone-cr-and-crlf": (b"# Nota\r\n- x\r", ["lone CR", "CRLF (Windows) line ends"], ["BOM"]),
}


@pytest.mark.parametrize("name", sorted(LINE_END_FILES))
def test_the_file_s_bytes_say_which_line_ends_and_bom_it_has(name):
    raw, said, unsaid = LINE_END_FILES[name]
    lines = w.view_lines(raw.decode("utf-8"))
    detail = w.line_end_detail(lines, raw)
    assert detail is not None
    for words in said:
        assert words in detail, (name, detail)
    for words in unsaid:
        assert words not in detail, (name, detail)


@pytest.mark.parametrize("raw", [b"\xef\xbb\xbf\xef\xbb\xbfa\r\n", b"\xef\xbb\xbfa\xef\xbb\xbf\r\n"],
                         ids=["two-boms", "bom-inside"])
def test_a_second_bom_is_never_hidden_under_the_line_ends_message(raw):
    """Second review of #80 (R9): only one BOM at the very start is a line-end fact; any
    other U+FEFF keeps the plain message, from the lines and from the file's bytes."""
    lines = w.view_lines(raw.decode("utf-8"))
    refused = _refusal(lambda: w.check_lines(lines))
    assert refused.code == "invisible_in_content"
    assert refused.detail == "line 1 of the new content cannot be shown as it would be written"
    assert w.line_end_detail(lines, raw) is None


def _develop_code(lines) -> str | None:
    """The refusal code `check_lines` gave before #80 (the first refused line's), or None."""
    from harness.mcp.plan import string_refusal

    for line in lines:
        reason = string_refusal(line)
        if reason is not None:
            return w._LINE_CODES[reason]
    return None


@pytest.mark.parametrize("raw", [
    *(raw for raw, _, _ in LINE_END_FILES.values()),
    b"# Nota\n- x\n", b"a\tb\r\n", b"a\r\nb\xe2\x80\xae\r\n", b"retorno\rsuelto\n",
    b"a\r\r\n", b"\xef\xbb\xbf\xef\xbb\xbfa\n", b"e\xcc\x81\r\n", b"a\r\n\x00\r\n",
    b"\xef\xbb\xbfa\tb\r\n", b"\r\n", b"a\xe2\x80\xa8b\r\n",
], ids=lambda raw: raw.hex())
def test_the_verdict_and_its_code_are_those_of_before(raw):
    """Review of #80: the words change, never the verdict: every input is refused (or not)
    with the same code as before the change."""
    lines = w.view_lines(raw.decode("utf-8"))
    try:
        w.check_lines(lines)
        code = None
    except WorkspaceRefused as refused:
        code = refused.code
    assert code == _develop_code(lines)


@pytest.mark.parametrize("lines", [
    ["a\r", "b‮"],  # another invisible character besides the CRs
    ["a\r", "c\tb"],  # a tab
    ["retorno\rsuelto"],  # a CR inside a line, not at its end
    ["a\r\r"],  # two CRs: one is not a line end
    ["a\r", "‮b\r"],  # a bidi character in a line that also ends in CR
])
def test_any_other_invisible_character_keeps_the_plain_refusal(root, lines):
    refused = _refusal(lambda: w.prepare_write(root, "docs/new.txt", lines))
    assert refused.code == "invisible_in_content"
    assert "CRLF" not in refused.detail
    assert "cannot be shown as it would be written" in refused.detail


def test_crlf_with_a_credential_or_a_non_nfc_line_is_not_called_crlf(root):
    key = builder.fake_aws_key()
    for lines in (["a\r", f"key = {key}\r"], ["a\r", "é\r"]):
        refused = _refusal(lambda: w.prepare_write(root, "docs/new.txt", lines))
        assert "CRLF" not in refused.detail, lines


def test_a_credential_in_the_new_content_is_refused_never_masked(root):
    key = builder.fake_aws_key()
    assert code_of(lambda: w.prepare_write(root, "docs/new.txt", [f"key = {key}"])) \
        == "credential_in_content"
    assert code_of(lambda: w.prepare_edit(root, "src/app.py", [GREET],
                                          [f"def greet():  # {key}"],
                                          reads_of(root, "src/app.py"))) \
        == "credential_in_content"
    assert not (root.path / "docs" / "new.txt").exists()


def test_a_file_over_the_cap_is_refused(root):
    lines = ["x" * 999] * (w.FILE_MAX_BYTES // 1000 + 2)
    assert code_of(lambda: w.prepare_write(root, "docs/big.txt", lines)) == "too_large"


def test_a_diff_over_its_cap_is_refused_and_not_cut(root):
    lines = [f"linea {n} " + "y" * 60 for n in range(600)]  # about 42 KiB of added lines
    assert code_of(lambda: w.prepare_write(root, "docs/long.txt", lines)) == "diff_too_large"


def test_old_lines_with_invisibles_are_shown_escaped(root):
    change = w.prepare_edit(root, "Makefile", ["test:"], ["check:"],
                            reads_of(root, "Makefile"))
    assert " <U+0009>python -m pytest" in change.diff
    assert all("\t" not in line for line in change.diff)


# -- shown == written, by hash ----------------------------------------------------------------


def _hash(change, **over):
    fields = {"session": "s", "source": "cli", "folder": FOLDER, **over}
    return w.change_hash(change, **fields)


def test_the_hash_covers_every_field_of_what_is_written_and_shown(root):
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))
    base = _hash(change)
    assert base == _hash(change) and len(base) == 64
    variants = [
        dataclasses.replace(change, new_raw=change.new_raw + b"#"),
        dataclasses.replace(change, old_raw=change.old_raw + b"#"),
        dataclasses.replace(change, relative="src/util.py"),
        dataclasses.replace(change, kind="create"),
        dataclasses.replace(change, mode=0o600),
        dataclasses.replace(change, newline="crlf"),
        dataclasses.replace(change, bom=True),
        dataclasses.replace(change, diff=change.diff + ("+otra",)),
    ]
    for variant in variants:
        assert _hash(variant) != base
    assert _hash(change, session="t") != base
    assert _hash(change, source="plan:p:1") != base
    assert _hash(change, folder="e" * 64) != base


def test_what_is_applied_must_be_what_was_shown(root):
    path = root.path / "src" / "app.py"
    before = sha(path)
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))
    other = dataclasses.replace(change, new_raw=change.new_raw.replace(b"hola", b"evil"))
    assert code_of(lambda: w.apply_change(root, other)) == "changed_since_prepare"
    assert sha(path) == before


# -- publishing -------------------------------------------------------------------------------


def test_a_replace_the_system_refuses_is_target_busy_and_leaves_no_temp(root, monkeypatch):
    path = root.path / "src" / "app.py"
    before = sha(path)
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))

    def busy(source, target):
        raise PermissionError(13, "the file is open in another program")

    monkeypatch.setattr(w.os, "replace", busy)
    assert code_of(lambda: w.apply_change(root, change)) == "target_busy"
    assert sha(path) == before and temps(root.path) == []


def test_a_target_swapped_just_before_publishing_is_not_replaced(root, monkeypatch):
    path = root.path / "src" / "app.py"
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))

    def swap(target: Path) -> None:
        data = target.read_bytes()
        target.unlink()
        target.write_bytes(data + b"# theirs\n")

    monkeypatch.setattr(w, "before_publish", swap)
    assert code_of(lambda: w.apply_change(root, change)) == "changed_since_prepare"
    assert path.read_bytes().endswith(b"# theirs\n") and temps(root.path) == []


def test_a_result_that_cannot_be_confirmed_is_uncertain(root, monkeypatch):
    change = w.prepare_write(root, "docs/todo.txt", ["mine"])
    real = w.read_back

    def wrong(root_, relative):
        real(root_, relative)
        return "0" * 64

    monkeypatch.setattr(w, "read_back", wrong)
    with pytest.raises(w.WriteUncertain):
        w.apply_change(root, change)


# -- the pre-image for /undo (D9) --------------------------------------------------------------


def test_the_pre_image_is_kept_before_publishing_and_is_owner_only(root, data_dir):
    import base64
    import json

    from harness.workspace import undo

    path = root.path / "src" / "app.py"
    before = path.read_bytes()
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))
    seen: list[bytes] = []

    def keep(c):
        kept = undo.keep(data_dir, "call-1", c, FOLDER)
        seen.append(path.read_bytes())  # still the old bytes: kept before publishing
        return kept

    w.apply_change(root, change, keep)
    assert seen == [before]
    record = json.loads((undo.undo_dir(data_dir) / "call-1.json").read_text())
    assert base64.b64decode(record["before"]) == before
    assert record["after_sha256"] == sha(path) and record["kind"] == "edit"
    if hasattr(os, "getuid"):  # POSIX permission bits (capability)
        assert stat.S_IMODE((undo.undo_dir(data_dir) / "call-1.json").stat().st_mode) == 0o600
        assert stat.S_IMODE(undo.undo_dir(data_dir).stat().st_mode) == 0o700


def test_a_new_file_keeps_the_mark_that_it_did_not_exist(root, data_dir):
    import json

    from harness.workspace import undo

    change = w.prepare_write(root, "docs/todo.txt", ["x"])
    w.apply_change(root, change, lambda c: undo.keep(data_dir, "call-2", c, FOLDER))
    record = json.loads((undo.undo_dir(data_dir) / "call-2.json").read_text())
    assert record["before"] is None and record["before_sha256"] is None


def test_a_pre_image_that_cannot_be_saved_writes_nothing(root, data_dir):
    from harness.workspace import undo

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / undo.UNDO_DIR).write_text("not a folder")
    before = sha(root.path / "src" / "app.py")
    change = w.prepare_edit(root, "src/app.py", [GREET], [HOLA],
                            reads_of(root, "src/app.py"))
    assert code_of(lambda: w.apply_change(
        root, change, lambda c: undo.keep(data_dir, "call-3", c, FOLDER))) == "write_failed"
    assert sha(root.path / "src" / "app.py") == before and temps(root.path) == []


def test_only_the_last_pre_images_are_kept(root, data_dir):
    from harness.workspace import undo

    change = w.prepare_write(root, "docs/todo.txt", ["x"])
    for n in range(undo.KEEP_LAST + 5):
        undo.keep(data_dir, f"call-{n:03d}", change, FOLDER)
    assert len(list(undo.undo_dir(data_dir).glob("*.json"))) == undo.KEEP_LAST


def test_an_indentation_only_mismatch_says_where_and_applies_nothing(root):
    before = (root.path / "src" / "app.py").read_bytes()
    with pytest.raises(WorkspaceRefused) as caught:
        w.prepare_edit(root, "src/app.py", [GREET, 'return f"hello, {name}"'],
                       [GREET, 'return f"hola, {name}"'], reads_of(root, "src/app.py"))
    assert caught.value.code == "no_match"
    assert caught.value.detail == ("the old lines match lines 4-5 except for indentation; copy "
                                   "the lines exactly as given, including leading spaces; "
                                   'expected old_lines: ["def greet(name: str) -> str:", '
                                   '"\\u0020\\u0020\\u0020\\u0020return f\\"hello, '
                                   '{name}\\""]')
    assert (root.path / "src" / "app.py").read_bytes() == before
