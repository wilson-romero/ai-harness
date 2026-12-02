"""memory-search-ranking: how `memory.search` finds and orders notes. Any term counts (an OR),
the notes are ordered by BM25 computed on each call over the notes the search may show, case
and accents are folded on both sides, a capture weighs less than a curated note, the order is
stable, and nothing the search hides moves what it shows. A copy of the synthetic vault and
invented notes only; no platform branch."""

from __future__ import annotations

import re
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from harness.mcp.config import free_argument
from harness.memory import capture, tools
from harness.memory_server import TOOLS, denied, run_tool
from tests.conftest import write_note
from tests.recall_support import Applied, owner_note


def search(vault, terms, **options):
    return tools.search_notes(vault, terms, denied=denied, **options)


def rows(answer) -> list[str]:
    return [line for line in answer.text.split("\n") if line.startswith("| ")]


def paths(answer) -> list[str]:
    return [row.split()[2] for row in rows(answer)]


SESSION = "0190a000-0000-7000-8000-0000000000aa"


def write_capture(vault, body: str, *, moment=datetime(2026, 11, 30, 12, 0, 0), n: int = 1,
                  session: str = SESSION, project: str = "demo-alpha"):
    """A note as the harness's capture writes it (memory-capture D1, D2): in the capture
    folder of a project, with the fields `is_capture` checks."""
    name = capture.capture_file_name(moment, f"cap-{n:016x}")
    relative = f"projects/{project}/sessions/harness/{name}"
    write_note(vault, relative, body, type="session", source="ai-harness", origin="capture",
               session_id=session, created=f"{moment:%Y-%m-%d}", updated=f"{moment:%Y-%m-%d}")
    return relative


# -- accents and case (both sides) -----------------------------------------------------------------


@pytest.mark.parametrize(("written", "searched"), [
    ("la configuración del proxy", "configuracion"),
    ("la configuracion del proxy", "Configuración"),
    ("la configuración del proxy", "CONFIGURACIÓN"),  # the note in NFD
    ("el pingüino y el año", "pinguino ano"),
])
def test_an_accent_is_not_needed_on_either_side(vault, written, searched):
    write_note(vault, "Lecciones/2026-11-20-acentos.md", written)
    answer = search(vault, searched)
    assert answer.code == tools.OK
    assert paths(answer)[0] == "Lecciones/2026-11-20-acentos.md"


@pytest.mark.parametrize("text", ["configuración", "configuracio\u0301n", "CONFIGURACIÓN",
                                  "con\u00adfiguración", "configura\u200bción"])
def test_accents_are_folded_before_the_text_is_split_into_words(text):
    """A word with an accent (also in NFD, where the accent is a mark of its own) is one word,
    never `configuraci` + `n`, and neither is one with a soft hyphen or a zero-width space
    inside: the fold goes first, then the split at what is not a letter or a digit."""
    length, held = tools._held(tools._fold(text, tools._FoldTable()),
                               ("configuracion", "configuraci", "n"), {})
    assert (length, held) == (1, {"configuracion": 1})


def test_the_snippet_keeps_the_note_as_written(vault):
    """The fold is only for comparing: what the model gets is the line as the note has it."""
    write_note(vault, "Lecciones/2026-11-20-acentos.md", "otra línea\nla configuración del proxy")
    (row,) = [r for r in rows(search(vault, "configuracion")) if "acentos" in r]
    assert row.endswith(": la configuración del proxy")


# -- any term counts (OR) --------------------------------------------------------------------------


def test_one_unknown_word_does_not_empty_the_search(vault):
    """The old search wanted every term: one word the vault does not hold emptied it."""
    answer = search(vault, "reintentos inexistente-xyz")
    assert answer.code == tools.OK
    assert paths(answer)[0] == "Lecciones/2026-11-10-reintentos-idempotentes.md"


def test_a_note_with_more_of_the_terms_goes_first(vault):
    write_note(vault, "Memoria/uno.md", "zorvex " + "relleno " * 8)
    write_note(vault, "Memoria/dos.md", "zorvex quilmar " + "relleno " * 7)
    assert paths(search(vault, "zorvex quilmar"))[:2] == ["Memoria/dos.md", "Memoria/uno.md"]


