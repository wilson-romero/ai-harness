"""memory-curator D4, D7 (slice D2, task 2.1): the digest's one write path,
`decisions.write_digest`, on a copy of the synthetic vault. It writes a NEW file, under a
digest's own name, directly in a capture folder that already exists
(`projects/<project>/sessions/harness/` or `daily/harness/`), and nothing else, ever: no link
followed, no other case, no folder created, no name replaced, no byte before the folder and
the opened file are checked again."""

from __future__ import annotations

import os
import shutil
import stat
import threading
from datetime import datetime

import pytest

from harness.memory import capture, curator, decisions
from harness.memory.decisions import DecisionRefused, temp_name_for, write_digest
from tests.conftest import fingerprint, make_symlink
from tests.unit.test_capture_writer import (
    _refuse_renaming,
    _renames_a_folder_with_an_open_file,
)

MOMENT = datetime(2026, 12, 1, 17, 5, 12)
SESSIONS = "projects/demo-alpha/sessions"
HARNESS = f"{SESSIONS}/harness"
DATA = "---\ntype: session\nsource: ai-harness\norigin: curated\n---\n# Sesión\n".encode()


def named(ident: str | None = None) -> tuple[str, str]:
    ident = ident or curator.new_curation_id()
    return ident, curator.digest_file_name(MOMENT, ident)


def write(vault, project="demo-alpha", ident=None, data=DATA, name=None):
    ident, digest = named(ident)
    return write_digest(vault.resolve(strict=True), project, name or digest, data,
                        temp_name_for(ident, "digest")), digest


def harness_folder(vault, project="demo-alpha"):
    folder = vault.joinpath(*capture.capture_folder(project))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def hidden(folder) -> list[str]:
    return [p.name for p in folder.iterdir() if p.name.startswith(".")]


def test_a_digest_is_one_new_file_in_the_project_s_capture_folder(vault):
    folder = harness_folder(vault)
    before = fingerprint(vault)
    relative, name = write(vault)
    after = fingerprint(vault)
    assert relative == f"{HARNESS}/{name}" and "-harness-resumen-" in name
    assert set(after) - set(before) == {relative}
    assert (vault / relative).read_bytes() == DATA
    assert (vault / relative).stat().st_nlink == 1 and hidden(folder) == []
    for key, value in before.items():  # nothing else changed; the folder only got an entry
        if key != HARNESS:
            assert after[key] == value, key


def test_without_a_project_it_goes_to_daily_harness(vault):
    harness_folder(vault, None)
    relative, name = write(vault, None)
    assert relative == f"daily/harness/{name}"


@pytest.mark.parametrize("project", ["demo-alpha", None])
def test_a_missing_capture_folder_is_never_created(vault, project):
    """A digest only follows captures: its folder must already be there."""
    shutil.rmtree(vault.joinpath(*capture.capture_folder(project)), ignore_errors=True)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project)
    assert refused.value.code == "missing"
    assert fingerprint(vault) == before


@pytest.mark.parametrize(("project", "code"), [
    ("../Memoria-CC", "unsafe_target"), ("Memoria-CC/x", "unsafe_target"),
    ("Memoria-CC/x/", "unsafe_target"), ("demo-alpha/../../Memoria-CC", "unsafe_target"),
    ("", "unsafe_target"), (".", "unsafe_target"), ("a" * 200, "unsafe_target"),
    ("CON", "unsafe_target"),
    # a slug that happens to be a top folder's name is still under `projects/`, where that
    # project does not exist
    ("Memoria-CC", "unsafe_target"), ("Decisiones", "unsafe_target"),
])
def test_only_a_project_slug_chooses_the_folder(vault, project, code):
    """M9: no caller's text names the folder; `Memoria-CC/` (the preferences) is never one,
    even where its subfolders exist."""
    harness_folder(vault)
    for top in ("Memoria-CC", "Decisiones"):
        (vault / top / "x").mkdir(parents=True, exist_ok=True)
        (vault / top / "sessions" / "harness").mkdir(parents=True, exist_ok=True)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project)
    assert refused.value.code == code
    assert fingerprint(vault) == before


