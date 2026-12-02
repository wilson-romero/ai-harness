"""Review of #81, item 1: the search folds case, accents and invisible format characters
before it matches, so a short generic search (`contraseña`, `password`) reached lines the
credential detector looked at only as written: `contraseña` with its `ñ` in two code points,
`ｐａｓｓｗｏｒｄ` in full width, `pássword` with a combining accent. The detector now also
looks at the line folded the way the search folds it: a line is withheld if it is a
credential as written OR once folded. Folding only adds withholding; it never shows a line
that was withheld as written."""

from __future__ import annotations

import unicodedata
from datetime import datetime

import pytest

from harness.text.credential_lines import WITHHELD_LINE, credential_line
from harness.text.fold import FoldTable, fold

VALUE = "Qx7vR2mK9pL4wZ8n"  # synthetic
SESSION = "0190a000-0000-7000-8000-00000000c0de"

# (name of the case, the line, a word the search finds it by)
REPROS = [
    ("nfd-contrasena", "contraseña: " + VALUE, "contraseña"),
    ("fullwidth-password", "ｐａｓｓｗｏｒｄ: " + VALUE, "password"),
    ("combining-password", "pássword: " + VALUE, "password"),
]
# More of the same: what NFKC, the case fold and the dropped marks and format characters make
# of a name the detector knows.
MORE = [
    "paßword: " + VALUE,  # the case fold makes `ß` two letters: `password`
    "PAẞWORD: " + VALUE,
    "pass­word: " + VALUE,  # a soft hyphen inside the name
    "pass​word: " + VALUE,  # a zero-width space inside the name
    "ｃｏｎｔｒａｓｅñａ: " + VALUE,
    "Cláve: " + VALUE,
    "śecret = " + VALUE,
    "Áuthorization: Bearer " + VALUE + VALUE,
    "ａｐｉ＿ｋｅｙ＝" + VALUE,
]
# Ordinary prose with accents, full-width text and soft hyphens: folding withholds none.
ORDINARY = [
    "Configuración: válida para producción",
    "Año: 2026, versión 3",
    "Señal: débil en el pasillo",
    "Diseño: «más simple», según la revisión",
    "Contraseña: válida",
    "Contraseña: obligatoria en todos los formularios nuevos",
    "Clave: «idempotencia» en los reintentos",
    "la contraseña del wifi está en el cajón",
    "Configuración del módulo: pendiente",
    "ｈｏｌａ ｍｕｎｄｏ: ｑｕé ｔａｌ",
    "Re­su­men: una lí­nea con guiones blandos",
    "Pequeño cambio en la caché: 12 líneas",
    "Opción: --verbose para más detalle",
    "Nota rápida: el niño y el pingüino",
    "Árbol de decisión: tres ramas",
]


@pytest.mark.parametrize(("case", "line", "word"), REPROS, ids=[r[0] for r in REPROS])
def test_the_folded_names_are_credential_lines(case, line, word):
    assert credential_line(line), case


@pytest.mark.parametrize("line", MORE)
def test_other_folded_names_are_credential_lines(line):
    assert credential_line(line)


@pytest.mark.parametrize("line", ORDINARY)
def test_ordinary_prose_with_accents_is_not_withheld(line):
    assert not credential_line(line)


def test_the_detector_folds_the_way_the_search_does():
    """What the search compares is what the detector also looks at: for each repro, the
    search's folded form is a credential line on its own."""
    table = FoldTable()
    for _case, line, word in REPROS:
        folded = fold(line, table)
        assert fold(word, table) in folded
        assert credential_line(folded)


@pytest.mark.parametrize("line", [
    "contraseña: Hunter2024!",
    "CONTRASEÑA: hunter2xyz",
    "Authorization: Bearer abcdefghijklmnop",
    "mysql -u root -pHunter2024",
    "https://user:" + VALUE + "@example.invalid/x",
])
def test_a_line_withheld_as_written_stays_withheld_with_marks_added(line):
    """Folding is only ever an extra check: a line withheld as written stays withheld, and
    marks or format characters added to it do not take it out."""
    assert credential_line(line)
    for extra in ("́", "­", "​"):
        assert credential_line(line + extra)
        assert credential_line(extra + line)


@pytest.mark.parametrize(("case", "line", "word"), REPROS, ids=[r[0] for r in REPROS])
def test_memory_search_withholds_the_folded_line(vault, case, line, word):
    from harness.memory.tools import search_notes
    from harness.memory_server import denied
    from tests.conftest import write_note

    write_note(vault, "Memoria/router-casa.md", f"Router de casa\n{line}\nfin")
    answer = search_notes(vault.resolve(), word, denied=denied)
    rows = [row for row in answer.text.split("\n") if row.startswith("| ")]
    assert any("router-casa" in row for row in rows), answer.text
    assert VALUE not in answer.text
    assert VALUE.casefold() not in answer.text.casefold()
    assert "0 credential(s) withheld" not in answer.text


@pytest.mark.parametrize(("case", "line", "word"), REPROS, ids=[r[0] for r in REPROS])
def test_memory_read_withholds_the_folded_line(vault, case, line, word):
    from harness.memory.tools import read_note
    from tests.conftest import write_note

    write_note(vault, "Memoria/router-casa.md", f"Router de casa\n{line}\nfin")
    answer = read_note(vault.resolve(), path="Memoria/router-casa.md")
    assert VALUE not in answer.text
    assert WITHHELD_LINE in answer.text


@pytest.mark.parametrize(("case", "line", "word"), REPROS, ids=[r[0] for r in REPROS])
def test_a_capture_withholds_the_folded_line(case, line, word):
    from harness.memory import capture

    note = capture.render_capture(
        capture.Turn(message="¿cuál es la del router?", answer=f"La del router:\n{line}"),
        session_id=SESSION, project=None, machine="equipo-demo",
        ident="cap-0123456789abcdef", number=1, moment=datetime(2026, 12, 1, 17, 5, 12))
    text = note.data.decode("utf-8")
    assert VALUE not in text
    assert WITHHELD_LINE in text


@pytest.mark.parametrize(("case", "line", "word"), REPROS, ids=[r[0] for r in REPROS])
def test_remember_refuses_the_folded_line(case, line, word):
    from harness.memory.remember import RememberRefused
    from harness.remember_flow import check_text

    with pytest.raises(RememberRefused):
        check_text(line)


def test_fold_is_nfkc_case_folded_without_marks_or_format_characters():
    table = FoldTable()
    assert fold("Configuración", table) == "configuracion"
    assert fold(unicodedata.normalize("NFD", "Configuración"), table) == "configuracion"
    assert fold("ｐａｓｓｗｏｒｄ", table) == "password"
    assert fold("pass­word", table) == "password"
    assert fold("paßword", table) == "password"
    assert fold("Plain ASCII", table) == "plain ascii"
    # NFKC goes before the case fold: `ℌ` has no lower case until NFKC makes it `H`.
    assert fold("ℌello", table) == "hello"
    assert fold("Áb", table, case=False) == "Ab"