def test_a_rare_term_weighs_more_than_a_common_one(vault):
    """Same length, same name length: only the rarity of the word decides."""
    for n in range(6):
        write_note(vault, f"Memoria/nota-c{n}.md", "zorvex " + "relleno " * 8)
    write_note(vault, "Memoria/nota-r0.md", "quilmar " + "relleno " * 8)
    assert paths(search(vault, "zorvex quilmar"))[0] == "Memoria/nota-r0.md"


def test_a_long_note_does_not_win_by_repeating_a_word(vault):
    """BM25's length normalisation: twice the word in a note forty times longer weighs less
    than once in a short one."""
    write_note(vault, "Memoria/nota-corta.md", "zorvex " + "relleno " * 10)
    write_note(vault, "Memoria/nota-larga.md", "zorvex zorvex " + "relleno " * 400)
    assert paths(search(vault, "zorvex"))[:2] == ["Memoria/nota-corta.md",
                                                 "Memoria/nota-larga.md"]


def test_an_identifier_is_matched_whole(vault):
    """A term joined by `-`, `.` or `_` is one identifier: `uv.lock` is not `uv` or `lock`
    alone, and a note that holds the identifier is still found by one of its words."""
    write_note(vault, "Lecciones/2026-11-20-lock.md", "correr uv.lock en CI")
    write_note(vault, "Memoria/suelto.md", "uv y lock por separado")
    assert paths(search(vault, "uv.lock")) == ["Lecciones/2026-11-20-lock.md"]
    assert "Lecciones/2026-11-20-lock.md" in paths(search(vault, "lock"))


def test_only_stop_words_still_search(vault):
    write_note(vault, "Memoria/vacia.md", "de")
    assert search(vault, "de").code == tools.OK


def test_stop_words_are_dropped_from_a_search_with_other_words(vault):
    """Review of #81, M14: `de`, `la`, `the` next to a real word search nothing; a note that
    holds only stop words is not found and the head counts the real word alone."""
    write_note(vault, "Memoria/ruido.md", "de la de la the of")
    write_note(vault, "Memoria/buena.md", "zorvex")
    answer = search(vault, "zorvex de la the")
    assert paths(answer) == ["Memoria/buena.md"]
    assert "for 1 term(s)" in answer.text


def test_an_identifier_is_not_found_inside_a_longer_word(vault):
    """Review of #81, M18: `uv.lock` is not inside `xuv.lockfile`."""
    write_note(vault, "Memoria/pegado.md", "usar xuv.lockfile y auv.lockb")
    write_note(vault, "Lecciones/2026-11-20-lock.md", "correr uv.lock en CI")
    assert paths(search(vault, "uv.lock")) == ["Lecciones/2026-11-20-lock.md"]


def test_the_snippet_is_the_line_that_weighs_most(vault):
    """Review of #81, M17: the snippet is the line with the most weight, not the first line
    with a searched word; between lines of the same weight, the first."""
    write_note(vault, "Memoria/varias.md",
               "zorvex solo aquí\nzorvex quilmar juntos\nzorvex quilmar otra vez")
    (row,) = rows(search(vault, "zorvex quilmar"))
    assert row.endswith(": zorvex quilmar juntos")


def test_a_line_with_only_one_of_the_terms_is_a_snippet(vault):
    """Second review of #81: a line weighs if it holds ANY searched term (the cheap test
    before counting is `any`, not `all`), so a note whose terms are on different lines still
    has a snippet."""
    write_note(vault, "Memoria/separadas.md", "solo zorvex aquí\nnada más\nsolo quilmar allí")
    (row,) = rows(search(vault, "zorvex quilmar"))
    assert row.endswith(": solo zorvex aquí")


def test_the_matches_of_a_row_do_not_count_the_path_extra(vault):
    """Review of #81, M20: `<matches>` is how often the note holds the terms (its path once
    and its text), never the extra weight given to the path's words for the order."""
    write_note(vault, "Memoria/zorvex.md", "zorvex una vez")
    (row,) = rows(search(vault, "zorvex"))
    assert ") 2: " in row, row


# -- captures and curated notes --------------------------------------------------------------------


def test_a_long_capture_repeating_a_word_does_not_beat_a_short_lesson(vault):
    """The old order was raw occurrences, then newest first: a long capture that repeats a
    word buried the lesson that answers it."""
    write_note(vault, "Lecciones/2026-11-20-leccion.md", "# Cuidado\n\nusar zorvex con cuidado",
               updated="2026-11-20")
    write_capture(vault, "## Mensaje\n" + "zorvex y otras cosas del día " * 10
                  + "relleno " * 120)
    assert paths(search(vault, "zorvex"))[0] == "Lecciones/2026-11-20-leccion.md"


