"""memory-capture D6, D7: the one write path of a capture, `decisions.write_capture`, on a copy
of the synthetic vault. It writes a NEW file in `projects/<project>/sessions/harness/` or
`daily/harness/` (review of #75, M2-M4: never in the owner's `sessions/` or `daily/`), and
nothing else, ever: no link followed, no other case, no project created, no name replaced."""

from __future__ import annotations

import os
import stat
import threading
from datetime import datetime
from pathlib import Path

import pytest

from harness.memory import capture, decisions
from harness.memory.decisions import DecisionRefused, temp_name_for, write_capture
from tests.conftest import fingerprint, make_symlink

SESSION = "0190a000-0000-7000-8000-00000000c0de"
MOMENT = datetime(2026, 12, 1, 17, 5, 12)


def note(project="demo-alpha", ident=None, message="hola"):
    ident = ident or capture.new_capture_id()
    return ident, capture.render_capture(
        capture.Turn(message=message, answer="ok"), session_id=SESSION, project=project,
        machine="equipo-demo", ident=ident, number=1, moment=MOMENT)


def write(vault, project="demo-alpha", ident=None):
    ident, rendered = note(project, ident)
    relative = write_capture(vault.resolve(strict=True), project, rendered.name, rendered.data,
                             temp_name_for(ident, "capture"))
    return relative, rendered


def added(before, after):
    return set(after) - set(before)


def unchanged_but_dirs(before, after, *dirs):
    """Every entry of `before` is in `after` and the same, except the mtime of `dirs`."""
    assert set(before) <= set(after)
    for key, value in before.items():
        if key in dirs:
            assert after[key][0] == "dir"
        else:
            assert after[key] == value, key


SESSIONS = "projects/demo-alpha/sessions"
HARNESS = f"{SESSIONS}/harness"


def test_a_capture_of_a_project_adds_its_harness_folder_and_one_file(vault):
    before = fingerprint(vault)
    relative, rendered = write(vault)
    after = fingerprint(vault)
    assert relative == f"{HARNESS}/{rendered.name}"
    assert added(before, after) == {HARNESS, relative}
    unchanged_but_dirs(before, after, SESSIONS)
    assert (vault / relative).read_bytes() == rendered.data
    assert os.lstat(vault / relative).st_nlink == 1
    assert not [p for p in (vault / HARNESS).iterdir()
                if p.name.startswith(".")]  # its temporary file is gone
    second, _ = write(vault)
    assert added(after, fingerprint(vault)) == {second}  # the folder is made once


def test_without_a_project_it_goes_to_daily(vault):
    before = fingerprint(vault)
    relative, rendered = write(vault, project=None)
    assert relative == f"daily/harness/{rendered.name}"
    assert added(before, fingerprint(vault)) == {"daily/harness", relative}


def test_missing_sessions_and_daily_are_created_with_their_harness_folder(vault):
    import shutil

    shutil.rmtree(vault / "projects" / "demo-beta" / "sessions")
    shutil.rmtree(vault / "daily")
    before = fingerprint(vault)
    first, _ = write(vault, project="demo-beta")
    second, _ = write(vault, project=None)
    assert added(before, fingerprint(vault)) == {
        "projects/demo-beta/sessions", "projects/demo-beta/sessions/harness", first,
        "daily", "daily/harness", second}


def test_a_project_folder_is_never_created(vault):
    (vault / "projects" / "demo-gamma").mkdir()
    import shutil

    shutil.rmtree(vault / "projects" / "demo-gamma")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project="demo-gamma")
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before


@pytest.mark.parametrize("where", ["projects", "projects/demo-alpha",
                                   "projects/demo-alpha/sessions",
                                   "projects/demo-alpha/sessions/harness", "daily",
                                   "daily/harness"])
def test_a_link_anywhere_on_the_way_is_refused_and_nothing_is_written(vault, tmp_path, where):
    import shutil

    outside = tmp_path / "fuera"
    if (vault / where).exists():
        shutil.copytree(vault / where, outside)
        shutil.rmtree(vault / where)
    else:
        outside.mkdir()
    make_symlink(vault / where, outside)
    before_vault, before_outside = fingerprint(vault), fingerprint(outside)
    project = None if where.startswith("daily") else "demo-alpha"
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project=project)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before_vault and fingerprint(outside) == before_outside


def test_daily_as_a_link_to_memoria_cc_never_writes_there(vault):
    import shutil

    shutil.rmtree(vault / "daily")
    make_symlink(vault / "daily", vault / "Memoria-CC")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused):
        write(vault, project=None)
    assert fingerprint(vault) == before


def test_a_folder_named_in_other_case_is_refused(vault):
    import shutil

    shutil.rmtree(vault / "daily")
    (vault / "Daily").mkdir()
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project=None)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before


