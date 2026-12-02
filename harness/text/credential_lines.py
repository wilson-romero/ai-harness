"""What makes one line of text look like it holds a credential (best-effort): a secret-looking
name with a value that looks like a secret, or a form that is one by itself. Written for the
output of `/run` (code-run, ALTA-1 b) and used also for what memory-recall sends of the vault
(preferences and the start block), so that both withhold the same lines. Pure functions: only
`re`, the redactor's known forms and the search's folding (`harness.text.fold`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from harness.text.fold import FoldTable, fold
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
_ASSIGNMENT_HEAD = (r"(?<![A-Za-z0-9_.-])(?:--?)?[\"']?([A-Za-z_][A-Za-z0-9_.-]*)[\"']?\s*(=|:)"
                    r"(?![=:])\s*")
_ASSIGNMENT = re.compile(_ASSIGNMENT_HEAD + r"(\"[^\"]*\"|'[^']*'|<[^>]*>|[^\s,;]*)")
# The same without the `<…>` value, for the part of a line with no `>` left, where `<[^>]*>`
# can only fail: tried on each `<` of `a=<;a=<;…`, it scanned to the end of the line every
# time (quadratic). `_assignments` switches to it.
_ASSIGNMENT_NO_ANGLE = re.compile(_ASSIGNMENT_HEAD + r"(\"[^\"]*\"|'[^']*'|[^\s,;]*)")
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*=\S")
# Review of #65, ALTA-1: a colour or a link (CSI `ESC [ … m`, OSC `ESC ] … BEL`), raw or as an
# output shows it (`<U+001B>[31m`), sits between a name and its line start or its `=`.
_ESC = r"(?:\x1b|<U\+001B>)"
# What goes: `ESC(?:CSI|OSC)|ESC|BEL`, BEL being `\x07` or `<U+0007>`, a CSI
# `\[[0-?]*[ -/]*[@-~]` and an OSC `\][^\x07\x1b]*?(?:BEL|ESC\\)`. Taken by `_drop_escapes`, not
# by one pattern: the lazy OSC body, tried on each `<U+001B>]` of a line, scanned up to the next
# raw BEL or ESC every time (quadratic). The CSI stays a pattern: its classes do not overlap.
_ESCAPE_HEAD = re.compile(_ESC + r"|\x07|<U\+0007>")
_CSI = re.compile(r"\[[0-?]*[ -/]*[@-~]")
# Where `grep -n` says a line comes from: `./.env:3:` before the line itself.
_GREP_PLACE = re.compile(r"^[^\s:]+:\d+:")
# `\b[a-z][a-z0-9+.-]*://([^/\s:@]+)(:[^/\s@]+)?@`, in three steps (`_userinfo`): each `\b` of
# `a.a.a.…` started a scan to the end of the run (quadratic). A run of scheme characters that
# ends at `://`, scanned once from its first character; its first `\b[a-z]`; what follows `://`.
_SCHEME_RUN = re.compile(r"(?<![a-z0-9+.-])[a-z0-9+.-]*+(?=://)", re.IGNORECASE)
_SCHEME_START = re.compile(r"\b[a-z]", re.IGNORECASE)
_USERINFO_TAIL = re.compile(r"://([^/\s:@]+)(:[^/\s@]+)?@", re.IGNORECASE)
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
# `mysql -phunter2`: the value glued to `-p`, only after a MySQL client (`gcc -pthread`). It
# was `\b(?:CLIENTS)\b.*(?<![\w-])-p(\S{3,})`, whose `.*` rescanned the rest of the line from
# each client name (quadratic on `mysql mysql …`); `_mysql_password` gives the same value from
# one pass over the names and one over the `-p`.
_MYSQL_CLIENT = re.compile(r"\b(?:mysql|mysqldump|mysqladmin|mysqlimport|mysqlshow|mariadb)\b")
_MYSQL_FLAG = re.compile(r"(?<![\w-])-p(?=\S{3})")
_NON_BLANKS = re.compile(r"\S*")
_BEARER = re.compile(r"\b(?:Bearer|Basic)\s+([A-Za-z0-9._~+/=-]{12,})")
# A `.netrc` line, `^\s*(?:machine\s+\S+|default)\b.*\b(?:password|login|account)\s+\S`, in two
# steps (`_netrc`): its `.*` ran to the end of the line from each `\b` in the machine's name
# (`machine a.a.a.…`: quadratic). The head ends at its first `\b`, the earliest the `.*` can
# start; then the first keyword after it, with no line break in between (`.`).
_NETRC_HEAD = re.compile(r"\s*(?:machine\s+\S+?|default)\b", re.IGNORECASE)
_NETRC_KEY = re.compile(r"\b(?:password|login|account)\s+\S", re.IGNORECASE)
_NETRC_PASSWORD = re.compile(r"^\s*password\s+\S+\s*$", re.IGNORECASE)
_LONE_B64 = re.compile(r"^\s*([A-Za-z0-9+/]{40,}={0,2})\s*$")  # a key's body line, alone
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
_DIGEST = re.compile(r"^(?:sha1|sha256|sha384|sha512|md5)[-:]", re.IGNORECASE)
# A digest's name right before a run (`sha512-…`, `md5:…`), searched once per line: searching
# the whole text before each run (`(?:sha\d+|md5)[-:]$` on `line[:start]`) was quadratic.
_DIGEST_MARK = re.compile(r"(?:sha\d+|md5)[-:]", re.IGNORECASE)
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
    marks: set[int] | None = None  # where a digest's name ends; found at the first run
    for match in _LONG_RUN.finditer(line):
        run = match.group(0)
        if _DIGEST.match(run):
            continue
        if marks is None:
            marks = {mark.end() for mark in _DIGEST_MARK.finditer(line)}
        start = match.start()
        # The text before the run ends with the name, or with the name and a line break (`$`).
        if start in marks or (start - 1 in marks and line[start - 1] == "\n"):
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


def _drop_escapes(line: str) -> str:
    r"""`line` without its colours and links: `ESC(?:CSI|OSC)|ESC|BEL` removed left to right as
    `re.sub` would, an OSC being `]` and the shortest text up to a BEL or `ESC\` with no raw BEL
    or ESC in it. Linear: where the next raw BEL, raw ESC, textual BEL and textual `ESC\` are is
    looked up once and kept while it is still ahead."""
    ahead: dict[str, int] = {}  # each of those four: where it next is (-1: none left)

    def next_at(needle: str, at: int) -> int:
        found = ahead.get(needle, -2)
        if found != -1 and found < at:
            found = ahead[needle] = line.find(needle, at)
        return found

    out: list[str] = []
    pos = 0
    while head := _ESCAPE_HEAD.search(line, pos):
        start, end = head.span()
        out.append(line[pos:start])
        pos = end  # a BEL, or a lone ESC
        if head.group() in ("\x07", "<U+0007>"):
            continue
        if csi := _CSI.match(line, end):
            pos = csi.end()
            continue
        if not line.startswith("]", end):
            continue
        body = end + 1
        raw = min((at for at in (next_at("\x07", body), next_at("\x1b", body)) if at != -1),
                  default=len(line))
        ends = [at + len(needle) for needle in ("<U+0007>", "<U+001B>\\")
                if -1 < (at := next_at(needle, body)) < raw]
        if ends:
            pos = min(ends)
        elif line.startswith("\x07", raw):
            pos = raw + 1
        elif line.startswith("\x1b\\", raw):
            pos = raw + 2
    out.append(line[pos:])
    return "".join(out)


def _userinfo(line: str) -> Iterator[tuple[str, str | None]]:
    r"""The user and the `:password` of each URL of the line that has them before its `@`, as
    `\b[a-z][a-z0-9+.-]*://([^/\s:@]+)(:[^/\s@]+)?@` finds them: left to right, no overlap."""
    done = 0  # where the last one ended
    for run in _SCHEME_RUN.finditer(line):
        first, colon = run.span()
        if colon <= done:
            continue
        start = _SCHEME_START.search(line, max(first, done), colon)
        tail = _USERINFO_TAIL.match(line, colon) if start else None
        if tail:
            done = tail.end()
            yield tail.group(1), tail.group(2)