@pytest.mark.parametrize("name", [
    "2026-12-01-170512-harness-0123abcd.md",  # a capture's name
    "170512.md",  # one of the owner's session notes
    "2026-12-01-170512-harness-resumen-0123ABCD.md",
    "2026-12-01-170512-harness-resumen-0123abcd.md.md",
    "../2026-12-01-170512-harness-resumen-0123abcd.md",
    ".2026-12-01-170512-harness-resumen-0123abcd.md",
    "_index.md", "MEMORY.md", "contexto-reciente.md",
])
def test_only_a_digest_name_is_written(vault, name):
    harness_folder(vault)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, name=name)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before


@pytest.mark.parametrize("temp", ["x.tmp", ".harness-x", "../.harness-x.tmp", ".harness-a/b.tmp"])
def test_only_a_hidden_temporary_name_of_the_harness(vault, temp):
    harness_folder(vault)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused):
        write_digest(vault.resolve(), "demo-alpha", named()[1], DATA, temp)
    assert fingerprint(vault) == before


def test_a_digest_over_its_bound_is_refused(vault):
    harness_folder(vault)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, data=b"x" * (curator.DIGEST_MAX_BYTES + 1))
    assert refused.value.code == "too_large"
    assert fingerprint(vault) == before


def test_an_occupied_name_is_never_replaced(vault):
    """M10: never `os.replace`; a name of anyone else stays as it was."""
    folder = harness_folder(vault)
    ident, name = named()
    target = folder / name
    target.write_bytes(b"nota de otra persona\n")
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident)
    assert refused.value.code == "conflict"
    assert target.read_bytes() == b"nota de otra persona\n" and hidden(folder) == []


def test_an_occupied_name_appearing_after_the_check_is_never_replaced(vault, monkeypatch):
    """The check of the name and the link are apart: the link itself refuses to replace."""
    folder = harness_folder(vault)
    ident, name = named()
    real = decisions._exists

    def appears(path):
        seen = real(path)
        if path.name == name:
            path.write_bytes(b"llegada a tiempo\n")
        return seen

    monkeypatch.setattr(decisions, "_exists", appears)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident)
    assert refused.value.code == "conflict"
    assert (folder / name).read_bytes() == b"llegada a tiempo\n" and hidden(folder) == []


def test_a_link_at_the_target_name_is_never_followed(vault, tmp_path):
    folder = harness_folder(vault)
    outside = tmp_path / "fuera.md"
    outside.write_bytes(b"fuera\n")
    ident, name = named()
    make_symlink(folder / name, outside)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident)
    assert refused.value.code == "conflict" and outside.read_bytes() == b"fuera\n"


def test_a_hard_link_at_the_target_name_is_never_written_through(vault, tmp_path):
    folder = harness_folder(vault)
    outside = tmp_path / "fuera.md"
    outside.write_bytes(b"fuera\n")
    ident, name = named()
    os.link(outside, folder / name)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident)
    assert refused.value.code == "conflict" and outside.read_bytes() == b"fuera\n"


@pytest.mark.parametrize("where", ["projects/demo-alpha", SESSIONS, HARNESS, "daily",
                                   "daily/harness"])
def test_a_link_anywhere_on_the_way_is_refused_and_nothing_is_written(vault, tmp_path, where):
    project = None if where.startswith("daily") else "demo-alpha"
    harness_folder(vault, project)
    real = vault / where
    moved = tmp_path / "movida"
    shutil.move(str(real), moved)
    make_symlink(real, moved)
    before, outside = fingerprint(vault), fingerprint(moved)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before and fingerprint(moved) == outside


def test_daily_as_a_link_to_memoria_cc_never_writes_there(vault):
    shutil.rmtree(vault / "daily")
    (vault / "Memoria-CC" / "harness").mkdir(parents=True, exist_ok=True)
    make_symlink(vault / "daily", vault / "Memoria-CC")
    before = fingerprint(vault / "Memoria-CC")
    with pytest.raises(DecisionRefused) as refused:
        write(vault, None)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault / "Memoria-CC") == before


