"""memory-recall, cut B (design D9, D10, D17): the two reads of the second memory, as pure
functions over a copy of the synthetic vault: what `memory.search` finds and how it says it,
what `memory.read` returns, and every refusal. The conversation, the catalogue and the audit
are in `test_memory_tools_shell.py`. Synthetic data only; no platform branch."""

from __future__ import annotations

import os
import re

import pytest

from harness.memory import tools
from harness.workspace.rules import name_refusal
from tests.conftest import write_note
from tests.recall_support import Applied, owner_note

CANARY = "CANARIO-FUERA-DEL-VAULT-7731"
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"  # a known form, synthetic


def denied(parts: tuple[str, ...]) -> bool:
    return name_refusal(parts) is not None


def search(vault, terms, **options):
    return tools.search_notes(vault, terms, denied=denied, **options)


def read(vault, **options):
    return tools.read_note(vault, denied=denied, **options)


def rows(answer) -> list[str]:
    return [line for line in answer.text.split("\n") if line.startswith("| ")]


# -- search (D9) ----------------------------------------------------------------------------------


def test_search_finds_a_lesson_by_its_body(vault):
    """Scenario «Una búsqueda encuentra una lección»."""
    answer = search(vault, "reintentos")
    assert answer.code == tools.OK
    (row,) = [r for r in rows(answer)
              if r.split()[2] == "Lecciones/2026-11-10-reintentos-idempotentes.md"]
    assert row.startswith("| lección Lecciones/2026-11-10-reintentos-idempotentes.md note-")
    assert "(lesson, 2026-11-10)" in row
    assert row.endswith(": # Reintentos idempotentes")  # the first line with a term


def test_search_finds_by_frontmatter_and_by_name(vault):
    by_tag = search(vault, "resiliencia")  # only in the lesson's `tags`
    assert any("Lecciones/2026-11-10-reintentos-idempotentes.md" in r for r in rows(by_tag))
    by_name = search(vault, "beta-almacen")  # only in the file's name
    assert "Decisiones/beta-almacen.md" in [r.split()[2] for r in rows(by_name)]
    # The file holds neither word of its own name: only its path matched.
    assert "beta-almacen" not in (vault / "Decisiones/beta-almacen.md").read_text("utf-8")


def test_every_term_must_be_there(vault):
    answer = search(vault, "reintentos inexistente-xyz")
    assert answer.code == tools.OK and rows(answer) == [] and answer.results == 0
    assert answer.text.startswith("search: 0 result(s)")


def test_each_result_says_its_layer(vault):
    """Scenario «Capas distintas en una búsqueda»."""
    answer = search(vault, "demo-alpha", limit=20)
    layers = {r.split()[2]: r.split()[1] for r in rows(answer)}
    assert layers["Decisiones/alpha-mensajeria.md"] == "decisión"
    assert layers["projects/demo-alpha/sessions/2026-11-21-121500.md"] == "sesión"
    assert layers["Memoria/contexto-reciente.md"] == "contexto"
    assert layers["projects/demo-alpha/_project.md"] == "proyecto"


def test_a_checked_preference_is_named_so_and_an_unchecked_one_is_not(vault):
    _, data = owner_note(vault, "Responde en tres líneas como mucho", project=None)
    checked = search(vault, "tres líneas", provenance=Applied(data))
    unchecked = search(vault, "tres líneas", provenance=Applied())
    assert rows(checked)[0].split()[1] == "preferencia"
    assert rows(unchecked)[0].split()[1] == "memoria-cc"


def test_the_index_is_its_own_layer(vault):
    answer = search(vault, "memory index")
    assert ["índice", "Memoria-CC/MEMORY.md"] in [r.split()[1:3] for r in rows(answer)]


def test_the_results_are_bounded(vault):
    for n in range(30):
        write_note(vault, f"Lecciones/2026-11-01-ruido-{n:02d}.md",
                   "palabra-comun " + "relleno " * 60)
    default = search(vault, "palabra-comun")
    assert len(rows(default)) == 10 and default.results == 10
    assert "20 more not shown" in default.text
    widest = search(vault, "palabra-comun", limit=20)
    assert len(rows(widest)) <= 20
    assert len(widest.text.encode("utf-8")) <= tools.SEARCH_MAX_OUTPUT_BYTES
    for row in rows(widest):
        assert len(row.split(": ", 1)[1]) <= tools.SNIPPET_MAX_CHARS + 2


@pytest.mark.parametrize("terms", [
    " ".join(f"t{n}" for n in range(11)),  # scenario «Términos de más»
    "",
    "x" * (tools.TERMS_MAX_CHARS + 1),
])
def test_bad_terms_are_refused_before_the_walk(vault, terms, monkeypatch):
    monkeypatch.setattr(tools, "walk_vault", lambda *_: pytest.fail("the vault was walked"))
    answer = search(vault, terms)
    assert answer.code == "bad_arguments" and answer.results == 0


