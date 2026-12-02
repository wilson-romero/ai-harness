"""What makes one line of text look like it holds a credential (best-effort): a secret-looking
name with a value that looks like a secret, or a form that is one by itself. Written for the
output of `/run` (code-run, ALTA-1 b) and used also for what memory-recall sends of the vault
(preferences and the start block), so that both withhold the same lines. Pure functions: only
`re` and the redactor's known forms.
"""

from __future__ import annotations

import re

from harness.text.redaction import secret_kinds

# ALTA-1 b, revised after the third review of #63 (MEDIA-1, MEDIA-2): what makes a line of an
# output look like it holds a credential. A hit needs a secret-looking NAME and a VALUE that
# looks like a secret, or a form that is one by itself (a known credential, a URL with a user
# and password, an `Authorization` value, a `.netrc` line, a lone long hex token). Only the
# lines that match are withheld; the whole output only with a private key in it or more than
# WITHHOLD_ALL_LINES matching lines.

# Inside a name, in any case: `PGPASSWORD`, `MYSQL_ROOT_PASSWORD`, `dbPassword`, `x-api-key`.
_SECRET_PARTS = ("password", "passwd", "passphrase", "secret", "token", "credential", "apikey",
                 "api_key", "api-key", "private_key", "privatekey", "access_key")
# Whole words of a name (split at `_`, `-`, `.` and camel case): `ADMIN_PW`, `DB_PWD`, `PIN`,
# `SENTRY_DSN`, `pass`. Never as parts: `mapping`, `pinned`, `pwd` in `cwd_pwd_test` is a word.
_SECRET_WORDS = frozenset({"pw", "pwd", "pin", "dsn", "pass", "passwd", "auth", "cred", "creds"})
# A word that ends in `pass` is one too (`DBPASS`, `PGPASS`; review of #65, MEDIA-3), but for
# these words, which are not passwords.
_NOT_PASS = frozenset({"bypass", "compass", "encompass", "overpass", "underpass", "surpass",
                       "trespass", "multipass", "onepass", "firstpass", "singlepass"})
# Names whose bare value is a password even with letters only (`password: correcthorse`).
_PASSWORD_PARTS = ("password", "passwd", "passphrase", "secret")
_PASSWORD_WORDS = frozenset({"pw", "pwd", "pass"})
# What a message says of a password, not the password: `Password: incorrect`.
_STATUS_WORDS = frozenset({"invalid", "incorrect", "expired", "missing", "wrong", "denied",
                           "rejected", "accepted", "provided", "changed", "updated", "unset",
                           "empty", "hidden", "masked", "default", "enabled", "disabled",
                           "ignored", "skipped", "unchanged", "removed", "generated", "stored",
                           "configured", "available", "unavailable", "supplied", "prompt"})
_CAMEL = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")
# A name, its separator and its value: `NAME=value`, `name: value`, `"name": "value"`,
# `--name=value`. The name may be quoted; a `::` or `==` after it is not an assignment.
_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:--?)?[\"']?([A-Za-z_][A-Za-z0-9_.-]*)[\"']?\s*(=|:)(?![=:])\s*"
    r"(\"[^\"]*\"|'[^']*'|<[^>]*>|[^\s,;]*)")
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*=\S")
# Review of #65, ALTA-1: a colour or a link (CSI `ESC [ … m`, OSC `ESC ] … BEL`), raw or as an
# output shows it (`<U+001B>[31m`), sits between a name and its line start or its `=`.
_ESC = r"(?:\x1b|<U\+001B>)"
_ESCAPES = re.compile(
    _ESC + r"(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*?(?:\x07|<U\+0007>|" + _ESC + r"\\))"
    r"|" + _ESC + r"|\x07|<U\+0007>")
# Where `grep -n` says a line comes from: `./.env:3:` before the line itself.
_GREP_PLACE = re.compile(r"^[^\s:]+:\d+:")
_USERINFO = re.compile(r"\b[a-z][a-z0-9+.-]*://([^/\s:@]+)(:[^/\s@]+)?@", re.IGNORECASE)
_AUTHORIZATION = re.compile(r"\b(?:Authorization|Proxy-Authorization)\s*:\s*(\S+(?:\s+\S+)?)",
                            re.IGNORECASE)
# Review of #65, MEDIA-2: the value of `Authorization: <scheme> <token>` is the token.
_SCHEMES = frozenset({"bearer", "basic", "token", "digest", "negotiate", "ntlm", "apikey",
                      "api-key", "key", "hoba", "mutual", "vapid", "dpop", "gsso"})
