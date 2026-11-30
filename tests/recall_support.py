"""Helpers for the tests of memory-recall: owner notes written as `/remember` writes them, and a
provenance checker that stands for the `applied` rows of `memory_notes`. Synthetic only."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from harness.memory import recall
from harness.memory.remember import MEMORY_DIR, NoteDraft, memory_id, note_file_name, render_note

DAY = date(2026, 11, 21)


def owner_note(root: Path, text: str, *, project: str | None = None, kind: str = "feedback",
               day: date = DAY, origin: str = "owner") -> tuple[Path, bytes]:
    """A note rendered exactly as `/remember` renders it, written into a vault copy."""
    draft = NoteDraft(kind=kind, text=text, project=project, machine="equipo-demo",
                      origin=origin)
    data = render_note(draft, day, "call-sintetico").encode("utf-8")
    ident = memory_id(kind, project, text)
    path = root / MEMORY_DIR / note_file_name(kind, text, ident)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, data


class Applied:
    """What the database would say: the bytes of applied owner rows, and their ids."""

    def __init__(self, *notes: bytes) -> None:
        self.data = set(notes)
        self.ids: set[str] = set()
        for data in notes:
            for line in data.decode("utf-8").splitlines():
                if line.startswith("memory_id: "):
                    self.ids.add(line.removeprefix("memory_id: "))

    def __call__(self, data: bytes, ident: str | None, relative: str = "") -> str:
        if data in self.data:
            return recall.APPLIED
        if ident is not None and ident in self.ids:
            return recall.CHANGED
        return recall.UNKNOWN


def nothing_applied(data: bytes, ident: str | None, relative: str = "") -> str:
    return recall.UNKNOWN
