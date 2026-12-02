"""The capture of one turn of the conversation (memory-capture D1-D5, D8-D10). Pure: no disk,
no database, no clock of its own; the moment, the session and the machine come from the caller.

What a capture is: a NEW note of the vault, one per completed turn, as the `Stop` hook of
`claude-memory-system` writes one per turn (`scripts/memoria-capture.sh` at `92b19ea`, lines
59-64 and 221-273): `projects/<project>/sessions/<date>-<time>-harness-<id8>.md`, or
`daily/<date>-<time>-harness-<id8>.md` without a project. Its frontmatter is the one of the
owner's session notes plus the harness's provenance (`source: ai-harness`, `origin: capture`,
`capture_id`, `turn`); its body, the person's message, the answer shown and a short trace of
actions (tools used, files written, commands run with their exit code), never what a tool
returned.

Every text is cleaned (controls), redacted (credentials of a known form), each line that still
looks like a credential is withheld whole (`harness.text.credential_lines`, the rule of the
preferences, the start block, `memory.*` and `/run`), and written inert for Obsidian as a
`/remember` note is (`note_text.make_note_inert`); a line that starts with `#` or `---` is
escaped, so no text opens a section, closes the frontmatter or imitates a header. Each part is
bounded in bytes AFTER escaping and cut on a whole character, never inside an entity.

The folder and the name are the harness's alone: no text of the person, the model or the vault
chooses them. The writer (`decisions.write_capture`) checks them again.
"""

from __future__ import annotations

import re
import secrets
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from harness.core.errors import HarnessError
from harness.memory.note_text import block, inline, make_note_inert
from harness.memory.notes import Note
from harness.memory.paths import (
    CAPTURE_DIR,
    PROJECTS_DIR,
    is_capture_dir,
    is_safe_file_name,
    validate_project_slug,
)
from harness.text.credential_lines import WITHHELD_LINE, credential_line
from harness.text.safe_text import safe_line, safe_text

CAPTURE_ENV = "HARNESS_MEMORY_CAPTURE"
ORIGIN = "capture"
SOURCE = "ai-harness"
NOTE_TYPE = "session"
SESSIONS_DIR = "sessions"
DAILY_DIR = "daily"
# Review of #75, M2-M4: the harness's own subfolder of `sessions/` and `daily/`, which the
# owner's scripts never list (`ls sessions/*.md`, `ls daily/*.md`, `find -maxdepth 1`).
HARNESS_DIR = CAPTURE_DIR
ID_PREFIX = "cap-"
ID_HEX_CHARS = 16
NAME_HEX_CHARS = 8
NOTE_SUFFIX = ".md"
WITHHELD = WITHHELD_LINE

# The bounds (D5), in bytes of the text as written (after escaping).
MESSAGE_MAX_BYTES = 1200
ANSWER_MAX_BYTES = 2000
TRACE_MAX_BYTES = 1200
NOTE_MAX_BYTES = 6144
TOOLS_MAX = 12
FILES_MAX = 10
COMMANDS_MAX = 5
PATH_MAX_CHARS = 160
COMMAND_MAX_CHARS = 200
SESSION_MAX = 100  # captures of one session
DAY_MAX = 200  # captures of one local day, every session of this data directory
ELLIPSIS = "…"

_NAME_RE = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}-harness-[0-9a-f]{8}\.md")
# memory-curator D4: the name of a session digest, in the same capture folder. Never a
# capture's name (`resumen-` stands where a capture has its eight hex) nor one of the owner's.
DIGEST_NAME_RE = re.compile(r"\d{4}-\d{2}-\d{2}-\d{6}-harness-resumen-[0-9a-f]{8}\.md")
ORIGIN_CURATED = "curated"
DIGEST_MAX_BYTES = 12 * 1024  # memory-curator D4: the whole digest, as written
_HEX = frozenset("0123456789abcdef")


@dataclass(frozen=True)
class Command:
    """A command the agent ran in the work folder: its PROGRAM only (review of #75, M1: an
    argument can hold a password in clear), and its exit code (None: it
    was stopped before it exited)."""

    program: str
    exit_code: int | None


@dataclass(frozen=True)
class Turn:
    """What the conversation knows of a completed turn, before any cleaning."""

    message: str  # what the person typed (without `/agent` or `/plan`)
    answer: str  # the final answer shown
    tools: tuple[str, ...] = ()  # `server.tool`, once per step that ran
    files: tuple[str, ...] = ()  # paths the agent wrote or edited in the work folder
    commands: tuple[Command, ...] = ()  # commands it ran
    kind: str = "chat"  # chat, or agent
    outcome: str = "completed"  # the loop's reason (answer, cap), or completed


