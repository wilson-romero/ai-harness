"""The curator without a model, its pure part (memory-curator D1-D5, D9, D10).

Pure: no disk, no database, no clock of its own. The caller gives it the text of captures it
has already proved to be the harness's own and intact (HMAC of path and bytes against their
`memory_captures` row, `harness/curation_plan.py`), the activity of each session and the
moment; this module reads a capture back, groups captures by session, says whether a session
is closed, and renders what a pass would write: the session digest (D4) and the line of
recent context (D5). It writes nothing; slice D1 of the change writes nothing in the vault.

The text of a capture is untrusted: it holds what the person typed and what the model
answered, which may repeat whatever the model read. Every text that leaves this module is
cleaned again with TODAY's rules (D10): controls out, credentials of a known form masked, each
line that looks like a credential withheld whole (`credential_lines`), `<<<`/`>>>`
neutralised, inert for Obsidian (`note_text.make_note_inert`) and on one line inside a list
item, so no text opens a section, closes the frontmatter or imitates the context line's
marker. A path or a program that names what is never read (`tools.denied_name`) is left out
whole. Every bound is measured in bytes AFTER escaping.

The line of recent context, which the harness and the owner's own Claude Code load by
themselves, holds only what the person typed and facts the harness saw (counts, programs and
their exit codes, the digest's path): never a word of the model's answers (D5, D9). The
answers' fragments live only in the digest, under a heading that says whose text they are.
"""

from __future__ import annotations

import re
import secrets
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from harness.memory.capture import COMMANDS_MAX as CAPTURE_COMMANDS_MAX
from harness.memory.capture import ELLIPSIS, ID_PREFIX, ORIGIN, SOURCE, _cut_inline
from harness.memory.capture import FILES_MAX as CAPTURE_FILES_MAX
from harness.memory.capture import TOOLS_MAX as CAPTURE_TOOLS_MAX
from harness.memory.capture import DIGEST_MAX_BYTES, ORIGIN_CURATED, is_capture_id
from harness.memory.capture import is_capture_name
from harness.memory.capture import is_digest_name  # noqa: F401 - re-exported
from harness.memory.note_text import inline, make_note_inert
from harness.memory.notes import parse_frontmatter
from harness.memory.paths import is_capture_dir, is_safe_file_name
from harness.memory.remember import RememberRefused, check_machine
from harness.memory.tools import denied_name
from harness.text.credential_lines import WITHHELD_LINE, credential_line
from harness.text.safe_text import safe_line, safe_text

CURATION_ID_PREFIX = "cur-"
CURATION_ID_HEX_CHARS = 16
NAME_HEX_CHARS = 8
NOTE_TYPE = "session"
# D3: a session is closed when it is not the one open in this process, its last capture
# attempt is at least this old and none of its rows is still pending.
CLOSED_AFTER = timedelta(minutes=60)
# D4: the digest's bounds, in bytes of the text as written (after escaping).
MESSAGE_MAX_BYTES = 200
MESSAGES_MAX = 40
ANSWER_MAX_BYTES = 300
ANSWERS_MAX = 20
FILES_MAX = 20
COMMANDS_MAX = 20
TOOLS_MAX = 20
# D5: the line of recent context.
BULLET_MAX_BYTES = 400
BULLET_MESSAGE_MAX_BYTES = 160
BULLET_PROJECT_MIN_CHARS = 40
# Risks: a session of one turn whose message is shorter than this and that did nothing leaves
# a digest but no line of context.
BULLET_SHORT_MESSAGE_BYTES = 20
# D6: the archive of a capture folder, by the capture's month.
ARCHIVE_DIR = "archivo"
NO_PROJECT = "sin proyecto"

_HEX = frozenset("0123456789abcdef")
# The capture's own sections, in order (capture.render_capture).
_SECTIONS = ("## Mensaje de la persona", "## Respuesta (fragmento)", "## Acciones",
             "## Metadatos")
