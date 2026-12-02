"""memory-recall, cut B (design D9, D10, D17): the model's two reads of the second memory,
`memory.search` and `memory.read`, as pure functions over the vault. The internal server that
offers them, decides them and audits them lives outside this package
(`harness/memory_server.py`): this one keeps its read-only allowlist and never opens SQLite
or the key.

Everything goes through the confined reader of `paths`: nothing outside the root, no link or
junction (file or folder), no hidden entry, nothing under `Memoria/Archivo/`, only Markdown,
nothing over the size limit. A path the model names is checked on its string first (no `..`,
no `.`, no empty part, no absolute path, no `\\`, no `:`, no control), then each component
must be one the folder lists, exactly (so another case of a name on a file system that
ignores case is not that name), and only then is anything opened. A name of a secret is
never read (`denied_name`, on every route), and neither is what the caller's `denied`
refuses (the work folder's list); `provenance` says which notes are the owner's checked
preferences, which `prefs_off` keeps out.

What they return is foreign text for the results block of the loop: the harness's own line
first, then every line of the vault after `| `, cleaned of control characters, redacted, with
each line that still looks like a credential withheld (the same rule as the preferences and
the start block), and with the delimiters `<<<`/`>>>` neutralised. It is data, never orders:
nothing here interprets what a note says.
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from harness.memory.capture import capture_session, is_capture
from harness.memory.notes import Note, decode, parse_frontmatter
from harness.memory.paths import (
    ARCHIVE_DIR,
    NOTE_SUFFIX,
    PROJECTS_DIR,
    SKIP_ARCHIVE,
    SKIP_HIDDEN,
    WALK_MAX_FILES,
    SkippedRead,
    VaultFile,
    _dir_skip_reason,
    _file_skip_reason,
    list_folder,
    read_vault_file,
    walk_vault,
)
from harness.memory.recall import (
    APPLIED,
    PREFERENCE_DIR,
    PREFERENCE_TYPES,
    Provenance,
    _withheld,
)
from harness.memory.search import QUERY_MAX_TERMS, _snippet
from harness.text.safe_text import neutralise_delimiters, safe_line, safe_text, terminal_safe

OK = "ok"
# Every code a call can end with; the audit's CHECK (migration 022) lists exactly these
# (tests/unit/test_memory_tools_shell.py compares the two).
CODES = (
    OK,
    "bad_arguments",  # the arguments are outside their bounds: nothing was read
    "unsafe_path",  # the path's string could leave the vault or name a hidden entry
    "denied_name",  # a name that is never read (keys, credentials, `.env`)
    "not_found",  # nothing with that path or id
    "skipped",  # the confined reader would not read it (`skip` says why)
    "offset_out_of_range",
    "timeout",  # cut by its time
    "interrupted",  # cut by Ctrl+C or the plan's deadline
    "prefs_off",  # the owner's checked preference, while `/recall prefs off` holds
    "recall_off",  # `/recall off` holds for the session now: nothing was read
)

# The arguments (D9, revised: every one bounded, so that both run by rule, code-mode A3-12).
TERMS_MAX_CHARS = 64
SEARCH_DEFAULT_LIMIT = 10
SEARCH_MAX_LIMIT = 20
SEARCH_MAX_OUTPUT_BYTES = 4096
SNIPPET_MAX_CHARS = 160
PATH_MAX_CHARS = 64
READ_DEFAULT_LINES = 100
READ_MAX_LINES = 200
READ_MAX_OFFSET = 100_000
READ_MAX_OUTPUT_BYTES = 8192
LINE_MAX_CHARS = 400
LINE_CUT_MARK = " [… línea cortada]"
# What a header or a row shows of a note's own fields: its frontmatter `type` and its path are
# the note's text too, so they are cleaned like it and cut (independent review of #73, BAJA 1).
FIELD_MAX_CHARS = 40
SHOWN_PATH_MAX_CHARS = 200
FIELD_CUT_MARK = "…"
# The names never read in the vault (D17, revised by both independent reviews of #73, M1 and
# N1): the reader only opens Markdown, so the work folder's list of exact names and of
# suffixes of key files misses `credentials.md` or `server.key.md`. Each part of the path is
# normalised first (`_name_pieces`); then a word of the table (`_hides_a_word`), a key
# file's prefix at its start or a key file's extension at its end refuses it.
# Revised on the owner's decision of 2026-11-30 (close the gaps and refine) and by the
# independent review of #74: the table of D17, applied by `_hides_a_word`.
# Anywhere in the name squeezed to its letters and digits (`pass+word`, `dbpassword`).
DENIED_LONG_WORDS = ("password", "passwd", "credential", "credencial", "contrasena",
                     "contrasenya", "apikey", "secretkey")
# A word that ends so (`clientSecret`, `topsecret`, `accessToken`); `Secretaría` is read.
DENIED_ENDINGS = ("secret", "secrets", "token", "tokens")
# A whole word, anywhere in the name.
DENIED_WORDS = frozenset({"secreto", "secretos", "secreta", "secretas", "claves", "llaves",
                          "pin", "pins", "pines"})
# Only as the first word: `Clave wifi.md` is refused, `Puntos clave.md` is read.
DENIED_FIRST_WORDS = frozenset({"clave", "llave"})
# Any of them as the whole squeezed name (`s-e-c-r-e-t`).
DENIED_SQUEEZED = DENIED_WORDS | DENIED_FIRST_WORDS | frozenset(DENIED_ENDINGS)
# Greek and Cyrillic capitals that look like a Latin capital, mapped before the case is folded
# (re-review of #74): folded first, `Ν` would be `ν` and read as `v`, `Η` as `n`.
CONFUSABLE_CAPITALS = {
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "Х": "X", "У": "Y", "Ѕ": "S", "І": "I", "Ј": "J",
}
# Cyrillic and Greek letters that look like a Latin one, after case folding. Any other letter
# that is not Latin is removed before the words are compared.
CONFUSABLES = {
    "а": "a", "в": "b", "г": "r", "е": "e", "і": "i", "ј": "j", "к": "k", "м": "m", "н": "h",
    "о": "o", "п": "n", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x", "ѕ": "s", "ь": "b",
    "ԁ": "d", "һ": "h", "ԛ": "q", "ԝ": "w", "ӏ": "l",
    "α": "a", "β": "b", "γ": "y", "ε": "e", "η": "n", "ι": "i", "κ": "k", "μ": "u", "ν": "v",
    "ο": "o", "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "ω": "w", "ϲ": "c",
}
DENIED_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519")
DENIED_EXTENSIONS = frozenset({"key", "pem", "p12", "pfx", "jks", "keystore", "kdbx", "env"})
# What `id` may be: the `memory_id` of a note the harness wrote, or the handle a search
# printed for any note (the first 12 hexadecimal digits of the SHA-256 of its vault path).
MEMORY_ID_PATTERN = r"mem-[0-9a-f]{16}"
HANDLE_PATTERN = r"note-[0-9a-f]{12}"
ID_PATTERN = f"{MEMORY_ID_PATTERN}|{HANDLE_PATTERN}"
HANDLE_DOMAIN = "ai-harness/memory-note/v1\n"
# A component of a vault path, for the catalogue: anything but a separator, a colon or a
# control character. `.`, `..` and hidden names are refused apart (`unsafe_path`).
PATH_PATTERN = r"[^/\\:\x00-\x1f\x7f]+(/[^/\\:\x00-\x1f\x7f]+)*"
TERMS_PATTERN = r"[^\x00-\x1f\x7f]+"

_PATH_RE = re.compile(PATH_PATTERN)
_ID_RE = re.compile(ID_PATTERN)

Denied = Callable[[tuple[str, ...]], bool]


@dataclass(frozen=True)
class ToolAnswer:
    code: str
    text: str  # the harness's line, then the vault's lines after `| `
    results: int = 0  # search hits shown, or numbered lines read
    redactions: int = 0
    relative: str | None = None  # the vault path read: only its keyed hash is stored
    skip: str | None = None  # with `skipped`: the reader's reason (`paths.SKIP_REASONS`)


class _Refused(Exception):
    def __init__(self, code: str, detail: str, skip: str | None = None) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.skip = skip


def _refusal(refused: _Refused) -> ToolAnswer:
    return ToolAnswer(refused.code, f"refused: {refused.code}: {refused.detail}",
                      skip=refused.skip)


def _name_pieces(part: str, fold: bool = True) -> list[str]:
    """A part of a vault path as the rule compares it: without the invisible characters
    (`terminal_safe`), NFKC (full-width letters become plain ones), case folded, split at its
    dots with the blanks around each piece removed and empty pieces dropped (`a.key .md`,
    `a.key..md`), and every trailing `md` piece removed (`a.key.md.md`). With `fold` false,
    the case is kept, for the word rule to see camelCase."""
    name = unicodedata.normalize("NFKC", terminal_safe(part))
    if fold:
        name = name.casefold()
    pieces = [piece.strip() for piece in name.split(".")]
    pieces = [piece for piece in pieces if piece]
    while len(pieces) > 1 and pieces[-1].casefold() == "md":
        pieces.pop()
    return pieces


def _is_latin(char: str) -> bool:
    return unicodedata.name(char, "").startswith("LATIN")


def _word_text(pieces: list[str]) -> str:
    """A name (without its `.md`, case kept) as the word table reads it: the capitals of
    `CONFUSABLE_CAPITALS` made Latin capitals (`ΤΟΚΕΝ` is `TOKEN`; still capitals, so the
    camelCase cut that follows sees them: `TokenΝotes` is `Token Notes`), a blank where a
    lower-case letter meets an upper-case one (`clientSecret` is `client secret`), case
    folded, NFKD without its marks (Mn, Mc, Me: `sécret`, `sêcret` are `secret`), the
    look-alikes of `CONFUSABLES` made Latin (`ѕесrеt` is `secret`), and any other letter that
    is not Latin removed (`pass日word` is `password`, `Notas 日本 trip` is `notas  trip`)."""
    name = "".join(CONFUSABLE_CAPITALS.get(char, char) for char in ".".join(pieces))
    split ="".join(f" {char}" if index and name[index - 1].islower() and char.isupper()
                    else char for index, char in enumerate(name))
    plain = (char for char in unicodedata.normalize("NFKD", split.casefold())
             if not unicodedata.category(char).startswith("M"))
    mapped = (CONFUSABLES.get(char, char) for char in plain)
    return "".join(char for char in mapped if not char.isalpha() or _is_latin(char))


def _hides_a_word(pieces: list[str]) -> bool:
    """Whether a name holds a word of the table of D17 (`DENIED_*`), in time linear in its
    length: the words are the runs of letters, the squeezed name its letters and digits
    joined (`pass+word`, `p.a.s.s.w.o.r.d`, `api_key`)."""
    text = _word_text(pieces)
    squeezed = "".join(char for char in text if char.isalnum())
    words: list[str] = []
    run: list[str] = []
    for char in text + " ":
        if char.isalpha():
            run.append(char)
        elif run:
            words.append("".join(run))
            run = []
    if any(word in squeezed for word in DENIED_LONG_WORDS) or squeezed in DENIED_SQUEEZED:
        return True
    if words and words[0] in DENIED_FIRST_WORDS:
        return True
    return any(word.endswith(DENIED_ENDINGS) or word in DENIED_WORDS for word in words)


def denied_name(parts: tuple[str, ...]) -> bool:
    """Whether a vault path names what is never read: a part that holds a word of a secret
    (`_hides_a_word`), starts like a private key file or `.env`, or ends with a key file's
    extension."""
    for part in parts:
        pieces = _name_pieces(part)
        if not pieces:
            continue
        if _hides_a_word(_name_pieces(part, fold=False)):
            return True
        if pieces[0].startswith(DENIED_PREFIXES) or terminal_safe(part).lstrip().startswith(
                ".") and pieces[0].startswith("env"):
            return True
        if len(pieces) > 1 and pieces[-1] in DENIED_EXTENSIONS:
            return True
    return False


def _refused_name(parts: tuple[str, ...], denied: Denied | None) -> bool:
    return denied_name(parts) or (denied is not None and denied(parts))


def handle(relative: str) -> str:
    """The short, stable name a search prints for a note, which `memory.read` takes as `id`:
    it lets a plan name a note whose path is longer than PATH_MAX_CHARS or has characters the
    plan cannot spell the same way (another Unicode normalisation)."""
    digest = hashlib.sha256((HANDLE_DOMAIN + relative).encode("utf-8", "surrogatepass"))
    return "note-" + digest.hexdigest()[:12]


# -- the layer of a note (design, «La estructura del vault, capa a capa») ---------------------------


def _is_preference(note: Note, raw: bytes, provenance: Provenance | None) -> bool:
    """A note the owner dictated with `/remember` whose bytes the harness still backs (D1):
    the same check as the section of preferences, whatever its project."""
    parts = note.relative.split("/")
    fields = note.frontmatter.fields
    if provenance is None or len(parts) != 2 or parts[0] != PREFERENCE_DIR:
        return False
    if not (note.frontmatter.syntax_ok and fields.get("source") == "ai-harness"
            and fields.get("origin") == "owner" and fields.get("type") in PREFERENCE_TYPES):
        return False
    ident = fields.get("memory_id")
    return provenance(raw, ident if isinstance(ident, str) else None, note.relative) == APPLIED


def layer(relative: str, preference: bool = False, captured: bool = False) -> str:
    """Which layer of the vault's structure a note belongs to, by its path; `captured`: the
    harness's capture of a turn (memory-capture D9), material of a conversation, never a
    preference."""
    if captured:
        return "captura"
    parts = relative.split("/")
    top = parts[0]
    if relative == "_index.md" or (top == PREFERENCE_DIR and len(parts) == 2 and (
            parts[1] == "MEMORY.md" or parts[1].startswith("MEMORY-"))):
        return "índice"
    if top == PREFERENCE_DIR:
        return "preferencia" if preference else "memoria-cc"
    if top == "Lecciones":
        return "lección"
    if top == "Decisiones":
        return "decisión"
    if relative == "Memoria/contexto-reciente.md":
        return "contexto"
    if top == "Memoria" and len(parts) > 2 and parts[1] == "Suenos":
        return "sueño"
    if top == "Memoria":
        return "curado"
    if top == PROJECTS_DIR:
        return "sesión" if len(parts) == 4 and parts[2] == "sessions" else "proyecto"
    if top == "daily":
        return "diario"
    if top == "agents":
        return "agentes"
    return "nota"


def _load(file: VaultFile) -> tuple[Note, bytes]:
    raw = read_vault_file(file)
    text = decode(raw)
    frontmatter, body = parse_frontmatter(text)
    return Note(file.relative, text, body, frontmatter, hashlib.sha256(raw).hexdigest(),
                len(raw)), raw


def _field(note: Note, name: str) -> str:
    value = note.frontmatter.fields.get(name)
    return value if isinstance(value, str) and value else "-"


def _encodable(text: str) -> str:
    """A name that is not UTF-8 reaches Python with surrogates, which no provider takes."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _shown(text: str) -> tuple[str, int]:
    """One line of the vault as the model gets it: cleaned, redacted, withheld if it still
    looks like a credential (on the whole line, before any cut), the delimiters
    neutralised."""
    line = safe_line(_encodable(text))
    kept, withheld = _withheld(line.text)
    return neutralise_delimiters(kept), line.count + withheld


