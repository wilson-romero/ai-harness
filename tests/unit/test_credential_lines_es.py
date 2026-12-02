"""Review of #75, M1: Spanish names of a credential in the line detector, only in the
`name: value` and `name=value` forms with the name first on its line (after a list mark or
`export`). Prose keeps going through: it is a documented best-effort gap (SECURITY.md)."""

from __future__ import annotations

import pytest

from harness.text.credential_lines import credential_line


@pytest.mark.parametrize("line", [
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
])
def test_a_spanish_name_with_a_secret_value_is_a_credential_line(line):
    assert credential_line(line)


@pytest.mark.parametrize("line", [
    "la clave del éxito es la constancia",
    "Punto clave: usar diagramas de contexto",  # the name is not first on its line
    "Paso clave: v2.1 del plan",  # idem, with a digit in what follows
    "clave: importante",  # `clave` needs a digit, a symbol or 16 characters
    "Clave: sí",
    "contraseña: incorrect",  # says what the password is, not the password
    "contraseña: <la tuya>",
    "la contraseña es muy larga",
    "Usa una clave de acceso",
])
def test_ordinary_spanish_lines_are_not_withheld(line):
    assert not credential_line(line)


@pytest.mark.parametrize("line", [
    "usa la clave Hunter2024",  # prose: no separator after the name
    "the DB password is hunter2xyz",
])
def test_free_prose_is_the_documented_gap(line):
    assert not credential_line(line)