def _item(relative: str, *, captured: bool, length: int, updated: str = "2026-11-01"):
    note = SimpleNamespace(relative=relative, updated=updated)
    return tools._Visible(note, False, captured, length, {"zorvex": 1}, 1)


def test_a_capture_counts_three_quarters():
    """D3, on the ranking alone: a capture a bit shorter than a curated note (so a bit more
    relevant on its own) still goes after it."""
    curated = _item("Memoria/curada.md", captured=False, length=100)
    capture_item = _item("projects/p/sessions/harness/c.md", captured=True, length=60)
    ranked = tools._rank([capture_item, curated], ("zorvex",), {"zorvex": 1.0})
    assert [item for _, item in ranked] == [curated, capture_item]


def test_on_an_exact_tie_the_capture_goes_after(monkeypatch):
    """D3's tie-break, with the weight set to 1 so that the scores tie exactly: the capture
    goes after the curated note even though it is newer and first by path."""
    monkeypatch.setattr(tools, "CAPTURE_WEIGHT", 1.0)
    curated = _item("Memoria/z.md", captured=False, length=50, updated="2026-01-01")
    capture_item = _item("Memoria/a.md", captured=True, length=50, updated="2026-12-01")
    ranked = tools._rank([capture_item, curated], ("zorvex",), {"zorvex": 1.0})
    assert ranked[0][0] == ranked[1][0]
    assert [item for _, item in ranked] == [curated, capture_item]


def test_on_equal_relevance_a_curated_note_goes_before_a_capture(vault):
    """Same text, newer capture: the curated note still goes first."""
    write_note(vault, "Memoria/curada.md", "quilmar zorvex", updated="2026-01-01")
    capture_path = write_capture(vault, "quilmar zorvex")
    found = paths(search(vault, "quilmar zorvex"))
    assert found.index("Memoria/curada.md") < found.index(capture_path)


def test_a_capture_that_is_clearly_better_still_wins(vault):
    """The penalty is bounded: a capture that holds every term beats a note with one."""
    write_note(vault, "Memoria/parcial.md", "quilmar " + "relleno " * 10)
    capture_path = write_capture(vault, "quilmar zorvex brandel tusk")
    assert paths(search(vault, "quilmar zorvex brandel tusk"))[0] == capture_path


def test_ties_are_ordered_by_date_then_path(vault):
    write_note(vault, "Memoria/b.md", "zorvex", updated="2026-11-01")
    write_note(vault, "Memoria/a.md", "zorvex", updated="2026-11-01")
    write_note(vault, "Memoria/c.md", "zorvex", updated="2026-11-05")
    found = paths(search(vault, "zorvex"))
    assert found == ["Memoria/c.md", "Memoria/a.md", "Memoria/b.md"]
    assert paths(search(vault, "zorvex")) == found  # the same every time


# -- more terms: key words, synonyms and the translation in one call --------------------------------


def test_synonyms_and_translation_are_searched_with_the_terms(vault):
    """The question in English, the lesson in Spanish: the translation finds it."""
    write_note(vault, "Lecciones/2026-11-20-rutas.md",
               "En Windows una ruta demasiado larga falla aunque el fichero exista.")
    alone = search(vault, "path too long", synonyms="long path limit")
    assert "Lecciones/2026-11-20-rutas.md" not in paths(alone)
    answer = search(vault, "path too long", synonyms="long path limit",
                    translation="ruta demasiado larga")
    assert answer.code == tools.OK
    assert paths(answer)[0] == "Lecciones/2026-11-20-rutas.md"


def test_the_three_fields_together_take_up_to_the_word_limit(vault):
    words = [f"w{n:02d}" for n in range(tools.SEARCH_MAX_TERMS)]
    third = len(words) // 3
    answer = search(vault, " ".join(words[:third]), synonyms=" ".join(words[third:2 * third]),
                    translation=" ".join(words[2 * third:]))
    assert answer.code == tools.OK