@pytest.mark.parametrize("project", ["demo-alpha", None])
def test_a_harness_folder_named_in_other_case_is_refused(vault, project):
    folder = vault / ("daily" if project is None else SESSIONS) / "Harness"
    folder.mkdir()
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write(vault, project=project)
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before


def test_a_harness_that_is_a_file_is_refused(vault):
    (vault / SESSIONS / "harness").write_text("no soy carpeta\n")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused):
        write(vault)
    assert fingerprint(vault) == before


def test_a_harness_folder_made_as_a_link_between_the_check_and_the_mkdir_is_refused(
        vault, tmp_path, monkeypatch):
    """The folder made by the writer is checked again after `mkdir`, like `sessions/`."""
    outside = tmp_path / "fuera"
    outside.mkdir()
    real_mkdir = os.mkdir

    def mkdir_then_swap(path, *args, **kwargs):
        if os.fspath(path).endswith("harness"):
            make_symlink(path, outside)
            raise FileExistsError(path)
        return real_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(decisions.os, "mkdir", mkdir_then_swap)
    with pytest.raises(DecisionRefused) as refused:
        write(vault)
    assert refused.value.code == "unsafe_target"
    assert list(outside.iterdir()) == []


def test_sessions_that_is_a_file_is_refused(vault):
    import shutil

    shutil.rmtree(vault / "projects" / "demo-beta" / "sessions")
    (vault / "projects" / "demo-beta" / "sessions").write_text("no soy carpeta\n")
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused):
        write(vault, project="demo-beta")
    assert fingerprint(vault) == before


@pytest.mark.parametrize("name", ["feedback_x.md", "2026-12-01-170512.md", "../x.md",
                                  ".2026-12-01-170512-harness-01234567.md", "MEMORY.md"])
def test_only_a_capture_name_is_written(vault, name):
    ident, rendered = note()
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused) as refused:
        write_capture(vault.resolve(), "demo-alpha", name, rendered.data,
                      temp_name_for(ident, "capture"))
    assert refused.value.code == "unsafe_target"
    assert fingerprint(vault) == before


@pytest.mark.parametrize("project", ["../Memoria-CC", "demo-alpha/sessions", "", ".."])
def test_only_a_project_slug_chooses_a_folder(vault, project):
    ident, rendered = note()
    before = fingerprint(vault)
    with pytest.raises(DecisionRefused):
        write_capture(vault.resolve(), project, rendered.name, rendered.data,
                      temp_name_for(ident, "capture"))
    assert fingerprint(vault) == before


def test_an_occupied_name_is_never_replaced(vault):
    ident, rendered = note()
    (vault / HARNESS).mkdir()
    target = vault / HARNESS / rendered.name
    target.write_bytes(b"nota de otra persona\n")
    with pytest.raises(DecisionRefused) as refused:
        write_capture(vault.resolve(), "demo-alpha", rendered.name, rendered.data,
                      temp_name_for(ident, "capture"))
    assert refused.value.code == "conflict"
    assert target.read_bytes() == b"nota de otra persona\n"
    assert not [p for p in target.parent.iterdir() if p.name.startswith(".")]


def test_a_folder_swapped_for_a_link_during_the_write_is_taken_back(vault, tmp_path,
                                                                   monkeypatch):
    import shutil

    outside = tmp_path / "fuera"
    outside.mkdir()
    sessions = vault / HARNESS
    sessions.mkdir()
    original = decisions._publish

    def swap(parent, temp, final, identity):
        moved = tmp_path / "movida"
        shutil.move(str(sessions), moved)
        make_symlink(sessions, moved)
        return original(parent, temp, final, identity)

    monkeypatch.setattr(decisions, "_publish", swap)
    with pytest.raises((DecisionRefused, decisions.DecisionUncertain)):
        write(vault)
    assert not [p for p in (tmp_path / "movida").iterdir() if "harness" in p.name]


def _refuse_renaming(monkeypatch, folder: Path) -> None:
    """What Windows does to the swap below (Windows run 15): a folder that holds a file open
    cannot be renamed. Simulated for `folder` on any platform."""
    real_rename = os.rename

    def rename(src, dst, *args, **kwargs):
        if os.path.abspath(src) == os.path.abspath(folder):
            raise PermissionError(13, "Access is denied", os.fspath(src))
        return real_rename(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "rename", rename)


