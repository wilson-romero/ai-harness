"""Third review of #75, R1: the line detector takes linear time on a hostile line. A line of
1 MiB of each shape (blanks between a name and a word, tabs, both, repeated `: `, a long name,
a long version) goes through `credential_line`, through a capture (`render_capture`) and
through `memory.read`, each well within a generous bound. The Spanish rule's pattern once
ended in `(.*?)\\s*$`, quadratic on a run of blanks; English lines were hit too, since it ran
before the Spanish names were checked."""

from __future__ import annotations

import time
from datetime import datetime

import pytest

from harness.text.credential_lines import credential_line

SIZE = 1 << 20
BOUND_S = 2.0

HOSTILE = {
    "spaces": "contraseña: a" + " " * SIZE + "b",
    "tabs": "clave: a" + "\t" * SIZE + "b",
    "mixed": "password: a" + " \t" * (SIZE // 2) + "b",
    "colons": ": " * (SIZE // 2),
    "long-name": "a" * SIZE + ": x",
    "long-version": "clave: 1" + ".1" * (SIZE // 2) + "!",
    "trailing-blanks": "clave: Hunter2024" + " " * SIZE,
    "quote-prefixes": "> " * (SIZE // 2) + "x",
    "bold-blanks": "**clave" + " " * SIZE + "**x",
}


@pytest.mark.parametrize("shape", sorted(HOSTILE))
def test_one_mebibyte_line_through_the_detector_is_linear(shape):
    started = time.monotonic()
    credential_line(HOSTILE[shape])
    assert time.monotonic() - started < BOUND_S


@pytest.mark.parametrize("shape", sorted(HOSTILE))
def test_one_mebibyte_line_in_an_answer_is_captured_in_linear_time(shape):
    from harness.memory import capture

    started = time.monotonic()
    note = capture.render_capture(
        capture.Turn(message="hola", answer=HOSTILE[shape]),
        session_id="0190a000-0000-7000-8000-00000000c0de", project=None,
        machine="equipo-demo", ident="cap-0123456789abcdef", number=1,
        moment=datetime(2026, 12, 1, 17, 5, 12))
    assert time.monotonic() - started < BOUND_S
    assert len(note.data) <= capture.NOTE_MAX_BYTES


@pytest.mark.parametrize("shape", sorted(HOSTILE))
def test_a_note_with_such_a_line_is_read_in_linear_time(vault, shape):
    from harness.memory.paths import FILE_MAX_BYTES
    from harness.memory.tools import read_note
    from tests.conftest import write_note

    line = HOSTILE[shape].encode("utf-8")[:FILE_MAX_BYTES - 200].decode("utf-8", "ignore")
    write_note(vault, "Lecciones/linea-larga.md", line)
    started = time.monotonic()
    read_note(vault.resolve(), path="Lecciones/linea-larga.md")
    assert time.monotonic() - started < BOUND_S


def test_the_verdicts_on_short_forms_of_those_shapes():
    """The same shapes, short: what the rule says of them does not change with the fix."""
    assert not credential_line("contraseña: a     b")  # more words: prose
    assert credential_line("clave: Hunter2024     ")  # trailing blanks are not words
    assert not credential_line(": : : : ")


@pytest.mark.parametrize("value", ["1.1.1", "4.0.2.1b", "v10.0.0rc1", "1.2.x", "1.2.3_x", "1.2.3-beta",
                                   "2.0+build.7"])
def test_a_version_after_a_spanish_key_name_is_still_not_withheld(value):
    """The version pattern was rewritten to be linear; it accepts the same strings as before."""
    assert not credential_line(f"clave: {value}")
    assert not credential_line(f"**Clave:** {value}")