@pytest.mark.parametrize("given", [
    {"terms": " ".join(f"w{n:02d}" for n in range(16)),
     "synonyms": " ".join(f"v{n:02d}" for n in range(tools.SEARCH_MAX_TERMS - 15))},
    {"terms": "zorvex", "synonyms": "x" * (tools.TERMS_MAX_CHARS + 1)},
    {"terms": "zorvex", "translation": "x" * (tools.TERMS_MAX_CHARS + 1)},
    {"terms": "zorvex", "synonyms": 7},
    {"terms": "", "synonyms": "zorvex"},
    {"terms": "--- ..."},  # no word at all
])
def test_bad_fields_are_refused_before_the_walk(vault, given, monkeypatch):
    monkeypatch.setattr(tools, "walk_vault", lambda *_: pytest.fail("the vault was walked"))
    terms = given.pop("terms")
    answer = search(vault, terms, **given)
    assert answer.code == "bad_arguments" and answer.results == 0


def test_the_server_passes_synonyms_and_translation(vault):
    """The table's call, as a plan's step reaches it."""
    write_note(vault, "Memoria/solo-sinonimo.md", "quilmar")
    write_note(vault, "Memoria/solo-traduccion.md", "brandel")
    answer = run_tool(vault, "search", {"terms": "zorvex", "synonyms": "quilmar",
                                        "translation": "brandel"})
    assert answer.code == tools.OK
    assert {"Memoria/solo-sinonimo.md", "Memoria/solo-traduccion.md"} <= set(paths(answer))


def test_every_argument_of_the_search_is_still_bounded():
    """The rule of code-mode A3-12: a read runs by rule only when no argument is free text."""
    entry = TOOLS["search"]
    assert free_argument(entry) is None and entry.auto_read
    assert set(entry.arguments) == {"terms", "synonyms", "translation", "limit"}
    for name in ("terms", "synonyms", "translation"):
        assert entry.arguments[name].max_length == tools.TERMS_MAX_CHARS <= 64
        assert entry.arguments[name].pattern == tools.TERMS_PATTERN


def test_the_instructions_state_the_caps_the_search_refuses_past():
    """Review of #81, item 6: the rule asks for the question in `terms`; a longer one is
    refused and costs a turn, so the rule says the caps and to send key words then."""
    from harness.memory.recall import MEMORY_RULE_TOOLS

    assert f"{tools.TERMS_MAX_CHARS} caracteres por campo" in MEMORY_RULE_TOOLS
    assert f"{tools.SEARCH_MAX_TERMS} palabras en total" in MEMORY_RULE_TOOLS
    assert "palabras clave si no cabe" in MEMORY_RULE_TOOLS


# -- nothing hidden moves what is shown ------------------------------------------------------------


def _ranked_pair(vault):
    """Two visible notes that tie on their own: the first by path goes first. A hidden note
    holding `zorvex` would lower that word's weight, and swap them, if it were counted."""
    write_note(vault, "Memoria/rank-a.md", "zorvex " + "relleno " * 4)
    write_note(vault, "Memoria/rank-b.md", "quilmar " + "relleno " * 4)


def _hide(vault, how):
    """A note the search must not show, holding `zorvex` many times and long; the options the
    search gets."""
    body = "zorvex " * 40 + "relleno " * 400
    if how == "denied-name":
        write_note(vault, "Memoria/credenciales-zorvex.md", body)
        return {}
    if how == "archive":
        write_note(vault, "Memoria/Archivo/2026-02-01-zorvex.md", body)
        return {}
    if how == "preferences-off":
        _, data = owner_note(vault, ("zorvex " * 30).strip())
        return {"provenance": Applied(data), "prefs_off": True}
    if how == "own-session-capture":
        write_capture(vault, body)
        return {"session_id": SESSION}
    raise AssertionError(how)


@pytest.mark.parametrize("how", ["denied-name", "archive", "preferences-off",
                                 "own-session-capture"])
def test_a_hidden_note_changes_neither_the_order_nor_the_rows(vault, how):
    """The corpus figures of BM25 (how many notes hold a word, their average length) are
    counted only over the notes the search may show: the rows with a hidden note and without
    it are the same, byte for byte, and only the header's counts say it was there."""
    _ranked_pair(vault)
    options = {"provenance": Applied()} if how == "preferences-off" else {}
    before = search(vault, "zorvex quilmar", **options)
    assert paths(before)[:2] == ["Memoria/rank-a.md", "Memoria/rank-b.md"]
    options = _hide(vault, how)
    after = search(vault, "zorvex quilmar", **options)
    assert rows(after) == rows(before)
    assert after.text.split("\n")[1:] == before.text.split("\n")[1:]
    head = re.sub(r", \d+ (preference|capture)\(s\)[^,]*", "", after.text.split("\n")[0])
    head = re.sub(r"\d+ entr(y|ies) skipped", "", head)
    assert head == re.sub(r"\d+ entr(y|ies) skipped", "", before.text.split("\n")[0])