def _renames_a_folder_with_an_open_file(where: Path) -> bool:
    """Whether this system renames a folder while a file in it is open (POSIX does, Windows
    does not): measured, so the swap test knows which outcome the system must give."""
    folder = where / "probe-rename"
    folder.mkdir()
    fd = os.open(folder / "open.tmp", os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        os.rename(folder, where / "probe-renamed")
    except OSError:
        return False
    finally:
        os.close(fd)
    return True


@pytest.mark.parametrize("refused_by_system", [False, True], ids=["as-the-system-does",
                                                                   "rename-refused"])
def test_a_folder_swapped_for_a_link_before_the_content_is_written_gets_no_content(
        vault, tmp_path, monkeypatch, refused_by_system):
    """Review of #75, B5: the folder is checked again after the temporary file is created
    and before any byte of the note is written into it.

    The swap renames the folder while the writer holds its temporary file open. POSIX allows
    it; Windows refuses it (run 15: the test's `shutil.move` then fell back to copying the
    folder and failed to remove the open file, inside the writer's own `os.open`, so the
    writer said `write_failed`). The swap is a plain rename now, and what is required follows
    what the rename did: where it happened, the write is refused as `unsafe_target` and no
    byte reaches the moved folder; where the system refused it (Windows, or `rename-refused`
    on any platform), nothing was swapped, and the note is written whole in its own folder
    and nothing anywhere else."""
    probe = tmp_path / "probe"
    probe.mkdir()
    renames = _renames_a_folder_with_an_open_file(probe)
    folder = vault / HARNESS
    folder.mkdir()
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

    monkeypatch.setattr(decisions.os, "open", open_then_swap)
    real_drop = decisions._drop_temp
    # Kept where the folder was swapped, to look at it; removed as always otherwise.
    monkeypatch.setattr(decisions, "_drop_temp", lambda temp: swapped[-1] or real_drop(temp))
    before = fingerprint(tmp_path)
    try:
        relative, rendered = write(vault)
    except DecisionRefused as refused:
        assert swapped == [True], refused  # a refusal only where the folder was swapped
        assert refused.code == "unsafe_target"
        assert [entry.name for entry in moved.iterdir() if entry.name.endswith(".tmp")]
        for entry in moved.iterdir():
            assert entry.stat().st_size == 0, entry.name  # no byte of the note outside the vault
    else:
        assert swapped == [False] and not moved.exists()  # written only where nothing moved
        written = (vault / relative).relative_to(tmp_path).as_posix()
        assert added(before, fingerprint(tmp_path)) == {written}
        assert (vault / relative).read_bytes() == rendered.data
    assert swapped == [not refused_by_system and renames]


@pytest.mark.parametrize("planted", [False, True])
def test_a_double_swap_around_the_temporary_file_gets_no_content_outside(
        vault, tmp_path, monkeypatch, planted):
    """Second review of #75, N2: the folder is swapped for a link just before the temporary
    file is created and swapped back just after, so the folder checks pass again; the opened
    file's identity is compared with the name in the checked folder before any byte."""
    import shutil

    folder = vault / HARNESS
    folder.mkdir()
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
            if planted:  # another file under the temporary name, in the checked folder
                (folder / os.path.basename(path)).write_bytes(b"")

    monkeypatch.setattr(decisions.os, "open", swap_open_swap_back)
    with pytest.raises(DecisionRefused) as refused:
        write(vault)
    assert refused.value.code == "unsafe_target"
    assert "empty" in str(refused.value)  # it says what may be left, and where
    left = list(outside.iterdir())
    assert [entry.stat().st_size for entry in left] == [0] * len(left)  # never a byte
    assert all(p.stat().st_size == 0 for p in folder.iterdir())


def test_a_read_only_folder_refuses_with_write_failed(vault):
    sessions = vault / HARNESS
    sessions.mkdir()
    before = fingerprint(vault)
    mode = sessions.stat().st_mode
    sessions.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(sessions, os.W_OK):
            pytest.skip("this user can write a read-only folder (root)")
        with pytest.raises(DecisionRefused) as refused:
            write(vault)
        assert refused.value.code == "write_failed"
    finally:
        sessions.chmod(mode)
    assert fingerprint(vault) == before


def test_two_writers_at_once_write_every_note_whole(vault):
    """D7: no lock, no append: each turn its own name, created exclusively."""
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
    for relative in results:
        text = (vault / relative).read_text(encoding="utf-8")
        assert text.startswith("---\ntype: session\n") and text.endswith("\n")
        assert text.count("capture_id: cap-") == 1


def test_the_same_capture_id_twice_is_a_conflict_not_a_replacement(vault):
    ident = capture.new_capture_id()
    first, rendered = write(vault, ident=ident)
    before = (vault / first).read_bytes()
    with pytest.raises(DecisionRefused) as refused:
        write(vault, ident=ident)
    assert refused.value.code == "conflict"
    assert (vault / first).read_bytes() == before == rendered.data
