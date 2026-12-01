"""memory-capture D6, D7: the one write path of a capture, `decisions.write_capture`, on a copy
of the synthetic vault. It writes a NEW file in `projects/<project>/sessions/` or `daily/`, and
nothing else, ever: no link followed, no other case, no project created, no name replaced."""

from __future__ import annotations

import os
import stat
import threading
from datetime import datetime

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


def test_a_capture_of_a_project_adds_exactly_one_file_in_its_sessions(vault):
    before = fingerprint(vault)
    relative, rendered = write(vault)
    after = fingerprint(vault)
    assert relative == f"projects/demo-alpha/sessions/{rendered.name}"
    assert added(before, after) == {relative}
    unchanged_but_dirs(before, after, "projects/demo-alpha/sessions")
    assert (vault / relative).read_bytes() == rendered.data
    assert os.lstat(vault / relative).st_nlink == 1
    assert not [p for p in (vault / "projects/demo-alpha/sessions").iterdir()
                if p.name.startswith(".")]  # its temporary file is gone


def test_without_a_project_it_goes_to_daily(vault):
    before = fingerprint(vault)
    relative, rendered = write(vault, project=None)
    assert relative == f"daily/{rendered.name}"
    assert added(before, fingerprint(vault)) == {relative}


def test_missing_sessions_and_daily_are_created_and_nothing_else(vault):
    import shutil

    shutil.rmtree(vault / "projects" / "demo-beta" / "sessions")
    shutil.rmtree(vault / "daily")
    before = fingerprint(vault)
    first, _ = write(vault, project="demo-beta")
    second, _ = write(vault, project=None)
    assert added(before, fingerprint(vault)) == {
        "projects/demo-beta/sessions", first, "daily", second}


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
                                   "projects/demo-alpha/sessions", "daily"])
def test_a_link_anywhere_on_the_way_is_refused_and_nothing_is_written(vault, tmp_path, where):
    import shutil

    outside = tmp_path / "fuera"
    shutil.copytree(vault / where, outside)
    shutil.rmtree(vault / where)
    make_symlink(vault / where, outside)
    before_vault, before_outside = fingerprint(vault), fingerprint(outside)
    project = None if where == "daily" else "demo-alpha"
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
    target = vault / "projects" / "demo-alpha" / "sessions" / rendered.name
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
    sessions = vault / "projects" / "demo-alpha" / "sessions"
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


def test_a_read_only_folder_refuses_with_write_failed(vault):
    sessions = vault / "projects" / "demo-alpha" / "sessions"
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