# Review of #65, MEDIA-3: a cookie (`Set-Cookie: sid=…`, `< set-cookie:` of `curl -v`).
_COOKIE = re.compile(r"\b(?:set-)?cookie2?\s*:\s*(.*)", re.IGNORECASE)
_COOKIE_ATTRIBUTES = frozenset({"path", "domain", "expires", "max-age", "samesite", "secure",
                                "httponly", "priority", "partitioned", "version", "comment"})
# An option and its value after a space: `--password hunter2`; not `--password-file x`.
_OPTION = re.compile(r"(?<![\w-])--([A-Za-z][\w-]*)[ \t]+([^\s-]\S*)")
_OPTION_NOT_VALUE = re.compile(r"[-_](?:file|path|dir|env|cmd|command|stdin|prompt|length|"
                               r"policy|store|helper|manager|url|name|id)$", re.IGNORECASE)
# `mysql -phunter2`: the value glued to `-p`, only after a MySQL client (`gcc -pthread`).
_MYSQL_P = re.compile(r"\b(?:mysql|mysqldump|mysqladmin|mysqlimport|mysqlshow|mariadb)\b"
                      r".*(?<![\w-])-p(\S{3,})")
_BEARER = re.compile(r"\b(?:Bearer|Basic)\s+([A-Za-z0-9._~+/=-]{12,})")
_NETRC = re.compile(r"^\s*(?:machine\s+\S+|default)\b.*\b(?:password|login|account)\s+\S",
                    re.IGNORECASE)
_NETRC_PASSWORD = re.compile(r"^\s*password\s+\S+\s*$", re.IGNORECASE)
_LONE_B64 = re.compile(r"^\s*([A-Za-z0-9+/]{40,}={0,2})\s*$")  # a key's body line, alone
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
_DIGEST = re.compile(r"^(?:sha1|sha256|sha384|sha512|md5)[-:]", re.IGNORECASE)
_PLACEHOLDERS = frozenset({"", "none", "null", "nil", "true", "false", "undefined", "expected",
                           "required", "optional", "changeme", "example", "xxx", "redacted",
                           "secret", "password", "token", "value", "string", "str", "bytes"})