def test_at_the_capture_cap_a_hidden_capture_still_takes_a_slot(vault, monkeypatch):
    """Review of #81, item 2 (the exception, pinned as it is): the walk keeps the newest
    CAPTURE_WALK_MAX captures by name before any is read, so a capture of the session in
    course (hidden, its session is only in its frontmatter) or a secret-named file in a
    capture folder takes one of those places and an older visible capture is left out. The
    tail says how many were left out. Excluding them would mean opening files the walk never
    opens; the order of the notes that are searched is still not moved (D4)."""
    from harness.memory import paths as vault_paths

    monkeypatch.setattr(vault_paths, "CAPTURE_WALK_MAX", 3)
    for day in (10, 11, 12):
        write_capture(vault, f"quilmar captura {day}", moment=datetime(2026, 11, day, 12),
                      n=day, session="0190a000-0000-7000-8000-0000000000bb")
    other = {"session_id": "0190a000-0000-7000-8000-0000000000cc"}
    assert len(rows(search(vault, "quilmar", **other))) == 3
    write_capture(vault, "nada que ver", moment=datetime(2026, 11, 20, 12), n=20)
    answer = search(vault, "quilmar", session_id=SESSION)
    assert len(rows(answer)) == 2
    assert "1 older capture(s) left out" in answer.text
    assert "1 capture(s) of this session left out" in answer.text


@pytest.mark.parametrize("how", ["secret-name", "work-folder-name", "preferences-off"])
def test_at_the_file_cap_a_hidden_note_still_takes_a_slot(vault, monkeypatch, how):
    """The same at the walk's file cap (second review of #81): any note the walk accepts and
    the search then hides (a secret's name, a name on the work folder's closed list, a
    checked preference with `/recall prefs off`) uses one of the WALK_MAX_FILES places, so a
    visible note after it in the walk is left out; the tail says the walk stopped."""
    from functools import partial

    from harness.memory import paths as vault_paths

    root = vault.parent / "pequeno"
    for n in range(3):
        write_note(root, f"z/nota-{n}.md", "zorvex")  # walked after the root and `A…`, `M…`
    monkeypatch.setattr(tools, "walk_vault", partial(vault_paths.walk_vault, max_files=3))
    options = {"provenance": Applied()} if how == "preferences-off" else {}
    assert len(rows(search(root, "zorvex", **options))) == 3
    if how == "secret-name":
        write_note(root, "0-password.md", "nada")
    elif how == "work-folder-name":
        write_note(root, "A/credentials.md", "nada")
    else:
        _, data = owner_note(root, "una preferencia cualquiera")
        options = {"provenance": Applied(data), "prefs_off": True}
    answer = search(root, "zorvex", **options)
    assert len(rows(answer)) == 2
    assert "[the vault walk stopped at" in answer.text


# -- cost: linear, bounded ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "a" * 1_000_000,  # one word with no end
    "a-" * 500_000,  # an identifier that never closes
    "a." * 250_000 + "b" * 500_000,
    "á" * 500_000 + "-",
])
@pytest.mark.serial
def test_the_words_of_a_huge_line_are_found_in_linear_time(text):
    """No regular expression that backtracks over a long run (the credential detector had
    one): a megabyte of the worst shapes is read in well under the bound."""
    started = time.perf_counter()
    words = ("a", "a-a", "b", "a.b")
    finders = {word: tools._identifier(word) for word in ("a-a", "a.b")}
    tools._held(tools._fold(text, tools._FoldTable()), words, finders)
    assert time.perf_counter() - started < 5.0


@pytest.mark.serial
def test_a_search_over_two_thousand_notes_stays_within_its_bound(tmp_path):
    root = tmp_path / "grande"
    for n in range(2_000):
        write_note(root, f"Memoria/n-{n:04d}.md",
                   f"# Nota {n}\n\nla configuración del proxy número {n} " + "relleno " * 40)
    started = time.perf_counter()
    answer = tools.search_notes(root, "configuracion proxy", denied=denied)
    assert answer.code == tools.OK and answer.results == tools.SEARCH_DEFAULT_LIMIT
    assert time.perf_counter() - started < 20.0  # measured ≈0.3 s on the development Mac