def _cut(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most] + FIELD_CUT_MARK


def _meta(note: Note, name: str) -> tuple[str, int]:
    """A frontmatter field for a header or a row: shown as a line, then cut."""
    text, count = _shown(_field(note, name))
    return _cut(text, FIELD_MAX_CHARS), count


def _shown_path(relative: str) -> tuple[str, int]:
    text, count = _shown(relative)
    return _cut(text, SHOWN_PATH_MAX_CHARS), count


def _bytes(text: str) -> int:
    return len(text.encode("utf-8", "replace"))


# -- memory.search --------------------------------------------------------------------------------


def _terms(raw: str) -> tuple[str, ...]:
    if not isinstance(raw, str) or len(raw) > TERMS_MAX_CHARS:
        raise _Refused("bad_arguments", f"terms takes at most {TERMS_MAX_CHARS} characters")
    terms = tuple(dict.fromkeys(term.casefold() for term in raw.split()))
    if not terms:
        raise _Refused("bad_arguments", "terms must not be empty")
    if len(terms) > QUERY_MAX_TERMS:
        raise _Refused("bad_arguments", f"terms takes at most {QUERY_MAX_TERMS} words")
    return terms


def search_notes(root: Path, terms: str, limit: int = SEARCH_DEFAULT_LIMIT, *,
                 provenance: Provenance | None = None,
                 denied: Denied | None = None, prefs_off: bool = False,
                 session_id: str | None = None) -> ToolAnswer:
    """The notes that hold every term in their path, frontmatter or body, ordered as `memory
    search` orders them (matches desc, `updated` desc, path asc), one line each:
    `| <layer> <path> <handle> (<type>, <updated>) <matches>: <snippet>`, bounded by `limit`
    and by SEARCH_MAX_OUTPUT_BYTES. `root` is the real vault root. `prefs_off`: `/recall
    prefs off` holds, so the owner's checked preferences are left out and counted.
    `session_id`: the captures of that session (memory-capture D9: the conversation in
    course, an echo of what the provider already has) are left out and counted."""
    try:
        words = _terms(terms)
        if not isinstance(limit, int) or not 1 <= limit <= SEARCH_MAX_LIMIT:
            raise _Refused("bad_arguments", f"limit goes from 1 to {SEARCH_MAX_LIMIT}")
    except _Refused as refused:
        return _refusal(refused)
    walk = walk_vault(root)
    skipped = len(walk.skipped)
    omitted = 0
    echoes = 0
    found: list[tuple[int, str, str, Note, bool]] = []
    for file in walk.files:
        if _refused_name(tuple(file.relative.split("/")), denied):
            skipped += 1
            continue
        try:
            note, raw = _load(file)
        except SkippedRead:
            skipped += 1
            continue
        # Before the terms (second review of #73, N2): the count is every checked preference
        # left out, so it says nothing of what one holds.
        preference = _is_preference(note, raw, provenance)
        if preference and prefs_off:
            omitted += 1
            continue
        if session_id is not None and capture_session(note) == session_id:
            echoes += 1  # before the terms too: the count says nothing of what one holds
            continue
        folded = f"{note.relative}\n{note.text}".casefold()
        if not all(term in folded for term in words):
            continue
        matches = sum(folded.count(term) for term in words)
        found.append((matches, note.updated or "", note.relative, note, preference))
    found.sort(key=lambda hit: hit[2])
    found.sort(key=lambda hit: hit[1], reverse=True)
    found.sort(key=lambda hit: hit[0], reverse=True)
    rows: list[str] = []
    redactions = 0
    used = 0
    cut = False
    for matches, _updated, relative, note, preference in found[:limit]:
        snippet, replaced = _snippet(note.text, words)
        # Withheld on the whole line, then cut: a cut never shows the start of a value.
        snippet, withheld = _shown(snippet)
        snippet = _cut(snippet, SNIPPET_MAX_CHARS)
        path, path_count = _shown_path(relative)
        kind, kind_count = _meta(note, "type")
        row = (f"| {layer(relative, preference, is_capture(note))} {path} {handle(relative)} "
               f"({kind}, {note.updated or '-'}) {matches}: {snippet}")
        if used + _bytes(row) + 1 > SEARCH_MAX_OUTPUT_BYTES - 384:  # room for the other lines
            cut = True
            continue  # a row that does not fit is left out; a shorter one may still fit
        rows.append(row)
        used += _bytes(row) + 1
        redactions += replaced + withheld + path_count + kind_count
    more = len(found) - len(rows)
    head = (f"search: {len(rows)} result(s) for {len(words)} term(s), {more} more not shown, "
            f"{skipped} entr{'y' if skipped == 1 else 'ies'} skipped, {redactions} "
            "credential(s) withheld or redacted")
    if omitted:
        head += f", {omitted} preference(s) omitted (preferences off)"
    if echoes:
        head += f", {echoes} capture(s) of this session left out"
    tail = []
    if walk.truncated:
        tail.append(f"[the vault walk stopped at {WALK_MAX_FILES} files: some notes were not "
                    "searched]")
    if walk.captures_left_out:  # memory-capture, review of #75, M2
        tail.append(f"[only the newest {walk.captures_bound} capture(s) were searched; "
                    f"{walk.captures_left_out} older capture(s) left out]")
    if cut:
        tail.append(f"[output cut at {SEARCH_MAX_OUTPUT_BYTES} bytes; narrow the terms]")
    elif more:
        tail.append(f"[{more} more not shown; narrow the terms or raise limit up to "
                    f"{SEARCH_MAX_LIMIT}]")
    if rows:
        tail.append("[read one with memory.read: its path, or its note- id]")
    return ToolAnswer(OK, "\n".join([head, *rows, *tail]), len(rows), redactions)


