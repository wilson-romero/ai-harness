"""memory-capture, review of #75, M2: captures never starve the vault walk. The walk reads every
other note first, then only the newest CAPTURE_WALK_MAX captures (by name: date and time
first); the older ones are counted, never read and never deleted. `memory.search` says so."""

from __future__ import annotations

from datetime import datetime, timedelta

from harness.memory import capture, paths
from harness.memory.paths import CAPTURE_WALK_MAX, walk_vault
from harness.memory.tools import search_notes

MANY = 20_000
SESSION = "0190a000-0000-7000-8000-00000000c0de"


def _fill(folder, count, start=datetime(2026, 1, 1)):
    """`count` capture-named notes, one per second from `start`; returns the names."""
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for n in range(count):
        name = capture.capture_file_name(start + timedelta(seconds=n), f"cap-{n:016x}")
        (folder / name).write_bytes(b"---\ntype: session\n---\nnota\n")
        names.append(name)
    return names


def test_twenty_thousand_captures_never_hide_another_note(vault):
    others = {file.relative for file in walk_vault(vault.resolve()).files}
    names = _fill(vault / "daily" / "harness", MANY)
    walk = walk_vault(vault.resolve())
    found = [file.relative for file in walk.files]
    assert others <= set(found)  # every other note is still read
    assert not walk.truncated
    kept = [r for r in found if r.startswith("daily/harness/")]
    assert len(kept) == CAPTURE_WALK_MAX
    assert set(kept) == {f"daily/harness/{n}" for n in sorted(names)[-CAPTURE_WALK_MAX:]}
    assert walk.captures_left_out == MANY - CAPTURE_WALK_MAX
    assert found[:len(others)] == [r for r in found if r in others]  # captures come last
    assert {p.name for p in (vault / "daily" / "harness").iterdir()} == set(names)  # none gone


def test_the_newest_captures_are_kept_across_every_capture_folder(vault, monkeypatch):
    monkeypatch.setattr(paths, "CAPTURE_WALK_MAX", 3)
    old = _fill(vault / "daily" / "harness", 3, datetime(2026, 1, 1))
    new = _fill(vault / "projects" / "demo-alpha" / "sessions" / "harness", 2,
                datetime(2026, 6, 1))
    walk = walk_vault(vault.resolve())
    kept = sorted(f.relative.rpartition("/")[2] for f in walk.files
                  if "/harness/" in f.relative)
    assert kept == sorted([*new, max(old)])
    assert walk.captures_left_out == 2


def test_a_subfolder_of_a_capture_folder_is_not_read(vault):
    deep = vault / "daily" / "harness" / "sub"
    deep.mkdir(parents=True)
    (deep / "x.md").write_text("---\ntype: session\n---\nNO-LEIDA-7781\n", encoding="utf-8")
    walk = walk_vault(vault.resolve())
    assert not [f for f in walk.files if f.relative.startswith("daily/harness/sub/")]


def test_the_owner_s_own_harness_folder_elsewhere_is_walked_as_usual(vault):
    """Only `daily/harness/` and `projects/<p>/sessions/harness/` are capture folders."""
    folder = vault / "Memoria" / "harness"
    folder.mkdir(parents=True)
    (folder / "nota.md").write_text("---\ntype: reference\n---\nnota\n", encoding="utf-8")
    walk = walk_vault(vault.resolve())
    assert "Memoria/harness/nota.md" in {f.relative for f in walk.files}
    assert walk.captures_left_out == 0


def test_search_says_when_older_captures_were_left_out(vault, monkeypatch):
    monkeypatch.setattr(paths, "CAPTURE_WALK_MAX", 2)
    _fill(vault / "daily" / "harness", 5)
    answer = search_notes(vault.resolve(), "nota")
    assert "[only the newest 2 capture(s) were searched; 3 older capture(s) left out]" \
        in answer.text
    quiet = search_notes(vault.resolve(), "orquestador")
    assert "older capture(s) left out" in quiet.text  # said whatever the terms


def test_a_subfolder_or_another_file_is_neither_read_nor_counted(vault, monkeypatch):
    """Second review of #75, N3: only `.md` names of a capture folder count as captures."""
    monkeypatch.setattr(paths, "CAPTURE_WALK_MAX", 1)
    folder = vault / "daily" / "harness"
    _fill(folder, 2)
    (folder / "0-sub").mkdir()
    (folder / "0-sub" / "x.md").write_text("nota\n", encoding="utf-8")
    (folder / "0-notas.txt").write_text("texto\n", encoding="utf-8")
    walk = walk_vault(vault.resolve())
    assert walk.captures_left_out == 1