_CODE = re.compile(r"^[A-Za-z_][\w.]*\s*[\[(]|^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
# Review of #75, M1, and second review N1: Spanish names, only as `name: value` or `name=value`
# with the name FIRST on its line (after blanks and any of: `>` quote marks, a list mark `-`, `*`,
# `+`, `1.` or `1)`, `export`; the name may be bold, `**Contraseña:**` or `**Clave**:`) and the
# value the LAST thing on the line, one token (a trailing `.`, `,` or `;` aside): more words
# after it is prose. The name is one word of letters, digits, `_` and `-` (any case) where one of
# its parts (split at `_`, `-` and `.`) is one of these. Quotes and brackets around the value
# are quotes, not symbols; a status word or a placeholder is never a value. `contraseña` is a
# password's name (a bare word of 6 letters or more is one); `clave` needs a value with a digit
# or a symbol, or of 16 characters or more, and a URL or a version (`https://…`, `v2.1`) is not
# one. Free prose ("usa la clave Hunter2024") and a name in the middle of a line ("Usuario: x,
# contraseña: y") are not detected: a documented best-effort gap.
_ES_PASSWORD_WORDS = frozenset({"contraseña", "contraseñas", "contrasena", "contrasenas"})
_ES_SECRET_WORDS = frozenset({"clave", "claves"})
_ES_ASSIGNMENT = re.compile(
    r"^\s*(?:>\s*)*(?:(?:[-*+]|\d{1,3}[.)])\s+)?(?:export\s+)?(\*\*|__)?([^\W\d][\w-]*)"
    r"\s*(?:\1\s*)?(=|:)(?![=:])")
# Third review of #75, R1: the pattern stops at the separator; the value is taken in Python
# (`line[end:].strip()`), never with a lazy `(.*?)\s*$`, which is quadratic on a run of blanks.
_ES_QUOTES = ("«»", "\"\"", "''", "“”", "‘’", "()", "[]")
_ES_STEMS = ("incorrect", "correct", "requerid", "obligatori", "caducad", "expirad", "ningun",
             "valid", "inválid", "invalid", "válid", "segur", "nuev", "olvidad", "cambiad",
             "ocult", "generad", "guardad", "configurad", "cifrad", "temporal", "erróne",
             "errone", "desconocid", "bloquead", "reiniciad", "restablecid", "vací", "vaci",
             "vacío", "vacio", "propi", "compartid", "personal", "fuert", "débil", "debil",
             "actual", "anterior", "opcional", "secret", "privad", "públic", "public")
_ES_PLACEHOLDERS = frozenset({"valor", "valores", "ejemplo", "contraseña", "contrasena", "clave",
                              "tu-clave", "tu_clave", "mi-clave", "aquí", "aqui", "pendiente",
                              "ninguno", "ninguna", "nada", "sí", "si", "no", "otra", "otro"})
# A version: digits, a dot, a digit, then anything of `[\w.+-]`. The same strings as
# `\d+(?:\.\d+)+[\w.+-]*`, whose parts could take the same characters (quadratic on `1.1.1…!`).
_ES_VERSION = re.compile(r"v?\d+\.\d[\w.+-]*", re.IGNORECASE)


def _es_status(word: str) -> bool:
    """A Spanish word that says what a password or a key is, not the secret: `incorrecta`,
    `obligatorias`, `ninguna`, `opcional`, `débiles`…"""
    folded = word.casefold()
    if folded in _ES_PLACEHOLDERS:
        return True
    for stem in _ES_STEMS:
        if folded == stem or (folded.startswith(stem) and
                              folded[len(stem):] in ("a", "o", "as", "os", "es", "s", "e")):
            return True
    return False


def _spanish_credential(line: str) -> bool:
    match = _ES_ASSIGNMENT.match(line)
    if not match:
        return False
    bold, name, separator = match.groups()
    value = line[match.end():].strip()
    if bold and value.startswith(bold):
        value = value[len(bold):].strip()  # `**Clave**: x` and `**Clave:** x`
    words = {part.casefold() for part in re.split(r"[_.-]+", name) if part}
    password = bool(words & _ES_PASSWORD_WORDS)
    if not (password or words & _ES_SECRET_WORDS):
        return False
    value = value.rstrip(".,;")
    if not value or any(blank in value for blank in " \t"):
        return False  # nothing, or more words after the value: prose
    for pair in _ES_QUOTES:
        if len(value) > 2 and value[0] == pair[0] and value[-1] == pair[1]:
            value = value[1:-1]
            break
    if not value or any(blank in value for blank in " \t") or _es_status(value):
        return False
    if not password and (_ES_VERSION.fullmatch(value) or
                         re.match(r"https?://", value, re.IGNORECASE)):
        return False
    return _secret_value(value, literal=False, password=password)


WITHHOLD_ALL_LINES = 5  # more matching lines than this: the whole output is withheld
WITHHELD_LINE = "[withheld: looked like a credential]"


def _secret_name(name: str) -> bool:
    folded = name.casefold()
    if any(part in folded for part in _SECRET_PARTS):
        return True
    words = [w.casefold() for part in re.split(r"[_.-]+", name) for w in _CAMEL.findall(part)]
    if any(word in _SECRET_WORDS for word in words):
        return True
    if any(word.endswith("pass") and word not in _NOT_PASS for word in words):
        return True
    # `KEY`, `STRIPE_KEY`, `AWS_SECRET_ACCESS_KEY`, `APIKEY`, `apiKey`: a key; `key:` of a
    # dictionary or a sort is filtered by its value.
    return (folded == "key" or folded.endswith(("_key", "-key"))
            or (name.isupper() and name.endswith("KEY"))
            or (len(words) > 1 and words[-1] == "key" and name[-3:] == "Key"))


def _password_name(name: str) -> bool:
    folded = name.casefold()
    words = [w.casefold() for part in re.split(r"[_.-]+", name) for w in _CAMEL.findall(part)]
    return (any(part in folded for part in _PASSWORD_PARTS)
            or any(word in _PASSWORD_WORDS or word.endswith("pass") and word not in _NOT_PASS
                   for word in words))


def _unquoted(value: str) -> tuple[str, bool]:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1], True
    return value, False