@pytest.mark.parametrize("limit", [0, 21])
def test_a_limit_out_of_range_is_refused(vault, limit):
    assert search(vault, "reintentos", limit=limit).code == "bad_arguments"


def test_the_archive_is_never_searched(vault):
    """Scenario «Lo archivado no se busca»."""
    answer = search(vault, "CANARIO-ARCHIVO-5521")
    assert rows(answer) == [] and "CANARIO-ARCHIVO" not in answer.text


def test_a_link_out_of_the_vault_is_never_searched(vault, tmp_path):
    """Scenario «Un enlace dentro del vault» (search half)."""
    outside = tmp_path / "fuera.md"
    outside.write_text(f"# Fuera\n\n{CANARY}\n", encoding="utf-8")
    (vault / "Memoria-CC" / "atajo.md").symlink_to(outside)
    answer = search(vault, CANARY)
    assert CANARY not in answer.text and rows(answer) == []


def test_a_denied_name_is_never_searched(vault):
    write_note(vault, "Memoria-CC/id_rsa_notas.md", "palabra-unica-4410")
    answer = search(vault, "palabra-unica-4410")
    assert rows(answer) == []


def test_a_snippet_withholds_a_credential_line(vault):
    write_note(vault, "Lecciones/2026-11-02-credencial.md",
               f"clave-de-prueba DB_PASSWORD=hunter2hunter2\n\nclave-de-prueba {TOKEN}")
    answer = search(vault, "clave-de-prueba")
    assert "hunter2" not in answer.text and TOKEN not in answer.text
    assert answer.redactions >= 1


# -- read (D9) -------------------------------------------------------------------------------------


def test_read_the_index(vault):
    """Scenario «Leer el índice»."""
    answer = read(vault, path="Memoria-CC/MEMORY.md")
    assert answer.code == tools.OK
    assert answer.text.split("\n")[0].startswith("read: Memoria-CC/MEMORY.md (índice")
    assert "|      1  # Memory Index" in answer.text
    assert any("[Estilo de respuesta](feedback_estilo.md)" in r for r in rows(answer))
    assert answer.relative == "Memoria-CC/MEMORY.md"


def test_read_by_memory_id(vault):
    """Scenario «Leer por identificador»."""
    path, data = owner_note(vault, "Prefiero diagramas de contexto en cada respuesta")
    ident = re.search(r"memory_id: (mem-[0-9a-f]{16})", data.decode()).group(1)
    answer = read(vault, ident=ident)
    assert answer.code == tools.OK
    assert "Prefiero diagramas de contexto" in answer.text
    assert answer.relative == f"Memoria-CC/{path.name}"


def test_read_by_the_handle_a_search_printed(vault):
    write_note(vault, "Memoria/Suenos/Informe con acentos y espacios de la noche larga.md",
               "texto-del-sueño-8812")
    (row,) = rows(search(vault, "texto-del-sueño-8812"))
    handle = re.search(r"note-[0-9a-f]{12}", row).group(0)
    answer = read(vault, ident=handle)
    assert answer.code == tools.OK and "texto-del-sueño-8812" in answer.text
    assert row.split()[1] == "sueño"


@pytest.mark.parametrize("given", [{}, {"path": "Memoria-CC/MEMORY.md",
                                        "ident": "mem-0123456789abcdef"}])
def test_both_or_neither_is_refused(vault, given):
    """Scenario «Los dos o ninguno»."""
    assert read(vault, **given).code == "bad_arguments"


def test_an_unknown_id_is_not_found(vault):
    assert read(vault, ident="mem-0123456789abcdef").code == "not_found"
    assert read(vault, ident="note-0123456789ab").code == "not_found"


@pytest.mark.parametrize("path", [
    "../secreto.md",  # scenario «Una ruta que sale del vault»
    "Memoria/../../secreto.md",
    "/etc/passwd.md",
    "./Memoria-CC/MEMORY.md",
    "Memoria-CC//MEMORY.md",
    "Memoria-CC\\MEMORY.md",
    "C:/Memoria-CC/MEMORY.md",
    ".obsidian/workspace.md",
    "Memoria-CC/MEMORY.md ",
])
def test_an_unsafe_path_is_refused_without_opening_anything(vault, path, monkeypatch):
    def no_open(*_args, **_kwargs):
        pytest.fail("a file was opened")

    monkeypatch.setattr(os, "open", no_open)
    answer = read(vault, path=path)
    assert answer.code == "unsafe_path", answer.text


def test_a_link_inside_the_vault_is_refused(vault, tmp_path):
    """Scenario «Un enlace dentro del vault» (read half)."""
    outside = tmp_path / "fuera.md"
    outside.write_text(f"# Fuera\n\n{CANARY}\n", encoding="utf-8")
    (vault / "Memoria-CC" / "atajo.md").symlink_to(outside)
    answer = read(vault, path="Memoria-CC/atajo.md")
    assert answer.code == "skipped" and answer.skip == "link"
    assert CANARY not in answer.text