_EMPTY_MESSAGE = "*(vacío)*"
_EMPTY_ANSWER = "*(sin texto)*"
# Exactly the entities `make_note_inert` writes, and those `capture._trace_item` adds to an
# item of the actions; `&` is escaped first there, so one pass back is exact.
_ENTITIES = {"&amp;": "&", "&#35;": "#", "&lt;": "<", "&#96;": "`", "&#126;": "~",
             "&#37;": "%", "&#91;": "[", "&#58;": ":", "&#40;": "(", "&#44;": ",",
             "&#32;": " ", "&#121;": "y", "&#8230;": "…"}
_ENTITY_RE = re.compile("|".join(re.escape(entity) for entity in _ENTITIES))
# The writer's grammar of `## Acciones` (capture._trace), exactly (review of #79, item 7).
_MORE_RE = re.compile(r" y ([1-9]\d*) más$")
_TOOL_RE = re.compile(r"(.+)×([1-9]\d*)")
_COMMAND_RE = re.compile(r"(\S*|" + re.escape(WITHHELD_LINE)
                         + r") → (exit -?\d+|sin código de salida \(parada\))")
_NO_ACTIONS = "- Ninguna: el turno no usó herramientas"
_ACTION_HEADS = ("- Herramientas", "- Ficheros escritos", "- Órdenes")
# Text that would make a link live, or forge a quote or a separator of the line of context
# (review of #79, item 2): written as entities, after `make_note_inert`.
# Every `http:`/`https:` colon, whatever comes before it, and every `www.`: an autolink needs
# neither a blank nor the start before it (second review of #79, item 4).
_WEB_COLON = re.compile(r"(https?):", re.IGNORECASE)
_WEB_DOT = re.compile(r"(www)\.", re.IGNORECASE)
_QUOTE_ENTITIES = (("«", "&laquo;"), ("»", "&raquo;"), ("·", "&middot;"))
_MARKER = "<!-- {} -->"


class CaptureUnreadable(ValueError):
    """A text that is not a capture of the harness as it writes them; `code` is
    `unparseable` (not its form) or `inconsistent` (its parts disagree)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True)
class CapturedTurn:
    """One capture read back, its texts as the person and the model wrote them (unescaped,
    NOT cleaned: every output cleans them again)."""

    capture_id: str
    session_id: str
    turn: int
    project: str | None
    folder: tuple[str, ...]
    name: str
    moment: datetime  # local, from the capture's name
    message: str
    answer: str
    tools: tuple[tuple[str, int], ...]
    files: tuple[str, ...]
    commands: tuple[tuple[str, str], ...]  # (program, "exit n" or why there is none)
    # The capture lists at most capture.FILES_MAX files and capture.COMMANDS_MAX commands and
    # says how many more; those are counted here.
    files_more: int = 0
    commands_more: int = 0
    # False: the `## Acciones` is off the writer's grammar (an older writer, or a trace cut at
    # its bound), and tools, files and commands are empty because they are unknown.
    trace_ok: bool = True

    @property
    def relative(self) -> str:
        return "/".join((*self.folder, self.name))

    @property
    def acted(self) -> bool:
        return bool(self.tools or self.files or self.commands) or not self.trace_ok


@dataclass(frozen=True)
class SessionActivity:
    """What the database says of a session's capture attempts (rows of any state)."""

    session_id: str
    last_attempt: datetime  # aware
    pending: int


@dataclass(frozen=True)
class SessionGroup:
    session_id: str
    project: str | None
    folder: tuple[str, ...]
    turns: tuple[CapturedTurn, ...]  # in turn order


@dataclass(frozen=True)
class Digest:
    folder: tuple[str, ...]
    name: str
    text: str  # `\n` line ends, UTF-8, at most DIGEST_MAX_BYTES
    captures: tuple[str, ...]
    messages_left_out: int
    answers_left_out: int

    @property
    def relative(self) -> str:
        return "/".join((*self.folder, self.name))

    @property
    def data(self) -> bytes:
        return self.text.encode("utf-8")


# -- identifiers and names (D4, D11) ------------------------------------------------------------