# -- memory.read ----------------------------------------------------------------------------------


def _check_path(relative: str) -> tuple[str, ...]:
    """The components of a vault path the model named, or `_Refused`; nothing is opened."""
    if not isinstance(relative, str) or not relative or len(relative) > PATH_MAX_CHARS:
        raise _Refused("bad_arguments", f"path takes 1 to {PATH_MAX_CHARS} characters")
    if not _PATH_RE.fullmatch(relative):
        raise _Refused("unsafe_path", "a path is relative to the vault, with / between its "
                       "parts, and no \\, : or control character")
    parts = tuple(relative.split("/"))
    for part in parts:
        if part.startswith(".") or part != part.strip() or part.endswith("."):
            raise _Refused("unsafe_path", "no part of the path may be ., .., hidden, or start "
                           "or end with a blank or a dot")
    return parts


def _exact(base: Path, name: str) -> Path:
    """`base / name` only if the folder lists exactly that name."""
    try:
        names = os.listdir(base)
    except OSError:
        raise _Refused("not_found", "no such note in the vault") from None
    if name not in names:
        raise _Refused("not_found", "no such note in the vault")
    return base / name


def _by_path(root: Path, parts: tuple[str, ...]) -> VaultFile:
    """The note at `parts`, checked component by component as the walk checks it."""
    current = root
    for depth, name in enumerate(parts[:-1], start=1):
        entry = _exact(current, name)
        reason = _dir_skip_reason(entry, name, "/".join(parts[:depth]))
        if reason is not None:
            raise _Refused("skipped", f"the reader does not read it ({reason})", reason)
        if not entry.is_dir():
            raise _Refused("not_found", "no such note in the vault")
        current = entry
    relative = "/".join(parts)
    if relative.startswith(ARCHIVE_DIR + "/"):  # never: the folder is skipped above
        raise _Refused("skipped", f"the reader does not read it ({SKIP_ARCHIVE})", SKIP_ARCHIVE)
    entry = _exact(current, parts[-1])
    reason = _file_skip_reason(entry, parts[-1], root)
    if reason is None and not parts[-1].endswith(NOTE_SUFFIX):
        reason = "not-markdown"
    if reason is not None:
        raise _Refused("skipped", f"the reader does not read it ({reason})", reason)
    try:
        info = entry.lstat()
    except OSError:
        raise _Refused("skipped", "the reader does not read it (unreadable)",
                       "unreadable") from None
    return VaultFile(entry, relative, info.st_size, info.st_dev, info.st_ino)