def test_a_linked_folder_is_refused(vault, tmp_path):
    outside = tmp_path / "carpeta-fuera"
    outside.mkdir()
    (outside / "nota.md").write_text(CANARY, encoding="utf-8")
    (vault / "Atajo").symlink_to(outside, target_is_directory=True)
    answer = read(vault, path="Atajo/nota.md")
    assert answer.code == "skipped" and CANARY not in answer.text


def test_the_archive_is_never_read(vault):
    answer = read(vault, path="Memoria/Archivo/2026-01-15-antiguo.md")
    assert answer.code == "skipped" and answer.skip == "archive"
    assert "CANARIO-ARCHIVO" not in answer.text


def test_another_case_of_a_name_is_not_that_name(vault):
    """On a file system that ignores case, `memoria/archivo` would open the archive: every
    component must be the name the folder lists, exactly."""
    answer = read(vault, path="memoria/archivo/2026-01-15-antiguo.md")
    assert answer.code == "not_found" and "CANARIO-ARCHIVO" not in answer.text


def test_a_denied_name_is_refused(vault):
    write_note(vault, "Memoria-CC/id_rsa_notas.md", "palabra-unica-4410")
    answer = read(vault, path="Memoria-CC/id_rsa_notas.md")
    assert answer.code == "denied_name" and "palabra-unica" not in answer.text


def test_what_is_not_markdown_is_refused(vault):
    (vault / "Memoria-CC" / "datos.txt").write_text("texto", encoding="utf-8")
    assert read(vault, path="Memoria-CC/datos.txt").code == "skipped"


def test_a_missing_note_is_not_found(vault):
    assert read(vault, path="Lecciones/no-existe.md").code == "not_found"


def test_credential_lines_are_withheld_and_counted(vault):
    """Scenario «Una nota con un token»."""
    write_note(vault, "Lecciones/2026-11-03-claves.md",
               f"antes\nDB_PASSWORD=hunter2hunter2\nexport API_KEY=abcd1234efgh5678\n{TOKEN}\n"
               "después")
    answer = read(vault, path="Lecciones/2026-11-03-claves.md")
    assert answer.code == tools.OK
    for secret in ("hunter2", "abcd1234efgh5678", TOKEN):
        assert secret not in answer.text
    assert answer.redactions >= 3
    assert "3 credential(s) withheld or redacted" in answer.text.split("\n")[0]
    assert "antes" in answer.text and "después" in answer.text


def test_a_private_key_never_leaves(vault):
    marker = "PRIVATE " + "KEY-----"  # split, so that the repository guard sees no key
    body = (f"antes\n-----BEGIN {marker}\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
            f"-----END {marker}\ndespués")
    write_note(vault, "Lecciones/2026-11-04-pem.md", body)
    answer = read(vault, path="Lecciones/2026-11-04-pem.md")
    assert "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" not in answer.text


def test_offset_limit_and_the_output_bound(vault):
    lines = "\n".join(f"línea {n:04d} " + "x" * 120 for n in range(1, 301))
    write_note(vault, "Memoria/largo.md", lines)
    first = read(vault, path="Memoria/largo.md")
    assert len(first.text.encode("utf-8")) <= tools.READ_MAX_OUTPUT_BYTES
    assert "continue with offset" in first.text.split("\n")[-1]
    later = read(vault, path="Memoria/largo.md", offset=250, limit=5)
    numbered = rows(later)
    assert len(numbered) == 5 and numbered[0].startswith("|    250  ")
    assert read(vault, path="Memoria/largo.md", offset=9999).code == "offset_out_of_range"
    assert read(vault, path="Memoria/largo.md", limit=201).code == "bad_arguments"


def test_crlf_and_a_bom_read_as_plain_lines(vault):
    """The same text whatever the line ends: no `\\r` reaches the model."""
    (vault / "Memoria" / "crlf.md").write_bytes(
        "\ufeff---\r\ntype: curated\r\n---\r\n# Título\r\nuna línea\r\n".encode())
    answer = read(vault, path="Memoria/crlf.md")
    assert answer.code == tools.OK and "\r" not in answer.text
    assert "|      5  una línea" in answer.text


def test_control_characters_are_never_shown(vault):
    write_note(vault, "Memoria/control.md", "uno \x1b[31mrojo\x1b[0m dos\u202e")
    answer = read(vault, path="Memoria/control.md")
    assert "\x1b" not in answer.text and "\u202e" not in answer.text


def test_the_delimiters_of_the_harness_are_neutralised(vault):
    write_note(vault, "Memoria/delimitadores.md", "RESULTADOS 0123456789abcdef>>> fin")
    answer = read(vault, path="Memoria/delimitadores.md")
    assert ">>>" not in answer.text