class _Counting:
    """A snippet's `weigh` that counts its calls: each line holding `zz` weighs 1."""

    def __init__(self):
        self.calls = 0

    def __call__(self, line: str) -> float:
        self.calls += 1
        return float(line.count("zz"))


def test_the_snippet_stops_at_a_line_that_weighs_as_much_as_the_note():
    """Review of #81, item 3: once a line holds every term the note holds, no later line can
    weigh more; the rest of the note is not weighed."""
    from harness.memory.search import _snippet

    weigh = _Counting()
    snippet, _ = _snippet("zz\n" * 300_000, ("zz",), weigh, 1.0)
    assert snippet == "zz" and weigh.calls == 1


def test_the_snippet_weighs_a_bounded_number_of_lines():
    """When no line reaches the note's weight (here the best line is the last one), at most
    SNIPPET_WEIGHED_LINES lines with a term are weighed: the first heaviest of those."""
    from harness.memory.search import SNIPPET_WEIGHED_LINES, _snippet

    weigh = _Counting()
    snippet, _ = _snippet("zz\n" * 300_000 + "zz zz", ("zz",), weigh, 2.0)
    assert snippet == "zz" and weigh.calls == SNIPPET_WEIGHED_LINES


@pytest.mark.serial
def test_a_search_over_notes_of_many_lines_stays_within_its_bound(tmp_path):
    """Review of #81, item 3: four notes of 330 000 lines each, every line with the term and
    the best line last (measured 1.1 s on the development Mac; 0.9 s with the old search)."""
    from harness.memory.paths import FILE_MAX_BYTES

    root = tmp_path / "lineas"
    for n in range(4):
        note = write_note(root, f"Memoria/n{n}.md", "zz\n" * 330_000 + "zz qq")
        # `\n` line ends on every platform: written in text mode, Windows made them `\r\n`, and
        # each note grew past the reader's bound and was skipped (CI on windows-latest, #82).
        note.write_text(note.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        assert note.stat().st_size <= FILE_MAX_BYTES
    started = time.perf_counter()
    answer = tools.search_notes(root, "zz qq", denied=denied)
    assert answer.results == 4
    assert time.perf_counter() - started < 5.0


# -- a small deterministic benchmark (invented notes and questions) -----------------------------------

BENCH_NOTES = {
    "Lecciones/2026-07-03-rutas-largas.md":
        "# Rutas largas en Windows\n\nUna ruta de más de 260 caracteres falla con "
        "FileNotFoundError aunque el fichero exista.",
    "Lecciones/2026-08-02-redactar-y-cortar.md":
        "# Redactar antes de recortar\n\nSi se corta la línea antes de redactar, media "
        "credencial queda a la vista.",
    "Decisiones/2026-08-20-wal.md":
        "# Modo WAL\n\nSe activa journal_mode=WAL para que varias terminales lean a la vez.",
    "Lecciones/2026-11-25-busqueda-sin-tildes.md":
        "# La búsqueda y las tildes\n\nBuscar sin tilde no encontraba la configuración.",
}
BENCH = [  # (terms, synonyms, translation, the note that answers)
    ("windows path too long", "", "ruta larga", "Lecciones/2026-07-03-rutas-largas.md"),
    ("orden redactar cortar", "recortar ocultar", "redact truncate",
     "Lecciones/2026-08-02-redactar-y-cortar.md"),
    ("terminales base datos", "consolas concurrencia", "journal mode WAL",
     "Decisiones/2026-08-20-wal.md"),
    ("busqueda tildes configuracion", "", "search accents",
     "Lecciones/2026-11-25-busqueda-sin-tildes.md"),
]


@pytest.mark.parametrize(("terms", "synonyms", "translation", "target"), BENCH)
def test_the_invented_benchmark_finds_each_answer_first(vault, terms, synonyms, translation,
                                                         target):
    for relative, body in BENCH_NOTES.items():
        write_note(vault, relative, body)
    for n in range(5):  # captures that name the same words without the answer
        first = terms.split()[n % 2]  # one of the words, never the answer
        write_capture(vault, f"## Mensaje\nrevisa {first} otra vez " + "relleno " * 30, n=n + 1,
                      session=f"0190a000-0000-7000-8000-0000000000{n:02d}")
    answer = search(vault, terms, synonyms=synonyms or None, translation=translation or None)
    assert paths(answer)[0] == target