@pytest.mark.parametrize(("make", "project"), [
    ("projects/demo-alpha/Sessions/harness", "demo-alpha"),
    ("projects/demo-alpha/sessions/Harness", "demo-alpha"),
    ("Daily/harness", None),
    ("daily/HARNESS", None),
])
def test_a_folder_named_in_other_case_is_refused(vault, make, project):
    for parts in ("projects/demo-alpha/sessions", "daily"):
        shutil.rmtree(vault / parts, ignore_errors=True)
    (vault / make).mkdir(parents=True)
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project)
    assert refused.value.code in ("unsafe_target", "missing")
    assert fingerprint(vault) == before


def test_two_folders_differing_only_in_case_are_refused(vault):
    harness_folder(vault, None)
    try:
        (vault / "daily" / "HARNESS").mkdir()
    except FileExistsError:
        pytest.skip("this file system ignores case: one name only")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, None)
    assert refused.value.code == "unsafe_target" and fingerprint(vault) == before


def test_a_file_where_the_folder_goes_is_refused(vault):
    shutil.rmtree(vault / "daily")
    (vault / "daily").mkdir()
    (vault / "daily" / "harness").write_bytes(b"no soy una carpeta\n")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, None)
    assert refused.value.code == "unsafe_target" and fingerprint(vault) == before


@pytest.mark.parametrize("refused_by_system", [False, True], ids=["as-the-system-does",
                                                                   "rename-refused"])