def new_curation_id() -> str:
    return CURATION_ID_PREFIX + secrets.token_hex(CURATION_ID_HEX_CHARS // 2)


def is_curation_id(raw: str) -> bool:
    body = raw[len(CURATION_ID_PREFIX):]
    return (raw.startswith(CURATION_ID_PREFIX) and len(body) == CURATION_ID_HEX_CHARS
            and set(body) <= _HEX)


def marker(curation_id: str) -> str:
    """The mark that ends a line of context: `<!-- cur-<id8> -->`. Text of the person can
    never write it: `<` is always escaped."""
    if not is_curation_id(curation_id):
        raise ValueError("not a curation identifier")
    return _MARKER.format(curation_id[:len(CURATION_ID_PREFIX) + NAME_HEX_CHARS])


def digest_file_name(moment: datetime, ident: str) -> str:
    """`AAAA-MM-DD-HHMMSS-harness-resumen-<id8>.md`: never a capture's name (that has the
    eight hex right after `harness-`) nor one of the owner's (`HHMMSS.md`)."""
    if not is_curation_id(ident):
        raise ValueError("not a curation identifier")
    body = ident[len(CURATION_ID_PREFIX):][:NAME_HEX_CHARS]
    name = f"{moment:%Y-%m-%d-%H%M%S}-harness-resumen-{body}.md"
    if not is_digest_name(name):
        raise ValueError("not a digest name")
    return name


def archive_folder(folder: tuple[str, ...], moment: datetime) -> tuple[str, ...]:
    """Where a capture of `folder` goes once its session is summarised (D6): its own capture
    folder's `archivo/AAAA-MM/`, by the capture's month. Nothing else."""
    if not is_capture_dir("/".join(folder)):
        raise ValueError("not a capture folder")
    return (*folder, ARCHIVE_DIR, f"{moment:%Y-%m}")


# -- reading a capture back (D2) ----------------------------------------------------------------


def _unescape(text: str) -> str:
    return _ENTITY_RE.sub(lambda match: _ENTITIES[match.group(0)], text)


class _OffGrammar(ValueError):
    pass


def _items(rest: str, separator: str, most: int) -> tuple[list[str], int]:
    """The items of a line of actions and how many more it says there are. The count of the
    rest is written only after exactly `most` items."""
    more = 0
    found = _MORE_RE.search(rest)
    if found is not None and found.end() == len(rest):
        rest, more = rest[:found.start()], int(found.group(1))
    items = rest.split(separator)
    if not all(items) or len(items) > most or (more and len(items) != most):
        raise _OffGrammar(rest)
    return items, more


def _commands_of(rest: str) -> tuple[list[tuple[str, str]], int]:
    """The commands' line, read one command at a time: a program has no blank, so it is the
    token before ` → `, and an entity's `;` before that arrow is never taken for the `; `
    between two commands."""
    commands: list[tuple[str, str]] = []
    at = 0
    while True:
        command = _COMMAND_RE.match(rest, at)
        if command is None:
            raise _OffGrammar(rest[at:])
        commands.append((_unescape(command.group(1)), command.group(2)))
        at = command.end()
        if at == len(rest):
            more = 0
            break
        if rest.startswith("; ", at):
            at += 2
            continue
        more_found = _MORE_RE.fullmatch(rest, at)
        if more_found is None:
            raise _OffGrammar(rest[at:])
        more = int(more_found.group(1))
        break
    if len(commands) > CAPTURE_COMMANDS_MAX or (more and len(commands) != CAPTURE_COMMANDS_MAX):
        raise _OffGrammar(rest)
    return commands, more


def _actions(lines: list[str]) -> tuple[tuple[tuple[str, int], ...], tuple[str, ...],
                                        tuple[tuple[str, str], ...], int, int]:
    """`## Acciones` read by the writer's exact grammar: at most one line of each kind, in the
    writer's order, or the line that says there were none. Raises _OffGrammar otherwise, and
    for a trace that ends cut (`…`): a line after it may be missing."""
    tools: list[tuple[str, int]] = []
    files: list[str] = []
    commands: list[tuple[str, str]] = []
    files_more = commands_more = 0
    if lines == [_NO_ACTIONS]:
        return (), (), (), 0, 0
    heads = [line.partition(": ")[0] for line in lines]
    if (not lines or lines[-1].endswith(ELLIPSIS) or len(set(heads)) != len(heads)
            or not set(heads) <= set(_ACTION_HEADS)
            or heads != sorted(heads, key=_ACTION_HEADS.index)):
        raise _OffGrammar("not the writer's lines")
    for line in lines:
        head, _, rest = line.partition(": ")
        if head == "- Herramientas":
            names, _ = _items(rest, ", ", CAPTURE_TOOLS_MAX)
            for item in names:
                tool = _TOOL_RE.fullmatch(item)
                if tool is None:
                    raise _OffGrammar(item)
                tools.append((_unescape(tool.group(1)), int(tool.group(2))))
        elif head == "- Ficheros escritos":
            paths, files_more = _items(rest, ", ", CAPTURE_FILES_MAX)
            files.extend(_unescape(path) for path in paths)
        else:
            found_commands, commands_more = _commands_of(rest)
            commands.extend(found_commands)
    return tuple(tools), tuple(files), tuple(commands), files_more, commands_more


def parse_capture(relative: str, text: str) -> CapturedTurn:
    """The capture at `relative` whose text is `text`, read back. Raises CaptureUnreadable
    for anything that is not exactly a capture of the harness in its own place."""
    if "\r" in text or text.startswith("﻿"):
        raise CaptureUnreadable("unparseable", "not the line ends the harness writes")
    folder_text, _, name = relative.rpartition("/")
    folder = tuple(folder_text.split("/"))
    if not is_capture_dir(folder_text) or not is_capture_name(name):
        raise CaptureUnreadable("inconsistent", "not a capture's folder or name")
    try:
        moment = datetime.strptime(name[:17], "%Y-%m-%d-%H%M%S")
    except ValueError:
        raise CaptureUnreadable("unparseable", "not a moment in the name") from None
    frontmatter, body = parse_frontmatter(text)
    fields = frontmatter.fields
    if not frontmatter.syntax_ok:
        raise CaptureUnreadable("unparseable", "no frontmatter")
    if (fields.get("type"), fields.get("source"), fields.get("origin")) != (
            NOTE_TYPE, SOURCE, ORIGIN):
        raise CaptureUnreadable("inconsistent", "not a capture of the harness")
    ident, session, turn = fields.get("capture_id"), fields.get("session_id"), fields.get("turn")
    if not (isinstance(ident, str) and is_capture_id(ident)
            and ident[len(ID_PREFIX):][:NAME_HEX_CHARS] == name[-11:-3]):
        raise CaptureUnreadable("inconsistent", "its identifier is not its name's")
    if not (isinstance(session, str) and session
            and all(c in "0123456789abcdef-" for c in session)):
        raise CaptureUnreadable("inconsistent", "not a session identifier")
    if not (isinstance(turn, str) and turn.isdigit() and turn.isascii() and int(turn) >= 1):
        raise CaptureUnreadable("inconsistent", "not a turn number")
    project = fields.get("project")
    in_project = folder[0] == "projects"
    if in_project != (project is not None) or (in_project and (
            project != folder[1] or fields.get("project_slug") != project)):
        raise CaptureUnreadable("inconsistent", "its project is not its folder's")
    lines = body.split("\n")
    if f"# Turno {moment:%Y-%m-%d %H:%M:%S}" not in lines[:3]:
        raise CaptureUnreadable("inconsistent", "its heading is not its name's moment")
    places = []
    for heading in _SECTIONS:
        if lines.count(heading) != 1:
            raise CaptureUnreadable("unparseable", f"not one {heading!r}")
        places.append(lines.index(heading))
    if places != sorted(places):
        raise CaptureUnreadable("unparseable", "its sections are out of order")

    def section(number: int) -> list[str]:
        part = lines[places[number] + 1:places[number + 1]]
        while part and not part[-1]:
            part.pop()
        return part

    message = _unescape("\n".join(section(0)))
    answer = _unescape("\n".join(section(1)))
    try:
        tools, files, commands, files_more, commands_more = _actions(section(2))
        trace_ok = True
    except _OffGrammar:
        tools, files, commands, files_more, commands_more, trace_ok = (), (), (), 0, 0, False
    return CapturedTurn(
        capture_id=ident, session_id=session, turn=int(turn),
        project=project if isinstance(project, str) else None, folder=folder, name=name,
        moment=moment, message="" if message == _EMPTY_MESSAGE else message,
        answer="" if answer == _EMPTY_ANSWER else answer, tools=tools, files=files,
        commands=commands, files_more=files_more, commands_more=commands_more,
        trace_ok=trace_ok)


# -- sessions (D3) ------------------------------------------------------------------------------


def is_closed(activity: SessionActivity, *, open_session: str | None, now: datetime) -> bool:
    """Not the session open in this process, no row still pending, and its last capture
    attempt at least CLOSED_AFTER old."""
    return (activity.session_id != open_session and activity.pending == 0
            and now - activity.last_attempt >= CLOSED_AFTER)


def group_sessions(turns: Iterable[CapturedTurn]) -> list[SessionGroup]:
    """One group per session and capture folder, its turns in order; groups by their first
    turn's moment."""
    groups: dict[tuple[str, tuple[str, ...]], list[CapturedTurn]] = {}
    for turn in turns:
        groups.setdefault((turn.session_id, turn.folder), []).append(turn)
    made = [SessionGroup(session, held[0].project, folder,
                         tuple(sorted(held, key=lambda t: (t.turn, t.name))))
            for (session, folder), held in groups.items()]
    return sorted(made, key=lambda g: (g.turns[0].moment, g.session_id, g.folder))


# -- cleaning (D10) -----------------------------------------------------------------------------


def _utf8(text: str) -> int:
    return len(text.encode("utf-8"))


def _cut(text: str, max_bytes: int) -> str:
    """`_cut_inline` that never goes over its bound, even when it is shorter than the mark."""
    cut = _cut_inline(text, max_bytes)
    return cut if _utf8(cut) <= max_bytes else ""


def _inert(text: str) -> str:
    """`inline` with `make_note_inert`, then no live web link and no `«`, `»` or `·`: a text
    of the person or the model cannot close the quote it is in or write the separator of the
    facts of the line of context (review of #79, item 2)."""
    text = _WEB_COLON.sub(lambda match: match.group(1) + "&#58;", inline(text, make_note_inert))
    text = _WEB_DOT.sub(lambda match: match.group(1) + "&#46;", text)
    for active, inert in _QUOTE_ENTITIES:
        text = text.replace(active, inert)
    return text


def _words(text: str, max_bytes: int) -> str:
    """A text of the person or the model, on one line: cleaned, redacted, every line that
    looks like a credential withheld whole, inert, then cut to `max_bytes` (after escaping)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [WITHHELD_LINE if credential_line(line) else line
             for line in safe_text(text).text.split("\n")]
    joined = " ".join(" ".join(lines).split())
    if credential_line(joined):  # a credential split over two lines meets again here
        joined = WITHHELD_LINE
    return _cut(_inert(joined), max_bytes)


def _fact(text: str, parts: tuple[str, ...], max_bytes: int) -> str | None:
    """A path, a program or a tool's name, or None when it is left out whole: it names what is
    never read, or it looks like a credential."""
    if denied_name(parts):
        return None
    cleaned = safe_line(" ".join(text.split()))
    if cleaned.count or credential_line(cleaned.text) or not cleaned.text:
        return None
    return _cut(_inert(cleaned.text), max_bytes)


def _path_parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in path.replace("\\", "/").split("/") if part)


def _files(group: SessionGroup) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for turn in group.turns:
        for path in turn.files:
            shown = _fact(path, _path_parts(path), 170)
            if shown is not None and shown not in seen:
                seen.add(shown)
                out.append(shown)
    return out


def _unread(group: SessionGroup) -> int:
    """Turns whose actions are off the writer's grammar (review of #79, item 7)."""
    return sum(1 for turn in group.turns if not turn.trace_ok)


def _counts(group: SessionGroup) -> tuple[int, int, int, bool] | None:
    """(files written, commands run, commands that failed, whether some outcome is unseen),
    from the captures; None when a turn's actions could not be read. Files are counted once
    by their path as the capture wrote it, plus those the capture only counted."""
    if _unread(group):
        return None
    paths: set[str] = set()
    files = run = failed = 0
    unseen = False
    for turn in group.turns:
        paths.update(turn.files)
        files += turn.files_more
        run += len(turn.commands) + turn.commands_more
        failed += sum(1 for _, code in turn.commands if code != "exit 0")
        unseen = unseen or turn.commands_more > 0
    return len(paths) + files, run, failed, unseen


def _commands(group: SessionGroup) -> list[str]:
    out: list[str] = []
    for turn in group.turns:
        for program, code in turn.commands:
            shown = _fact(program, (program,), 80)
            outcome = _fact(code, (), 60)
            if shown is not None and outcome is not None:
                out.append(f"{shown} → {outcome}")
    return out


def _tools(group: SessionGroup) -> list[str]:
    counts: Counter[str] = Counter()
    for turn in group.turns:
        for name, times in turn.tools:
            shown = _fact(name, (name,), 80)
            if shown is not None:
                counts[shown] += times
    return [f"{name}×{times}" for name, times in sorted(counts.items(),
                                                        key=lambda kv: (-kv[1], kv[0]))]


def _listed(items: list[str], most: int, empty: str, unread: int = 0) -> list[str]:
    lines = [f"- {item}" for item in items[:most]]
    if len(items) > most:
        lines.append(f"- … y {len(items) - most} más")
    if unread:
        lines.append(f"- … y las acciones de {unread} turno(s) que no se pudieron leer")
    return lines or [f"- {empty}"]


# -- the digest (D4) ----------------------------------------------------------------------------


def _span(first: datetime, last: datetime) -> str:
    end = f"{last:%H:%M}" if first.date() == last.date() else f"{last:%Y-%m-%d %H:%M}"
    return f"{first:%Y-%m-%d %H:%M}–{end}"


def render_digest(group: SessionGroup, *, machine: str, curation_id: str,
                  archived: bool = False) -> Digest:
    """The digest of a closed session. Same inputs, same bytes. Raises ValueError for a value
    of the harness that is not valid (machine, identifier, group).

    `archived`: where its `Fuentes` say the captures are. False (slice D2, nothing is moved):
    their capture folder, where they are when the digest is written. True (slice D3, which
    moves them): the archive's month folders they go to. A digest is never rewritten: one
    written before its captures were archived keeps naming the capture folder, read as "where
    they were when it was written"; each capture is then found by its `cap-…`, in that folder
    or in its `archivo/AAAA-MM/`."""
    try:
        machine = check_machine(machine)
    except RememberRefused:
        raise ValueError("not a valid machine name") from None
    turns = group.turns
    if not turns or any((t.session_id, t.folder) != (group.session_id, group.folder)
                        for t in turns):
        raise ValueError("not one session in one folder")
    first, last = turns[0], turns[-1]
    name = digest_file_name(first.moment, curation_id)
    project = group.project
    messages = [f"- {t.moment:%H:%M} «{_words(t.message, MESSAGE_MAX_BYTES)}»" for t in turns]
    answers = [f"- turno {t.turn}: «{_words(t.answer, ANSWER_MAX_BYTES)}»" for t in turns]
    months = sorted({"/".join(archive_folder(group.folder, t.moment)) for t in turns})
    head = ["---", f"type: {NOTE_TYPE}", f"machine: {machine}", f"session_id: {group.session_id}"]
    if project is not None:
        head += [f"project: {project}", f"project_slug: {project}"]
    head += [f"created: {first.moment:%Y-%m-%d}", f"updated: {last.moment:%Y-%m-%d}", "tags:",
             "  - ai-harness"]
    if project is not None:
        head.append(f"  - {project}")
    head += [f"source: {SOURCE}", f"origin: {ORIGIN_CURATED}", f"curation_id: {curation_id}",
             f"captures: {len(turns)}", f"turns: {first.turn}-{last.turn}", "---",
             f"# Sesión {_span(first.moment, last.moment)}", ""]
    if project is not None:
        head += [f"**Proyecto:** {project}", ""]
    unread = _unread(group)
    facts = ["## Ficheros escritos", *_listed(_files(group), FILES_MAX, "Ninguno", unread), "",
             "## Órdenes", *_listed(_commands(group), COMMANDS_MAX, "Ninguna", unread), "",
             "## Herramientas", *_listed(_tools(group), TOOLS_MAX, "Ninguna", unread), ""]
    where = ([f"- archivo: {month}/" for month in months] if archived
             else [f"- carpeta: {'/'.join(group.folder)}/"])
    sources = ["## Fuentes", *(f"- {t.capture_id}" for t in turns), *where, ""]

    def build(shown_messages: int, shown_answers: int) -> str:
        said = messages[:shown_messages]
        if len(turns) > shown_messages:
            said.append(f"- … y {len(turns) - shown_messages} mensaje(s) más que no caben "
                        "en el resumen")
        quoted = answers[:shown_answers]
        if len(turns) > shown_answers:
            quoted.append(f"- … y {len(turns) - shown_answers} fragmento(s) más que no caben "
                          "en el resumen")
        return "\n".join([*head, "## Lo que pidió la persona", *said, "", *facts,
                          "## Respuestas (fragmentos del modelo)", *quoted, "", *sources])

    shown_messages, shown_answers = min(len(turns), MESSAGES_MAX), min(len(turns), ANSWERS_MAX)
    text = build(shown_messages, shown_answers)
    while _utf8(text) > DIGEST_MAX_BYTES:  # the answers' fragments go first, then messages
        if shown_answers:
            shown_answers -= 1
        elif shown_messages:
            shown_messages -= 1
        else:
            raise ValueError("the digest is larger than its bound")
        text = build(shown_messages, shown_answers)
    return Digest(group.folder, name, text, tuple(t.capture_id for t in turns),
                  len(turns) - shown_messages, len(turns) - shown_answers)


# -- the line of recent context (D5) --------------------------------------------------------------


def wants_bullet(group: SessionGroup) -> bool:
    """Every session leaves a digest; one turn of a few bytes that did nothing (a «hola»)
    leaves no line of context."""
    only = group.turns[0]
    return not (len(group.turns) == 1 and not only.acted
                and _utf8(only.message.strip()) < BULLET_SHORT_MESSAGE_BYTES)


def render_bullet(group: SessionGroup, *, digest_relative: str, curation_id: str,
                  today: date) -> str:
    """The one line added under `## <today>` of `Memoria/contexto-reciente.md`, at most
    BULLET_MAX_BYTES: what the person typed, quoted and inert, and facts of the harness as
    counts and its own identifiers (D5, D9). Never the model's words, and never a program's
    name or a path, which the model chose (review of #79, item 3): those stay in the digest.
    The first message is cut first, then the project's name; the digest's path and the
    marker always stay whole."""
    if not all(is_safe_file_name(part) for part in digest_relative.split("/")):
        raise ValueError("not a path of the harness")
    end = marker(curation_id)
    first = group.turns[0]
    when = "" if first.moment.date() == today else f", sesión del {first.moment:%Y-%m-%d}"
    counts = _counts(group)
    if counts is None:
        facts = "ficheros: ? · órdenes: ?"
    else:
        files, run, failed, unseen = counts
        facts = f"ficheros: {files} · órdenes: {run}"
        if run:
            facts += f" ({'al menos ' if unseen else ''}{failed} fallida(s))"
    project = group.project or NO_PROJECT
    for label in (project, _cut(project, BULLET_PROJECT_MIN_CHARS)):

        def line(message: str) -> str:
            return (f"- (ai-harness) {label} · {len(group.turns)} turno(s){when}: "
                    f"«{message}» · {facts} · resumen: {digest_relative} {end}")

        room = BULLET_MAX_BYTES - _utf8(line(""))
        if room >= _utf8("…"):
            return line(_words(first.message, min(room, BULLET_MESSAGE_MAX_BYTES)))
    raise ValueError("the line of context is larger than its bound")
