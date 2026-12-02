"""memory-recall, cut B (design D9, D10, D17): the two reads of the second memory, as pure
functions over a copy of the synthetic vault: what `memory.search` finds and how it says it,
what `memory.read` returns, and every refusal. The conversation, the catalogue and the audit
are in `test_memory_tools_shell.py`. Synthetic data only; no platform branch."""

from __future__ import annotations

import os
import re

import pytest

from harness.memory import tools
from harness.memory.paths import SKIP_HARD_LINK, SkippedRead, VaultFile, WalkResult, read_vault_file
from harness.memory_server import denied
from tests.conftest import write_note
from tests.recall_support import Applied, owner_note

CANARY = "CANARIO-FUERA-DEL-VAULT-7731"
TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"  # a known form, synthetic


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


def test_no_term_in_the_vault_finds_nothing(vault):
    """memory-search-ranking: any term counts (`test_memory_search_ranking.py`); a search
    where no term is in the vault is still empty."""
    answer = search(vault, "inexistente-xyz otro-inexistente-9")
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
    # scenario «Términos de más» (memory-search-ranking: the limit is SEARCH_MAX_TERMS words
    # in the three fields together; 32 one-letter words fit in 64 characters)
    " ".join("abcdefghijklmnopqrstuvwxyz0123456789"[:tools.SEARCH_MAX_TERMS + 1]),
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
    write_note(vault, "Lecciones/2026-11-02-retencion.md",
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
    write_note(vault, "Lecciones/2026-11-03-lineas-retenidas.md",
               f"antes\nDB_PASSWORD=hunter2hunter2\nexport API_KEY=abcd1234efgh5678\n{TOKEN}\n"
               "después")
    answer = read(vault, path="Lecciones/2026-11-03-lineas-retenidas.md")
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


# -- independent review of #73 ---------------------------------------------------------------------

SECRET_NAMES = ["Memoria/credentials.md", "Memoria/secrets.md", "Memoria/server.key.md",
                "Memoria/Contraseñas-wifi.md", "Memoria/PASSWORDS.md", "Memoria/cert.pem.md",
                "Memoria/Secretos/nota.md", "Memoria/id_ed25519.md"]


@pytest.mark.parametrize("relative", SECRET_NAMES)
def test_a_vault_name_of_secrets_is_never_searched_or_read(vault, relative):
    """M1 and M4a: by name, the same rule on the three routes: search, read by path and
    read by the note- id (its handle), whatever the case of the name."""
    write_note(vault, relative, "valor-secreto-6631")
    found = search(vault, "valor-secreto-6631")
    assert found.code == tools.OK and rows(found) == [] and "valor-secreto" not in found.text
    by_path = read(vault, path=relative)
    assert by_path.code == "denied_name" and "valor-secreto" not in by_path.text
    by_id = read(vault, ident=tools.handle(relative))
    assert by_id.code == "denied_name" and "valor-secreto" not in by_id.text


LOOK_ALIKES = [
    "Memoria/Mis contraseñas.md", "Memoria/my-credentials.md", "Memoria/aws-credentials.md",
    "Memoria/api-keys.md", "Memoria/tokens.md", "Memoria/API_KEY notas.md",
    "Memoria/сredentials.md",  # Cyrillic с
    "Memoria/ｃredentials.md",  # full-width c
    "Memoria/ｔｏｋｅｎｓ.md",  # all full-width: only NFKC folds it
    "Memoria/cre​dentials.md",  # zero-width space
    "Memoria/server.key .md", "Memoria/server.key..md", "Memoria/server.key.md.md",
]


@pytest.mark.parametrize("relative", LOOK_ALIKES)
def test_a_secret_name_in_any_spelling_is_never_searched_or_read(vault, relative):
    """Second review of #73, N1: the words anywhere in the name, after NFKC, case folding,
    without invisible characters and around the extensions; a name mixing Latin with
    another script's letters is refused too."""
    write_note(vault, relative, "valor-secreto-6631")
    assert (vault / relative).exists()
    found = search(vault, "valor-secreto-6631")
    assert rows(found) == [] and "valor-secreto" not in found.text
    by_id = read(vault, ident=tools.handle(relative))
    assert by_id.code == "denied_name" and "valor-secreto" not in by_id.text
    if len(relative) <= tools.PATH_MAX_CHARS and tools._PATH_RE.fullmatch(relative):
        by_path = read(vault, path=relative)
        assert by_path.code in ("denied_name", "unsafe_path")
        assert "valor-secreto" not in by_path.text


@pytest.mark.parametrize("relative", ["Memoria/perfil.md", "Lecciones/2026-11-10-reintentos-idempotentes.md",
                                      "Memoria/Москва.md", "Memoria/café — notas.md"])
def test_ordinary_names_are_still_read(vault, relative):
    if not (vault / relative).exists():
        write_note(vault, relative, "texto-normal-1180")
    assert read(vault, ident=tools.handle(relative)).code == tools.OK


# -- the secret-name rule, closed and refined (owner's decision of 2026-11-30, D17) ----------------

MEM_ID = "mem-00112233aabbccdd"

# Each must be refused as a file name and as a folder name, on every route. The lists say what
# `develop` at e358503 did with them (before the rule was refined).
# Read at e358503, refused now.
GAPS = [
    "sécret.md", "crédentials.md", "pässword.md",  # an accent inside the word
    "Mis sécrets.md", "Mis sêcrets.md",  # ... inside a word of a longer name, any accent
    "Mis se⃝crets.md",  # an enclosing mark (category Me) inside the word
    "pass+word.md", "pass(word).md", "pass,word.md", "pass~word.md", "pass'word.md",
    "pass·word.md", "pass–word.md",  # separators other than blank, dot, - and _
    "credenciales.md", "Mis credenciales.md", "claves.md", "llaves-ssh.md", "pin-banco.md",
    "pin1234.md",  # digits next to a short word still refuse it
    "Clave wifi.md", "clave-banco.md", "clave.md", "llave ssh.md", "llave.md", "pines.md",
    # all in Greek capitals that look like Latin ones (re-review of #74)
    "\u03a4\u039f\u039a\u0395\u039d.md",  # ΤΟΚΕΝ, all Greek
    "\u03a1\u0399\u039d.md",  # ΡΙΝ
    "\u0391\u03a1\u0399\u039a\u0395\u03a5.md",  # ΑΡΙΚΕΥ
]

# Refused at e358503 and still refused, now by the word rule's table.
STILL_REFUSED = [
    "Mis contraseñas.md", "Mis contrasen\u0303as.md",  # NFC and NFD
    "contrasenya.md", "Mi contrasenya.md",  # the Catalan-style spelling
    "p.a.s.s.w.o.r.d.md", "s-e-c-r-e-t.md", "pass word.md", "api-key.md", "api_key.md",
    "dbpassword.md", "Secretos.md", "secreto.md", "secretas.md", "secret-notas.md",
    "secret2.md", "API-Token.md",
    # camelCase and a word glued in front (the independent review of #74, A1)
    "clientSecret.md", "SecretKey.md", "secretkey.md", "AccessToken.md", "accessToken.md",
    "apiToken.md", "authToken.md", "jwtsecret.md", "appsecret.md", "sharedsecret.md",
    "supersecret.md", "mySecretNotes.md", "MySecrets.md", "myTokens.md", "topsecret.md",
    "mistokens.md",
    "pass日word.md",  # another script's letters inside the word are removed
    "сredentials.md",  # Cyrillic с
    "tоken.md", "tокеn.md",  # Cyrillic о; о, к and е
    "sеcret.md",  # Cyrillic е
    "ѕесrеt.md",  # four Cyrillic look-alikes: only the table of look-alikes maps them
    "рiп.md",  # Cyrillic р and п
    # Greek capitals that look like Latin capitals (re-review of #74): mapped before the case
    # is folded, or `Ν` would become `v` and `Η` `n`
    "TOKE\u039d.md", "PI\u039d.md", "CREDE\u039dTIALS.md", "Token\u039dotes.md",
]

# Ordinary names refused on purpose (accepted over-blocking, D17).
OVER_BLOCKED = ["Clave de sol.md", "Llave inglesa.md", "El secreto de sus ojos.md",
                "Pin de solapa.md"]

# Refused at e358503 (substring or any mixed script), read now.
READ_AGAIN = [
    "Secretaría.md", "Secretariado.md", "secretario-general.md", "secretamente.md",
    "secretion.md", "Tokenización.md", "tokenizer.md", "tokenomics.md", "Cálculo de π.md",
    "Notas 日本 trip.md", "Notas 日本語 trip.md", "Viaje a Москва.md", "api Αθήνα.md",
    "api Москва pi.md", "a pass مرحبا.md", "api Київ.md",
    "contrasentido.md",  # `contrase` was a substring; `contrasena` is not in it
]

# Read at e358503 and still read.
STILL_READ = [
    "Clavel.md", "llavero.md", "McDonald.md", "iPhone notas.md", "JavaScript.md",
    "Puntos clave.md", "Palabras clave.md", "Ideas clave de Python.md", "Fechas clave 2026.md",
    "ΑΘΗΝΑ.md", "МОСКВА.md", "ΝΕΑ.md",  # Greek and Russian words in capitals
]


def _routes(vault, relative: str) -> dict[str, str]:
    """What each route answers for the note at `relative` holding a marker: the search (its
    rows, never its text), the read by path and the read by its note- id."""
    write_note(vault, relative, "marcador-nombre-5527")
    assert (vault / relative).exists()
    found = search(vault, "marcador-nombre-5527")
    replies = {"search": found, "handle": read(vault, ident=tools.handle(relative))}
    if len(relative) <= tools.PATH_MAX_CHARS and tools._PATH_RE.fullmatch(relative):
        replies["path"] = read(vault, path=relative)
    answers = {route: reply.code for route, reply in replies.items()}
    answers["search"] = "row" if rows(found) else "none"
    for route, reply in replies.items():
        if answers[route] in ("none", "denied_name"):
            assert "marcador-nombre" not in reply.text, route
    return answers


def _by_memory_id(vault, name: str) -> str:
    write_note(vault, f"Memoria-CC/{name}", "marcador-nombre-5527", memory_id=MEM_ID)
    answer = read(vault, ident=MEM_ID)
    if answer.code != tools.OK:
        assert "marcador-nombre" not in answer.text
    return answer.code


REFUSED = {"search": "none", "handle": "denied_name", "path": "denied_name"}
READ = {"search": "row", "handle": tools.OK, "path": tools.OK}


@pytest.mark.parametrize("name", GAPS + STILL_REFUSED + OVER_BLOCKED)
@pytest.mark.parametrize("where", ["file", "folder"])
def test_a_secret_name_is_refused_on_every_route(vault, name, where):
    """The gaps of both independent reviews are closed: an accent inside the word, any
    separator, the Spanish words, camelCase and a word glued in front of `secret` or
    `token`, look-alike letters of another script; as a file or a folder."""
    relative = f"Memoria/{name}" if where == "file" else f"Memoria/{name[:-3]}/nota.md"
    answers = _routes(vault, relative)
    assert answers == {k: v for k, v in REFUSED.items() if k in answers}, answers


@pytest.mark.parametrize("name", GAPS + STILL_REFUSED + OVER_BLOCKED)
def test_a_secret_name_is_refused_by_its_memory_id(vault, name):
    assert _by_memory_id(vault, name) == "denied_name"


@pytest.mark.parametrize("name", READ_AGAIN + STILL_READ)
@pytest.mark.parametrize("where", ["file", "folder"])
def test_an_ordinary_word_that_starts_like_a_secret_is_read(vault, name, where):
    """The over-blocking is refined: a word that only starts like a secret, `clave` or
    `llave` after the first word, camelCase that is no secret, and another script's letters
    that are no look-alike of a listed word."""
    relative = f"Memoria/{name}" if where == "file" else f"Memoria/{name[:-3]}/nota.md"
    answers = _routes(vault, relative)
    assert answers == {k: v for k, v in READ.items() if k in answers}, answers


@pytest.mark.parametrize("name", READ_AGAIN + STILL_READ)
def test_an_ordinary_word_is_read_by_its_memory_id(vault, name):
    assert _by_memory_id(vault, name) == tools.OK


@pytest.mark.parametrize("name", [
    "Mi clave wifi.md",  # `clave` after the first word
    "pɑssword.md", "apıkey.md",  # Latin look-alikes (alpha, dotless i): not in the table
    "Mis se-cre-tos.md",  # a short word cut by separators inside a longer name
    "passwort.md", "notas.md",  # another language; an innocent name
])
def test_the_name_rule_is_best_effort(name):
    """What D17 and SECURITY.md say is still read (accepted gaps); an innocent name's
    credential lines are withheld apart."""
    assert not tools.denied_name(("Memoria", name))


def test_no_note_of_the_synthetic_vault_is_refused_by_name(vault):
    """No over-blocking: every note of `tests/fixtures/vault-synthetic` but the archive is
    read by its note- id, and none is a denied name."""
    files = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*.md"))
    assert len(files) > 20
    for relative in files:
        assert not tools.denied_name(tuple(relative.split("/"))), relative
        if not relative.startswith("Memoria/Archivo/"):  # never walked, so no handle
            answer = read(vault, ident=tools.handle(relative))
            assert answer.code == tools.OK, (relative, answer.text)


def _preference(vault):
    path, data = owner_note(vault, "Prefiero una tabla al final")
    ident = re.search(r"memory_id: (mem-[0-9a-f]{16})", data.decode()).group(1)
    return f"Memoria-CC/{path.name}", ident, Applied(data)


def test_with_preferences_off_a_checked_preference_is_not_read(vault):
    """M2: `/recall prefs off` holds for the reads too: by path, by mem- id, by note- id."""
    relative, ident, applied = _preference(vault)
    for given in ({"path": relative}, {"ident": ident}, {"ident": tools.handle(relative)}):
        answer = read(vault, provenance=applied, prefs_off=True, **given)
        assert answer.code == "prefs_off", (given, answer.text)
        assert "tabla al final" not in answer.text
        on = read(vault, provenance=applied, **given)
        assert on.code == tools.OK and "tabla al final" in on.text


def test_with_preferences_off_a_search_omits_the_checked_preferences(vault):
    relative, _, applied = _preference(vault)
    answer = search(vault, "tabla al final", provenance=applied, prefs_off=True)
    assert relative not in answer.text and "tabla al final" not in answer.text
    assert "1 preference(s) omitted (preferences off)" in answer.text
    unchecked = search(vault, "tabla al final", provenance=Applied(), prefs_off=True)
    assert relative in unchecked.text  # not the owner's checked preference: data, as before


def test_with_preferences_off_the_omitted_count_does_not_depend_on_the_terms(vault):
    """Second review of #73, N2: the count is every checked preference left out, so a term
    that matches one and a term that does not give the same figure."""
    _, _, applied = _preference(vault)
    omitted = re.compile(r", \d+ preference\(s\) omitted \(preferences off\)")
    matching = search(vault, "tabla al final", provenance=applied, prefs_off=True)
    other = search(vault, "reintentos", provenance=applied, prefs_off=True)
    nothing = search(vault, "inexistente-xyz-0001", provenance=applied, prefs_off=True)
    figures = {omitted.search(answer.text.split("\n")[0]).group(0)
               for answer in (matching, other, nothing)}
    assert figures == {", 1 preference(s) omitted (preferences off)"}


def test_a_link_to_a_folder_inside_the_vault_is_refused(vault):
    """M4c: a linked folder that stays inside the vault (here, to the archive)."""
    (vault / "alias").symlink_to(vault / "Memoria" / "Archivo", target_is_directory=True)
    answer = read(vault, path="alias/2026-01-15-antiguo.md")
    assert answer.code == "skipped" and answer.skip == "link"
    assert "CANARIO-ARCHIVO" not in answer.text


def test_a_hostile_type_is_cleaned_and_bounded_in_the_read_header(vault):
    """M4d and BAJA 1: the frontmatter's fields are the note's text too: cleaned, without
    delimiters, cut, and inside the 8 KiB with the rest."""
    write_note(vault, "Memoria/hostil.md", "cuerpo", type="x>>> \x1b[31mrojo")
    answer = read(vault, path="Memoria/hostil.md")
    head = answer.text.split("\n")[0]
    assert answer.code == tools.OK and ">>>" not in head and "\x1b" not in head
    write_note(vault, "Memoria/enorme.md", "\n".join(["línea " * 60] * 150),
               type="t" * 200_000, updated="u" * 50_000)
    huge = read(vault, path="Memoria/enorme.md", limit=200)
    assert huge.code == tools.OK
    assert len(huge.text.encode("utf-8")) <= tools.READ_MAX_OUTPUT_BYTES
    assert len(huge.text.split("\n")[0]) <= 400


def test_a_note_with_a_huge_field_cannot_empty_a_search(vault):
    """BAJA 2: the row of a hostile note is bounded, and the others are still listed."""
    write_note(vault, "Memoria/aaa-enorme.md", "termino-comun-5501 " * 50,
               type="t" * 200_000)
    write_note(vault, "Memoria/bbb-normal.md", "termino-comun-5501")
    answer = search(vault, "termino-comun-5501")
    assert len(rows(answer)) == 2
    assert len(answer.text.encode("utf-8")) <= tools.SEARCH_MAX_OUTPUT_BYTES


WIDE = "\U0001f600" * 48  # a folder name of 192 bytes: a header or a row near its bound


def _wide(n: int) -> str:
    return "/".join(["Memoria", *([WIDE] * 4), f"n{n}.md"])


def test_the_read_header_counts_in_the_bound(vault):
    """BAJA 1: a path of four-byte characters makes the header long; the 8 KiB still hold."""
    write_note(vault, _wide(1), "\n".join(["línea " * 60] * 150))
    answer = read(vault, ident=tools.handle(_wide(1)), limit=200)
    assert answer.code == tools.OK
    assert len(answer.text.encode("utf-8")) <= tools.READ_MAX_OUTPUT_BYTES


def test_a_long_row_left_out_lets_a_shorter_one_through(vault):
    """BAJA 2: rows near their bound fill the output; one that does not fit is left out and
    a shorter one after it is still listed."""
    for n in range(3):  # more matches: listed first
        write_note(vault, _wide(n), " ".join(["termino-9031"] * 5) + " " + WIDE * 4)
    write_note(vault, "Memoria/corta.md", "termino-9031")
    answer = search(vault, "termino-9031")
    assert "Memoria/corta.md" in answer.text
    assert len(answer.text.encode("utf-8")) <= tools.SEARCH_MAX_OUTPUT_BYTES


def test_a_snippet_withholds_a_credential_line_before_it_is_cut(vault):
    """BAJA 3: a long credential line is withheld whole, not cut first."""
    # The cut at SNIPPET_MAX_CHARS falls two characters into the value.
    line = "termino-7712 " + "y" * 132 + " DB_PASSWORD=supersecreto99"
    assert line[:tools.SNIPPET_MAX_CHARS].endswith("DB_PASSWORD=su")
    write_note(vault, "Memoria/largo-retenido.md", line)
    answer = search(vault, "termino-7712")
    assert rows(answer) and "DB_PASSWORD" not in answer.text and "=su" not in answer.text


def test_a_name_that_is_not_utf_8_does_not_stop_a_search(vault, monkeypatch):
    """BAJA 4: a file name that is not UTF-8 reaches Python with surrogates; the answer is
    still text the provider can take."""
    real = write_note(vault, "Memoria/sustituto.md", "termino-8840")
    info = real.lstat()
    odd = VaultFile(real, "Memoria/\udcffq.md", info.st_size, info.st_dev, info.st_ino)
    monkeypatch.setattr(tools, "walk_vault", lambda *_a, **_k: WalkResult((odd,), ()))
    answer = search(vault, "termino-8840")
    assert answer.code == tools.OK and answer.results == 1
    answer.text.encode("utf-8")  # strict: no surrogate is left
    by_id = read(vault, ident=tools.handle("Memoria/\udcffq.md"))
    assert by_id.code == tools.OK
    by_id.text.encode("utf-8")


def test_the_reader_refuses_a_file_that_became_a_hard_link(vault):
    """BAJA 5, the cheap half: the open file is checked for a second name too."""
    note = write_note(vault, "Memoria/doble.md", "texto")
    info = note.lstat()
    os.link(note, vault / "Memoria" / "doble-otro.md")
    file = VaultFile(note, "Memoria/doble.md", info.st_size, info.st_dev, info.st_ino)
    with pytest.raises(SkippedRead) as raised:
        read_vault_file(file)
    assert raised.value.reason == SKIP_HARD_LINK


def test_a_walk_that_stopped_says_so(vault, monkeypatch):
    """BAJA 6a: past the walk's file limit, the search says not everything was searched."""
    real = tools.walk_vault

    def stopped(root, *args, **kwargs):
        walk = real(root, *args, **kwargs)
        return WalkResult(walk.files, walk.skipped, True)

    monkeypatch.setattr(tools, "walk_vault", stopped)
    answer = search(vault, "reintentos")
    assert "the vault walk stopped at" in answer.text


def test_what_is_withheld_in_the_type_is_counted(vault):
    """BAJA 6b."""
    write_note(vault, "Memoria/tipo.md", "texto-4471", type=TOKEN)
    answer = read(vault, path="Memoria/tipo.md")
    assert TOKEN not in answer.text and answer.redactions >= 1