def test_a_folder_swapped_for_a_link_before_the_content_is_written_gets_no_content(
        vault, tmp_path, monkeypatch, refused_by_system):
    """TOCTOU: the folder is checked again after the temporary file is created and before
    any byte is written into it; nothing of the digest lands outside.

    The swap renames the folder while the writer holds its temporary file open: POSIX allows
    it, Windows refuses it (first CI run of #86 on windows-latest: `shutil.move` fell back to
    copying and failed inside the writer's own `os.open`, so the writer said `write_failed`).
    As in `test_capture_writer.py` (PR #84): a plain rename, and what is required follows what
    the rename did. Swapped: `unsafe_target` and no byte outside, looked at before the
    publication could take anything back. Refused by the system (Windows, or `rename-refused`
    anywhere): nothing moved, and the digest is written whole in its own folder only."""
    probe = tmp_path / "probe"
    probe.mkdir()
    renames = _renames_a_folder_with_an_open_file(probe)
    folder = harness_folder(vault)
    moved = tmp_path / "movida"
    real_open = os.open
    swapped: list[bool] = []
    if refused_by_system:
        _refuse_renaming(monkeypatch, folder)

    def open_then_swap(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if os.fspath(path).endswith(".tmp"):
            try:
                os.rename(folder, moved)
            except OSError:
                swapped.append(False)
            else:
                swapped.append(True)
                make_symlink(folder, moved)
        return fd

    real_publish = decisions._publish

    def publish_seeing_outside(*args, **kwargs):
        """The publication would take back what landed outside: look before it does."""
        if moved.exists():
            assert all(entry.stat().st_size == 0 for entry in moved.iterdir()), \
                "a byte of the digest was written outside before any check"
        return real_publish(*args, **kwargs)

    monkeypatch.setattr(decisions.os, "open", open_then_swap)
    monkeypatch.setattr(decisions, "_publish", publish_seeing_outside)
    before = fingerprint(tmp_path)
    try:
        relative, _ = write(vault)
    except DecisionRefused as refused:
        assert swapped == [True], refused.code  # a refusal only where the folder was swapped
        assert refused.code == "unsafe_target"
        for entry in moved.iterdir():
            assert entry.stat().st_size == 0, entry.name  # never a byte of the digest outside
        assert not [p for p in moved.iterdir() if p.name.endswith(".md")]
    else:
        assert swapped == [False] and not moved.exists()  # written only where nothing moved
        written = (vault / relative).relative_to(tmp_path).as_posix()
        assert set(fingerprint(tmp_path)) - set(before) == {written}
        assert (vault / relative).read_bytes() == DATA
    assert swapped == [not refused_by_system and renames]


@pytest.mark.parametrize("planted", [False, True])
def test_a_double_swap_around_the_temporary_file_gets_no_content_outside(
        vault, tmp_path, monkeypatch, planted):
    folder = harness_folder(vault)
    aside, outside = tmp_path / "aparte", tmp_path / "fuera"
    outside.mkdir()
    real_open = os.open

    def swap_open_swap_back(path, flags, *args, **kwargs):
        if not os.fspath(path).endswith(".tmp"):
            return real_open(path, flags, *args, **kwargs)
        shutil.move(str(folder), aside)
        make_symlink(folder, outside)
        try:
            return real_open(path, flags, *args, **kwargs)
        finally:
            os.unlink(folder)
            shutil.move(str(aside), folder)
            if planted:
                (folder / os.path.basename(path)).write_bytes(b"")

    monkeypatch.setattr(decisions.os, "open", swap_open_swap_back)
    with pytest.raises(DecisionRefused) as refused:
        write(vault)
    assert refused.value.code == "unsafe_target"
    assert all(entry.stat().st_size == 0 for entry in outside.iterdir())
    assert all(p.stat().st_size == 0 for p in folder.iterdir())
    assert not [p for p in folder.iterdir() if p.name.endswith(".md")]


def test_a_folder_swapped_for_a_link_during_the_publication_is_taken_back(
        vault, tmp_path, monkeypatch):
    folder = harness_folder(vault)
    original = decisions._publish

    def swap(parent, temp, final, identity):
        moved = tmp_path / "movida"
        shutil.move(str(folder), moved)
        make_symlink(folder, moved)
        return original(parent, temp, final, identity)

    monkeypatch.setattr(decisions, "_publish", swap)
    with pytest.raises((DecisionRefused, decisions.DecisionUncertain)):
        write(vault)
    assert not [p for p in (tmp_path / "movida").iterdir() if p.name.endswith(".md")]


@pytest.mark.parametrize("swap", ["link", "away"])
def test_a_folder_swapped_after_the_publication_is_never_recorded_as_written(
        vault, tmp_path, monkeypatch, swap):
    """Review of #86, item 7: the folder is swapped (for a link elsewhere, or just moved away)
    after the digest is published and its temporary file removed. The writer checks the
    folder and the published name once more before it says where the digest is: it cannot
    say, so the outcome is undecided (DecisionUncertain), never a path where the file is not.
    The same check serves the capture's writer."""
    folder = harness_folder(vault)
    moved = tmp_path / "movida"
    real_drop = decisions._drop_temp

    def drop_then_swap(temp):
        gone = real_drop(temp)
        if gone and not moved.exists():
            os.rename(folder, moved)
            if swap == "link":
                elsewhere = tmp_path / "otra"
                elsewhere.mkdir()
                make_symlink(folder, elsewhere)
        return gone

    monkeypatch.setattr(decisions, "_drop_temp", drop_then_swap)
    with pytest.raises(decisions.DecisionUncertain, match="changed after the digest was "
                                                          "published"):
        write(vault)
    assert [p.name for p in moved.iterdir() if p.name.endswith(".md")]  # it is there, moved


def test_each_writer_keeps_its_own_words_through_the_shared_publication(vault, monkeypatch):
    """Second review of #86, item 3: one publication, but a capture still says "the capture
    is published …" (its text before #86) and a digest "the digest is published …"."""
    harness_folder(vault)
    monkeypatch.setattr(decisions, "_drop_temp", lambda temp: False)  # held open elsewhere
    note = capture.render_capture(
        capture.Turn("hola", "ok"), session_id="01234567-89ab-cdef-0123-456789abcdef",
        project="demo-alpha", machine="equipo-demo", ident=capture.new_capture_id(), number=1,
        moment=MOMENT)
    with pytest.raises(decisions.DecisionUncertain, match="^the capture is published but"):
        decisions.write_capture(vault.resolve(strict=True), "demo-alpha", note.name, note.data,
                                temp_name_for(curator.new_curation_id(), "capture"))
    with pytest.raises(decisions.DecisionUncertain, match="^the digest is published but"):
        write(vault)


def test_a_read_only_folder_refuses_with_write_failed(vault):
    folder = harness_folder(vault)
    before = fingerprint(vault)
    mode = folder.stat().st_mode
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("this user can write a read-only folder (root)")
        with pytest.raises(DecisionRefused) as refused:
            write(vault)
        assert refused.value.code == "write_failed"
    finally:
        folder.chmod(mode)
    assert fingerprint(vault) == before


def test_two_writers_at_once_write_every_digest_whole(vault):
    harness_folder(vault)
    results: list[str] = []
    errors: list[BaseException] = []

    def writer():
        try:
            for _ in range(20):
                results.append(write(vault)[0])
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=writer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == [] and len(set(results)) == 40
    assert all((vault / r).read_bytes() == DATA for r in results)


def test_the_same_curation_id_twice_is_a_conflict_not_a_replacement(vault):
    harness_folder(vault)
    ident = curator.new_curation_id()
    first, _ = write(vault, ident=ident)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident, data=b"otra cosa\n")
    assert refused.value.code == "conflict" and (vault / first).read_bytes() == DATA