def _by_id(root: Path, ident: str) -> VaultFile:
    if not isinstance(ident, str) or not _ID_RE.fullmatch(ident):
        raise _Refused("bad_arguments", "id is a memory_id (mem-…) or a note- id a search "
                       "printed")
    if ident.startswith("mem-"):
        for file in list_folder(root, PREFERENCE_DIR):
            try:
                note, _ = _load(file)
            except SkippedRead:
                continue
            if note.frontmatter.fields.get("memory_id") == ident:
                return file
    else:
        for file in walk_vault(root).files:
            if handle(file.relative) == ident:
                return file
    raise _Refused("not_found", "no note in the vault has that id")


def read_note(root: Path, *, path: str | None = None, ident: str | None = None,
              offset: int = 1, limit: int = READ_DEFAULT_LINES,
              provenance: Provenance | None = None,
              denied: Denied | None = None, prefs_off: bool = False) -> ToolAnswer:
    """The numbered lines of one note, by its vault `path` or by `ident` (exactly one),
    from line `offset`, at most `limit` lines and READ_MAX_OUTPUT_BYTES, its header
    included. `root` is the real vault root. `prefs_off`: `/recall prefs off` holds, so
    the owner's checked preference is refused (`prefs_off`) whatever route named it."""
    relative = path
    try:
        if (path is None) == (ident is None):
            raise _Refused("bad_arguments", "give exactly one of path or id")
        if not isinstance(offset, int) or not 1 <= offset <= READ_MAX_OFFSET:
            raise _Refused("bad_arguments", f"offset goes from 1 to {READ_MAX_OFFSET}")
        if not isinstance(limit, int) or not 1 <= limit <= READ_MAX_LINES:
            raise _Refused("bad_arguments", f"limit goes from 1 to {READ_MAX_LINES}")
        if path is not None:
            parts = _check_path(path)
            if _refused_name(parts, denied):
                raise _Refused("denied_name", "this name is never read by the harness")
            file = _by_path(root, parts)
        else:
            file = _by_id(root, ident)
            relative = file.relative
            if _refused_name(tuple(file.relative.split("/")), denied):
                raise _Refused("denied_name", "this name is never read by the harness")
        try:
            note, raw = _load(file)
        except SkippedRead as skipped:
            raise _Refused("skipped", f"the reader does not read it ({skipped.reason})",
                           skipped.reason) from None
    except _Refused as refused:
        answer = _refusal(refused)
        return ToolAnswer(answer.code, answer.text, skip=answer.skip,
                          relative=relative if refused.code not in ("bad_arguments",
                                                                    "unsafe_path") else None)
    preference = _is_preference(note, raw, provenance)
    if preference and prefs_off:
        return ToolAnswer("prefs_off", "refused: prefs_off: this note is one of the owner's "
                          "dictated preferences, and /recall prefs off holds for the session",
                          relative=file.relative)
    cleaned = safe_text(_encodable(note.text))
    kept, withheld = _withheld(cleaned.text)
    lines = neutralise_delimiters(kept).split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    total = len(lines)
    if offset > max(total, 1):
        return ToolAnswer("offset_out_of_range", f"refused: offset_out_of_range: the note has "
                          f"{total} lines", relative=file.relative)
    shown_path, path_count = _shown_path(file.relative)
    kind, kind_count = _meta(note, "type")
    redactions = cleaned.count + withheld + path_count + kind_count
    meta = (f"read: {shown_path} ({layer(file.relative, preference, is_capture(note))}, {kind}, "
            f"{note.updated or '-'})")
    # The header counts in the bound: its fixed part now, and room for its span, its count
    # and the continuation line.
    budget = READ_MAX_OUTPUT_BYTES - _bytes(meta) - 256
    rows: list[str] = []
    used = 0
    last = offset - 1
    cut = False
    for number in range(offset, min(total, offset + limit - 1) + 1):
        text = lines[number - 1]
        if len(text) > LINE_MAX_CHARS:
            text = text[:LINE_MAX_CHARS] + LINE_CUT_MARK
        row = f"| {number:>6}  {text}".rstrip() if text else f"| {number:>6}"
        if used + _bytes(row) + 1 > budget:
            cut = True
            break
        rows.append(row)
        used += _bytes(row) + 1
        last = number
    span = f"lines {offset}-{last} of {total}" if rows else f"no lines of {total}"
    head = f"{meta}, {span}, {redactions} credential(s) withheld or redacted"
    tail = []
    if cut:
        tail.append(f"[output cut at {READ_MAX_OUTPUT_BYTES} bytes; continue with offset "
                    f"{last + 1}]")
    elif last < total:
        tail.append(f"[{total - last} more lines; continue with offset {last + 1}]")
    return ToolAnswer(OK, "\n".join([head, *rows, *tail]), len(rows), redactions,
                      file.relative)


__all__ = ["CODES", "OK", "SKIP_HIDDEN", "ToolAnswer", "handle", "layer", "read_note",
           "search_notes", "walk_vault"]