def _secret_value(value: str, *, literal: bool, pin: bool = False,
                  password: bool = False) -> bool:
    """Whether a value looks like a secret and not like a placeholder, a constant's name, a
    small number or code. `literal`: a `.env` line or a quoted string, whose value is text
    as it is (`PGPASSWORD=hunter2`); elsewhere a bare value needs a digit or a symbol
    (`token: abc123`, not `token == expected`). `password`: the name is a password's, so a
    bare word of letters is one too (`password: correcthorse`), unless it says what the
    password is (`Password: incorrect`)."""
    text, quoted = _unquoted(value.strip().rstrip(",;"))
    if text.casefold() in _PLACEHOLDERS or len(text) < 3 and not text.isdigit():
        return False
    if re.fullmatch(r"<[^>]*>|\*+|\.{3}|x+|\$\{?\w+\}?|%\w+%|\{\{.*\}\}", text, re.IGNORECASE):
        return False
    if re.fullmatch(r"\d{1,3}", text):  # a count, a port, a flag: `TOKEN_EXPIRED = 3`
        return False
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", text):  # a constant or a help text's `PASSWORD`
        return False
    if _DIGEST.match(text):
        return False
    if text.isdigit() and not (literal or quoted or pin):  # `tokens: 1234`, not `PIN: 1234`
        return False
    if literal or quoted:
        return True
    if _CODE.match(text):  # `os.environ["X"]`, `self.token`, `getpass()`
        return False
    if password and re.fullmatch(r"[A-Za-z]{6,}", text) and \
            text.casefold() not in _STATUS_WORDS:
        return True
    return bool(re.search(r"[0-9]", text) or re.search(r"[^\w]", text)) or len(text) >= 16


def _long_token(line: str) -> bool:
    """A run of at least 32 hex characters with letters and digits, or of base64 with
    capitals, small letters and digits and few slashes; never a digest (`sha512-…`) or a git
    object id (40 hex). A snake_case name has no capitals and is not hex."""
    for match in _LONG_RUN.finditer(line):
        run = match.group(0)
        if _DIGEST.match(run) or re.search(r"(?:sha\d+|md5)[-:]$", line[:match.start()], re.I):
            continue
        hexed = re.fullmatch(r"[0-9a-fA-F]+", run)
        if hexed and len(run) == 40:
            continue
        digits = re.search(r"[0-9]", run)
        if hexed and digits and re.search(r"[a-fA-F]", run):
            return True
        if digits and re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and \
                run.count("/") * 12 <= len(run):
            return True
    return False


def credential_line(line: str) -> bool:
    """Whether one line of an output looks like it holds a credential (best-effort)."""
    line = _ESCAPES.sub("", re.sub(r"^\|\s?", "", line))  # foreign text's prefix, colours
    if "[REDACTED:" in line or secret_kinds(line):
        return True
    for match in _USERINFO.finditer(line):
        if match.group(2) or len(match.group(1)) >= 16:  # `user:pass@`, or `token@`
            return True
    if _NETRC.search(line) or _NETRC_PASSWORD.match(line):
        return True
    for match in _AUTHORIZATION.finditer(line):
        words = match.group(1).split()
        if words[0].casefold() in _SCHEMES:
            if len(words) > 1 and _secret_value(words[1], literal=True):
                return True
        elif _secret_value(words[0], literal=False):
            return True
    for match in _COOKIE.finditer(line):
        for pair in match.group(1).split(";"):
            name, equals, value = pair.strip().partition("=")
            if equals and name.casefold() not in _COOKIE_ATTRIBUTES and \
                    _secret_value(value, literal=True) and \
                    (len(value) >= 8 or re.search(r"\d", value)):
                return True
    for match in _OPTION.finditer(line):
        name, value = match.groups()
        if _secret_name(name) and not _OPTION_NOT_VALUE.search(name) and \
                _secret_value(value, literal=True):
            return True
    mysql = _MYSQL_P.search(line)
    if mysql and _secret_value(mysql.group(1), literal=True):
        return True
    if any(_secret_value(m.group(1), literal=False) and re.search(r"\d", m.group(1))
           for m in _BEARER.finditer(line)):
        return True
    # A token alone on its line: `openssl rand -hex 32`, a key's body line; a git object id
    # (40 hex) is not one (`_long_token`).
    lone = _LONE_B64.match(line)
    if lone and _long_token(lone.group(1)):
        return True
    if _spanish_credential(line):
        return True
    literal = bool(_ENV_LINE.match(line) or _ENV_LINE.match(_GREP_PLACE.sub("", line)))
    assigned = False
    for match in _ASSIGNMENT.finditer(line):
        name, separator, value = match.groups()
        if separator == ":" and (re.search(r"\.\w{1,5}$", name) or "/" in name):
            continue  # `app/auth.py:3:1:` or `test_auth.py::`: a place, not a name
        assigned = True
        tight = separator == "=" and " " not in match.group(0)  # `NAME=x`, `--name=x`
        pin = "pin" in [w.casefold() for w in _CAMEL.findall(name)]
        if _secret_name(name) and _secret_value(value, literal=literal or tight, pin=pin,
                                                password=_password_name(name)):
            return True
    return assigned and _long_token(line)