def test_a_digest_name_is_never_a_capture_name_and_the_capture_writer_refuses_it(vault):
    harness_folder(vault)
    ident, name = named()
    assert capture.is_digest_name(name) and not capture.is_capture_name(name)
    with pytest.raises(DecisionRefused) as refused:
        decisions.write_capture(vault.resolve(), "demo-alpha", name, DATA,
                                temp_name_for(ident, "capture"))
    assert refused.value.code == "unsafe_target"


# -- what a pass that died left: its own temporary file, and only that --------------------------


def test_drop_digest_temp_removes_only_its_own_temporary_name(vault):
    folder = harness_folder(vault)
    ident, name = named()
    temp = folder / temp_name_for(ident, "digest")
    temp.write_bytes(b"a medias")
    (folder / name).write_bytes(DATA)
    assert decisions.drop_digest_temp(vault.resolve(), "demo-alpha", temp.name)
    assert not temp.exists() and (folder / name).read_bytes() == DATA
    assert decisions.drop_digest_temp(vault.resolve(), "demo-alpha", temp.name)  # none left


@pytest.mark.parametrize("victim", ["digest", "capture", "owner", "dotfile"])
def test_drop_digest_temp_never_removes_a_name_that_is_not_a_temporary_one(vault, victim):
    folder = harness_folder(vault)
    ident, digest = named()
    name = {"digest": digest,
            "capture": capture.capture_file_name(MOMENT, capture.new_capture_id()),
            "owner": "2026-12-01-170512.md", "dotfile": ".obsidian"}[victim]
    (folder / name).write_bytes(DATA)
    before = fingerprint(vault)
    assert decisions.drop_digest_temp(vault.resolve(), "demo-alpha", name) is False
    assert fingerprint(vault) == before


def test_drop_digest_temp_never_follows_a_link_nor_raises(vault, tmp_path):
    outside = tmp_path / "fuera"
    outside.mkdir()
    ident, _ = named()
    temp_name = temp_name_for(ident, "digest")
    (outside / temp_name).write_bytes(b"ajeno")
    sessions = vault / SESSIONS
    sessions.mkdir(parents=True, exist_ok=True)
    make_symlink(sessions / "harness", outside)
    assert decisions.drop_digest_temp(vault.resolve(), "demo-alpha", temp_name) is False
    assert (outside / temp_name).read_bytes() == b"ajeno"
    assert decisions.drop_digest_temp(vault.resolve(), "../x", temp_name) is False