@dataclass(frozen=True)
class CaptureNote:
    folder: tuple[str, ...]  # `capture_folder(project)`
    name: str
    text: str  # `\n` line ends, UTF-8, at most NOTE_MAX_BYTES
    withheld: int  # lines withheld whole because they looked like a credential
    redacted: int  # credentials of a known form masked

    @property
    def relative(self) -> str:
        return "/".join((*self.folder, self.name))

    @property
    def data(self) -> bytes:
        return self.text.encode("utf-8")


# -- where and under which name (D1) --------------------------------------------------------------


def capture_folder(project: str | None) -> tuple[str, ...]:
    """The only two folders a capture may go to: the sessions of the session's project, or
    `daily/` without one. Raises ValueError for a project that is not a slug."""
    if project is None:
        return (DAILY_DIR, HARNESS_DIR)
    try:
        validate_project_slug(project)
    except HarnessError:
        raise ValueError("not a project slug") from None
    return (PROJECTS_DIR, project, SESSIONS_DIR, HARNESS_DIR)


def new_capture_id() -> str:
    return ID_PREFIX + secrets.token_hex(ID_HEX_CHARS // 2)


def is_capture_id(raw: str) -> bool:
    body = raw[len(ID_PREFIX):]
    return raw.startswith(ID_PREFIX) and len(body) == ID_HEX_CHARS and set(body) <= _HEX


def capture_file_name(moment: datetime, ident: str) -> str:
    if not is_capture_id(ident):
        raise ValueError("not a capture identifier")
    name = (f"{moment:%Y-%m-%d-%H%M%S}-harness-"
            f"{ident[len(ID_PREFIX):][:NAME_HEX_CHARS]}{NOTE_SUFFIX}")
    if not is_capture_name(name):
        raise ValueError("not a capture name")
    return name


def is_capture_name(name: str) -> bool:
    """The exact form of a capture's name: never one the owner's capture writes (theirs end
    in `<HHMMSS>.md`), never hidden, never a path."""
    return bool(_NAME_RE.fullmatch(name)) and is_safe_file_name(name)


# -- cleaning and bounds (D3, D5) ----------------------------------------------------------------


def _clean(text: str) -> tuple[str, int, int]:
    """(text cleaned, redacted and with credential lines withheld; lines withheld;
    credentials masked). Not escaped yet."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = safe_text(text)
    lines = cleaned.text.split("\n")
    withheld = 0
    for number, line in enumerate(lines):
        if credential_line(line):
            lines[number] = WITHHELD_LINE
            withheld += 1
    return "\n".join(lines), withheld, cleaned.count


def _clean_line(text: str) -> tuple[str, int, int]:
    """One line (a path, a command): cleaned, redacted, withheld if it looks like a
    credential, then escaped inline."""
    cleaned = safe_line(" ".join(text.replace("\r", " ").split()))
    if credential_line(cleaned.text):
        return WITHHELD_LINE, 1, cleaned.count
    return inline(cleaned.text, make_note_inert), 0, cleaned.count


def _utf8(text: str) -> int:
    return len(text.encode("utf-8"))


def _cut_inline(text: str, max_bytes: int) -> str:
    """At most `max_bytes` with the mark, cut on a whole character and never inside an
    entity (`&…;`)."""
    if _utf8(text) <= max_bytes:
        return text
    room = max_bytes - _utf8(ELLIPSIS)
    out: list[str] = []
    used = 0
    for char in text:
        size = _utf8(char)
        if used + size > room:
            break
        out.append(char)
        used += size
    cut = "".join(out)
    amp = cut.rfind("&")
    if amp != -1 and ";" not in cut[amp:]:
        cut = cut[:amp]  # an entity cut in two would read as text
    return cut.rstrip() + ELLIPSIS


def _bounded(text: str, max_bytes: int) -> str:
    """Escaped lines joined, at most `max_bytes`: whole lines first, the last one cut."""
    if _utf8(text) <= max_bytes:
        return text
    budget = max_bytes - _utf8("\n" + ELLIPSIS)  # always room for a closing mark
    kept: list[str] = []
    used = 0
    for line in text.split("\n"):
        separator = 1 if kept else 0
        if used + separator + _utf8(line) <= budget:
            kept.append(line)
            used += separator + _utf8(line)
            continue
        rest = budget - used - separator
        # The line does not fit: its start, marked, or the mark alone on a line of its own.
        kept.append(_cut_inline(line, rest) if rest > _utf8(ELLIPSIS) else ELLIPSIS)
        break
    return "\n".join(kept)


def _part(text: str, max_bytes: int, empty: str) -> tuple[str, int, int]:
    cleaned, withheld, redacted = _clean(text)
    escaped = block(cleaned.strip("\n"), make_note_inert)
    if not escaped.strip():
        return empty, withheld, redacted
    return _bounded(escaped, max_bytes), withheld, redacted


def _trace_item(shown: str) -> str:
    """An item of a line of actions, escaped so that it cannot hold the separator of the
    tools and the files (`, `) or a count of the rest (` y N más`): the curator reads the list
    back item by item (memory-curator, review of #79, item 7). Applied after `_clean_line`, so
    `&` is already escaped and these entities are the harness's own. Not applied to a program:
    it has no blank (`program_name`), and the curator reads the commands one at a time."""
    shown = shown.replace(",", "&#44;").replace(" y ", "&#32;y ")
    return "&#121;" + shown[1:] if shown.startswith("y ") else shown  # `, y 3 más`


ITEM_CUT = "&#8230;"


def _trace_cut(shown: str, max_bytes: int) -> str:
    """An item of the actions at most `max_bytes`, its `…` written as an entity and its own
    cut marked with that entity: a bare `…` at the end of a line of actions is then only ever
    the cut of the whole trace at TRACE_MAX_BYTES (second review of #79, item 2). An item that
    is not cut and holds no `…` keeps its bytes."""
    shown = shown.replace(ELLIPSIS, ITEM_CUT)
    if _utf8(shown) <= max_bytes:
        return shown
    room = max_bytes - _utf8(ITEM_CUT) + _utf8(ELLIPSIS)
    return _cut_inline(shown, room).removesuffix(ELLIPSIS) + ITEM_CUT


def _trace(turn: Turn) -> tuple[str, int, int]:
    withheld = redacted = 0
    lines: list[str] = []
    if turn.tools:
        counts = Counter(turn.tools)
        names = []
        for name, count in counts.most_common(TOOLS_MAX):
            shown, w, r = _clean_line(name)
            withheld, redacted = withheld + w, redacted + r
            names.append(f"{_trace_cut(_trace_item(shown), 80)}×{count}")
        more = len(counts) - TOOLS_MAX
        lines.append("- Herramientas: " + ", ".join(names) + (f" y {more} más" if more > 0
                                                              else ""))
    if turn.files:
        paths = []
        for path in turn.files[:FILES_MAX]:
            shown, w, r = _clean_line(path)
            withheld, redacted = withheld + w, redacted + r
            paths.append(_trace_cut(_trace_item(shown), PATH_MAX_CHARS))
        more = len(turn.files) - FILES_MAX
        lines.append("- Ficheros escritos: " + ", ".join(paths)
                     + (f" y {more} más" if more > 0 else ""))
    if turn.commands:
        shown_commands = []
        for command in turn.commands[:COMMANDS_MAX]:
            shown, w, r = _clean_line(program_name(command.program))
            withheld, redacted = withheld + w, redacted + r
            code = (f"exit {command.exit_code}" if command.exit_code is not None
                    else "sin código de salida (parada)")
            shown_commands.append(f"{_trace_cut(shown, COMMAND_MAX_CHARS)} → {code}")
        more = len(turn.commands) - COMMANDS_MAX
        lines.append("- Órdenes: " + "; ".join(shown_commands)
                     + (f" y {more} más" if more > 0 else ""))
    if not lines:
        lines.append("- Ninguna: el turno no usó herramientas")
    return _bounded("\n".join(lines), TRACE_MAX_BYTES), withheld, redacted


# -- the note (D2) ----------------------------------------------------------------------------------


def render_capture(turn: Turn, *, session_id: str, project: str | None, machine: str,
                   ident: str, number: int, moment: datetime) -> CaptureNote:
    """The whole capture of a turn. Same inputs, same bytes. Raises ValueError when a value
    of the harness is not valid (machine, project, identifier, number, session)."""
    # Here, not at the top: `remember` imports `context`, which reads `is_capture` from here.
    from harness.memory.remember import MACHINE_ENV, RememberRefused, check_machine

    folder = capture_folder(project)
    try:
        machine = check_machine(machine)
    except RememberRefused:
        raise ValueError(f"{MACHINE_ENV} is not a valid machine name") from None
    if not isinstance(number, int) or number < 1:
        raise ValueError("the turn number starts at 1")
    if not session_id or not all(c in "0123456789abcdef-" for c in session_id):
        raise ValueError("not a session identifier")
    name = capture_file_name(moment, ident)
    when = moment.strftime("%Y-%m-%d")
    message, w1, r1 = _part(turn.message, MESSAGE_MAX_BYTES, "*(vacío)*")
    answer, w2, r2 = _part(turn.answer, ANSWER_MAX_BYTES, "*(sin texto)*")
    trace, w3, r3 = _trace(turn)
    withheld, redacted = w1 + w2 + w3, r1 + r2 + r3
    kind = "agente" if turn.kind == "agent" else "chat"
    outcome = _clean_line(turn.outcome)[0][:40]
    lines = ["---", f"type: {NOTE_TYPE}", f"machine: {machine}", f"session_id: {session_id}"]
    if project is not None:
        lines += [f"project: {project}", f"project_slug: {project}"]
    lines += [f"created: {when}", f"updated: {when}", "tags:", "  - ai-harness"]
    if project is not None:
        lines.append(f"  - {project}")
    lines += [f"source: {SOURCE}", f"origin: {ORIGIN}", f"capture_id: {ident}",
              f"turn: {number}", "---",
              f"# Turno {moment:%Y-%m-%d %H:%M:%S}", ""]
    if project is not None:
        lines += [f"**Proyecto:** {project}", ""]
    lines += [
        "## Mensaje de la persona", message, "",
        "## Respuesta (fragmento)", answer, "",
        "## Acciones", trace, "",
        "## Metadatos",
        f"- Sesión: {session_id}",
        f"- Captura: {ident}, turno {number}, {kind} ({outcome})",
        f"- Retenido: {withheld} línea(s) que parecían una credencial; {redacted} "
        "credencial(es) enmascarada(s)",
        "",
    ]
    text = "\n".join(lines)
    if _utf8(text) > NOTE_MAX_BYTES:  # cannot happen with the bounds above; checked anyway
        raise ValueError("the capture is larger than its bound")
    return CaptureNote(folder, name, text, withheld, redacted)


# -- what a capture is, read back (D8, D9) ------------------------------------------------------


def in_capture_folder(relative: str) -> bool:
    """A note directly inside `projects/<p>/sessions/harness/` or `daily/harness/`, by its
    path alone (what the project block leaves out, whatever its frontmatter says)."""
    return is_capture_dir(relative.rpartition("/")[0]) and "/" in relative


def program_name(words: str) -> str:
    """The program of a command, without its folder or any argument: `/usr/bin/docker login
    -p x` is `docker`, `C:\\Tools\\curl.exe -u a:b` is `curl.exe`."""
    first = words.split()[0] if words.split() else ""
    return first.replace("\\", "/").rpartition("/")[2][:64]


def is_capture(note: Note) -> bool:
    """A note in a capture folder whose frontmatter says it is the harness's capture. The
    fields can be copied: this only labels a note (`captura`) or leaves it out as an echo;
    it never makes it anything but data."""
    fields = note.frontmatter.fields
    return (note.frontmatter.syntax_ok and in_capture_folder(note.relative)
            and fields.get("source") == SOURCE and fields.get("origin") == ORIGIN
            and fields.get("type") == NOTE_TYPE)


def is_digest_name(name: str) -> bool:
    """The exact form of a session digest's name (memory-curator D4)."""
    return (bool(DIGEST_NAME_RE.fullmatch(name)) and is_safe_file_name(name)
            and not is_capture_name(name))


def is_digest(note: Note) -> bool:
    """A note directly in a capture folder, with a digest's name, whose frontmatter says it is
    the harness's session digest (memory-curator D13). Like `is_capture`, the fields can be
    copied: this only labels a note (`resumen`); it never makes it anything but data."""
    fields = note.frontmatter.fields
    return (note.frontmatter.syntax_ok and in_capture_folder(note.relative)
            and is_digest_name(note.relative.rpartition("/")[2])
            and fields.get("source") == SOURCE and fields.get("origin") == ORIGIN_CURATED
            and fields.get("type") == NOTE_TYPE)


def capture_session(note: Note) -> str | None:
    value = note.frontmatter.fields.get("session_id") if is_capture(note) else None
    return value if isinstance(value, str) else None


# -- the switch of the environment (D10) -----------------------------------------------------------


def capture_setting(environ: Mapping[str, str]) -> tuple[bool, str | None]:
    """(on, why it is off). Unset or `on`: on. `off`, or any other value: off (fails
    closed: a wrong value never writes)."""
    value = environ.get(CAPTURE_ENV)
    if value is None or value == "on":
        return True, None
    if value == "off":
        return False, f"{CAPTURE_ENV}=off"
    return False, f"{CAPTURE_ENV} is neither on nor off"
