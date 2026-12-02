"""Review of #75, M1 and second review N1: Spanish names of a credential in the line detector.

Exactly what matches: `nombre: valor` or `nombre=valor` where
- the name is first on its line, after blanks and any of: `>` quote marks, a list mark (`-`,
  `*`, `+`, `1.`, `1)`), `export`; the name may be bold (`**Contraseña:**`, `**Clave**:`);
- a part of the name (split at `_`, `-`, `.`) is `contraseña(s)`, `contrasena(s)` or `clave(s)`;
- the value is the LAST thing on the line: one token (a trailing `.`, `,` or `;` aside);
  more words after it is prose and nothing is withheld;
- quotes and brackets around the value (`«»`, `""`, `''`, `“”`, `()`, `[]`) are quotes, not
  symbols; a Spanish status word (`incorrecta`, `obligatoria`, `ninguna`, `opcional`…) or a
  placeholder (`valor`, `ejemplo`…) is never a value;
- `contraseña` is a password's name: a bare word of 6 letters or more is one; `clave` needs a
  digit or a symbol, or 16 characters, and a URL or a version (`https://…`, `v2.1`) is not one.

Prose and a name in the middle of a line are a documented best-effort gap (SECURITY.md). The
lines that were withheld by mistake must also go through `/remember` and `memory.read`."""

from __future__ import annotations

import pytest

from harness.text.credential_lines import WITHHELD_LINE, credential_line

CREDENTIALS = [
    "contraseña: Hunter2024!",
    "Contraseña = correcthorse",  # a password's name: a bare word of letters is one
    "contrasena=Hunter2024",
    "CONTRASEÑA: hunter2xyz",
    "clave: Hunter2024",
    "Clave = s3cr3to-largo",
    "- clave_api=abc123def",
    "* contraseña_db: Hunter2024",
    "export CLAVE_API=abc123def",
    "contraseñas: Hunter2024",
    "secreto = Hunter2024",  # already a secret's name (`secret` inside it)
    "**Contraseña:** Hunter2024",
    "**Clave**: Hunter2024",
    "1. contraseña: Hunter2024",
    "2) clave: Hunter2024",
    "> contraseña: Hunter2024",
    "> - clave: Hunter2024",
    "contraseña: «Hunter2024»",
    "contraseña: Hunter2024.",
]

ORDINARY = [
    "la clave del éxito es la constancia",
    "Punto clave: usar diagramas de contexto",  # the name is not first on its line
    "Paso clave: v2.1 del plan",
    "clave: importante",  # `clave` needs a digit, a symbol or 16 characters
    "Clave: sí",
    "contraseña: incorrect",
    "contraseña: <la tuya>",
    "la contraseña es muy larga",
    "Usa una clave de acceso",
    # Second review of #75, N1: withheld by mistake by the first version.
    "Contraseña: incorrecta",
    "Contraseña: requerida",
    "Contraseña: obligatoria",
    "Contraseña: caducada",
    "Contraseñas: ninguna",
    "Contraseña: obligatoria en todos los formularios nuevos",
    "Contraseña: caducada tras 90 días",
    "Clave: v2.1 del esquema",
    "Clave: https://docs.example.invalid/guia",
    "clave: (opcional)",
    "clave=valor",
    "clave=importante",  # `=` without blanks does not make a word of letters a key
    "Clave: «idempotencia»",
    "Clave: «merge solo con aprobación explícita»",
    "Clave: «idempotencia» en los reintentos",
    "Clave: v2.1",
    "**Contraseña:** obligatoria",
    "1. Contraseña: segura",
    "> Clave: nueva",
    "Contraseña: válida",
    "Contraseñas: olvidadas",
]


@pytest.mark.parametrize("line", CREDENTIALS)
def test_a_spanish_name_with_a_secret_value_is_a_credential_line(line):
    assert credential_line(line)


@pytest.mark.parametrize("line", ORDINARY)
def test_ordinary_spanish_lines_are_not_withheld(line):
    assert not credential_line(line)


@pytest.mark.parametrize("line", [
    "usa la clave Hunter2024",  # prose: no separator after the name
    "the DB password is hunter2xyz",
    "Usuario: admin, contraseña: Hunter2024",  # the name in the middle of the line
    "contraseña: Hunter2024 (la de pruebas)",  # more words after the value: read as prose
])
def test_free_prose_and_mid_line_names_are_the_documented_gap(line):
    assert not credential_line(line)


@pytest.mark.parametrize("line", ORDINARY)
def test_an_ordinary_line_can_be_remembered(line):
    from harness.remember_flow import check_text

    assert check_text(line) == line


@pytest.mark.parametrize("line", CREDENTIALS)
def test_a_spanish_credential_is_refused_by_remember(line):
    from harness.memory.remember import RememberRefused
    from harness.remember_flow import check_text

    with pytest.raises(RememberRefused) as refused:
        check_text(line)
    assert refused.value.code == "credential_in_note"


def test_memory_read_shows_ordinary_lines_and_withholds_credentials(vault):
    from harness.memory.tools import read_note
    from tests.conftest import write_note

    write_note(vault, "Lecciones/convenciones-es.md", "\n".join([*ORDINARY, *CREDENTIALS]))
    answer = read_note(vault.resolve(), path="Lecciones/convenciones-es.md", limit=200)
    for line in ORDINARY:
        assert line.replace("<", "") in answer.text.replace("<", ""), line
    assert answer.text.count(WITHHELD_LINE) == len(CREDENTIALS)
    assert "Hunter2024" not in answer.text and "correcthorse" not in answer.text
