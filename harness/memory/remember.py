"""A note the owner dictates with `/remember`: its identifier, name and render (memory-remember
D3-D5). Pure: no disk, no clock, no environment.

The note follows the frontmatter and the file naming of `claude-memory-system` (commit
`92b19ea`, `docs/convenciones.md`), so that the owner's own tools index it: `type`, `machine`,
`created`, `updated`, `tags` and a quoted `description`, in that order, then the harness's own
provenance fields, which those tools ignore: `source: ai-harness`, `origin` (who wrote the
text: `owner` here; `model` is reserved for the notes a model will propose, which the memory
must not recall before the owner confirms them), `memory_id` and `run_id`. The file is
`Memoria-CC/<type>_<slug>-<id8>.md`. The body is the owner's text, escaped by the same rules as
a decision note (`note_text`), under a heading made of its first line.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

from harness.memory.context import NOTE_MAX_BYTES, header_path
from harness.memory.note_text import block, inline, make_note_inert, slug_for
from harness.memory.notes import parse_frontmatter
from harness.memory.paths import is_safe_file_name, validate_project_slug
from harness.text.safe_text import neutralise_delimiters, safe_line, safe_text

MEMORY_DIR = "Memoria-CC"  # the folder of the owner's system for notes with a type prefix
NOTE_TYPES = ("feedback", "user", "reference", "project")
DEFAULT_TYPE = "feedback"
ORIGINS = ("owner", "model")
MACHINE_ENV = "HARNESS_MEMORY_MACHINE"
ID_DOMAIN = "ai-harness/memory/v1\n"
ID_PREFIX = "mem-"
ID_HEX_CHARS = 16
TEXT_MAX_CHARS = 1500
TITLE_MAX_CHARS = 80
DESCRIPTION_MAX_CHARS = 150
SLUG_FALLBACK = "nota"
NOTE_SUFFIX = ".md"
ELLIPSIS = "…"
_MACHINE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_HEX = frozenset("0123456789abcdef")


class RememberRefused(Exception):
    """A controlled refusal of a note: nothing was shown or written. `code` is stored."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class NoteDraft:
    """What a note is made of, already checked by the caller (`remember_flow.check_text`)."""

    kind: str  # one of NOTE_TYPES
    text: str  # the owner's text: NFC, LF line ends, trimmed, at most TEXT_MAX_CHARS
    project: str | None  # tags the note with this project; None: a global note
    machine: str  # HARNESS_MEMORY_MACHINE, checked by `check_machine`
    origin: str = "owner"  # one of ORIGINS; `/remember` writes `owner` only


# -- checks of the configuration and the arguments --------------------------------------------


def check_machine(raw: str | None) -> str:
    """The value of `machine:`, from its required variable: never the host's name."""
    value = (raw or "").strip()
    if not value:
        raise RememberRefused(
            "machine_not_set", f"{MACHINE_ENV} is not set; give it a short name for this "
            "computer (it is written as machine: in every note; the host name never is)")
    if not _MACHINE_RE.fullmatch(value):
        raise RememberRefused(
            "machine_invalid", f"{MACHINE_ENV} must be 1 to 64 letters, digits, '.', '_' or "
            "'-', starting with a letter or a digit")
    return value


def check_type(raw: str) -> str:
    if raw not in NOTE_TYPES:
        raise RememberRefused("bad_type", "the note type is one of " + ", ".join(NOTE_TYPES))
    return raw


def normalise_text(raw: str) -> str:
    """NFC, LF line ends, trailing blanks of each line and blank lines at both ends removed."""
    text = unicodedata.normalize("NFC", raw).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n").strip()


# -- identifier, title, name ------------------------------------------------------------------


def _identity_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def memory_id(kind: str, project: str | None, text: str) -> str:
    """The same text of the same type and project gives the same identifier (deduplication)."""
    if project is not None:
        validate_project_slug(project)
    digest = hashlib.sha256(
        f"{ID_DOMAIN}{kind}\n{project or '-'}\n{_identity_text(text)}".encode("utf-8")
    ).hexdigest()
    return ID_PREFIX + digest[:ID_HEX_CHARS]


def is_memory_id(raw: str) -> bool:
    body = raw[len(ID_PREFIX):]
    return raw.startswith(ID_PREFIX) and len(body) == ID_HEX_CHARS and set(body) <= _HEX


def _cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a blank when there is one, marked with `…`."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip() + ELLIPSIS


def first_line(text: str) -> str:
    return " ".join(text.split("\n", 1)[0].split())


def title_of(text: str) -> str:
    return _cut(first_line(text), TITLE_MAX_CHARS)


def note_file_name(kind: str, text: str, ident: str) -> str:
    if kind not in NOTE_TYPES or not is_memory_id(ident):
        raise ValueError("not a note type and identifier")
    name = (f"{kind}_{slug_for(title_of(text), SLUG_FALLBACK)}-"
            f"{ident[len(ID_PREFIX):][:8]}{NOTE_SUFFIX}")
    if not is_safe_file_name(name):  # cannot happen with the slug rules; checked anyway
        raise ValueError(f"unsafe note file name {name!r}")
    return name


# -- render -----------------------------------------------------------------------------------


def _utf8(text: str) -> int:
    return len(text.encode("utf-8"))


def recall_size(note: str, relative: str, kind: str, day: date,
                project: str | None) -> tuple[int, int]:
    """(body bytes, bytes in a project's context) of a rendered note, as recall will see it:
    the body without its frontmatter, cleaned and neutralised like `context._render` does it,
    and its one-line header (independent review of fdca5f3, BAJA-1). A body over recall's own
    NOTE_MAX_BYTES would be cut, so `/remember` refuses it; recall is not changed."""
    _, body = parse_frontmatter(note)
    body_text = neutralise_delimiters(safe_text(body.strip("\n")).text)
    header = safe_line(f"--- {header_path(relative, project or '')} ({kind}, {day.isoformat()})")
    header_text = neutralise_delimiters(header.text)
    body_bytes = _utf8(body_text)
    return body_bytes, _utf8(header_text) + body_bytes + 2  # two newlines


def fits_recall(body_bytes: int) -> bool:
    return body_bytes <= NOTE_MAX_BYTES


def _quoted(text: str) -> str:
    """A YAML double-quoted scalar on one line: what the owner's Dream requires of a
    `description:` (a plain `: ` would break the YAML)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_note(draft: NoteDraft, day: date, run_id: str) -> str:
    """The whole note, as text with `\\n` line ends. Same inputs, same bytes."""
    if draft.kind not in NOTE_TYPES or draft.origin not in ORIGINS:
        raise ValueError("not a note type or origin")
    check_machine(draft.machine)
    ident = memory_id(draft.kind, draft.project, draft.text)
    when = day.isoformat()
    tags = f"[{draft.project}]" if draft.project else "[]"
    description = _quoted(inline(_cut(first_line(draft.text), DESCRIPTION_MAX_CHARS),
                                make_note_inert))
    lines = [
        "---",
        f"type: {draft.kind}",
        f"machine: {draft.machine}",
        f"created: {when}",
        f"updated: {when}",
        f"tags: {tags}",
        f"description: {description}",
        "source: ai-harness",
        f"origin: {draft.origin}",
        f"memory_id: {ident}",
        f"run_id: {run_id}",
        "---",
        f"# {inline(title_of(draft.text), make_note_inert)}",
        "",
        block(draft.text, make_note_inert),
        "",
    ]
    return "\n".join(lines)