def _mysql_password(line: str) -> str | None:
    r"""What `\b(?:CLIENTS)\b.*(?<![\w-])-p(\S{3,})` takes as the password: after the first client
    name with a `-p` after it on its line (`.` stops at a line break), the last such `-p`."""
    flags = [flag.start() for flag in _MYSQL_FLAG.finditer(line)]
    if not flags:
        return None
    pos = after = 0  # `flags[after]`: the first `-p` at or past the line end (lines go forward)
    while name := _MYSQL_CLIENT.search(line, pos):
        line_end = line.find("\n", name.end())
        if line_end == -1:
            line_end = len(line)
        while after < len(flags) and flags[after] < line_end:
            after += 1
        if after and flags[after - 1] >= name.end():
            return _NON_BLANKS.match(line, flags[after - 1] + 2).group()
        pos = line_end + 1
    return None


def _netrc(line: str) -> bool:
    head = _NETRC_HEAD.match(line)
    key = _NETRC_KEY.search(line, head.end()) if head else None
    return bool(key) and "\n" not in line[head.end():key.start()]


def _assignments(line: str) -> Iterator[re.Match[str]]:
    """`_ASSIGNMENT.finditer(line)`, with `_ASSIGNMENT_NO_ANGLE` from past the last `>`."""
    last_angle = line.rfind(">")
    pos = 0
    while match := (_ASSIGNMENT if pos <= last_angle else _ASSIGNMENT_NO_ANGLE).search(line, pos):
        yield match
        pos = match.end()


def credential_line(line: str) -> bool:
    """Whether one line of an output looks like it holds a credential (best-effort): as
    written, or once folded the way `memory.search` folds it (review of #81, item 1).

    The search finds `contraseña` written with its `ñ` in two code points, `ｐａｓｓｗｏｒｄ` in
    full width or `pa\u0301ssword` with a combining accent; the rules below read names as
    written, so those lines are looked at again folded (NFKC, then without marks or format
    characters; with the case kept, and case folded when that makes new letters, as `ß`
    does). Folding only ever adds a check: a line withheld as written is withheld. An ASCII
    line is never folded, so its verdict is the one it always had. Linear: each form is one
    pass of `unicodedata` and one of the rules."""
    if _credential_as_written(line):
        return True
    if line.isascii():
        return False
    table = FoldTable()
    kept_case = fold(line, table, case=False)
    if kept_case != line and _credential_as_written(kept_case):
        return True
    # The case fold makes new letters only from a few characters (`ß` to `ss`): only then is
    # the case-folded form a different line for the rules, which read most names in any case.
    if any(char.casefold() != char.lower() for char in set(kept_case)):
        return _credential_as_written(fold(line, table))
    return False


def _credential_as_written(line: str) -> bool:
    """Whether one line, as written, looks like it holds a credential (best-effort)."""
    line = _drop_escapes(re.sub(r"^\|\s?", "", line))  # foreign text's prefix, colours
    if "[REDACTED:" in line or secret_kinds(line):
        return True
    for user, password in _userinfo(line):
        if password or len(user) >= 16:  # `user:pass@`, or `token@`
            return True
    if _netrc(line) or _NETRC_PASSWORD.match(line):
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
    mysql = _mysql_password(line)
    if mysql and _secret_value(mysql, literal=True):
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
    for match in _assignments(line):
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
