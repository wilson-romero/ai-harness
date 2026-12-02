"""The text rules shared by every note the harness writes in the vault (pure).

A decision note (decision-notes D4, D5) and a remembered note (memory-remember D3) are written
with the same slug and the same escaping, so that Obsidian shows what was approved and no
plugin acts on it. Moved here from `decisions.py` unchanged (memory-remember D2; a
remembered note adds `make_note_inert`, D3): the writer
module keeps re-exporting these names, and `remember.py` uses them without importing the
writer.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from harness.memory.paths import is_safe_name
from harness.text.safe_text import neutralise_delimiters

SLUG_MAX_CHARS = 48
_SLUG_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")


def slug_for(title: str, fallback: str = "decision") -> str:
    """ASCII, lowercase, `[a-z0-9-]`, at most 48 characters, cut at a hyphen if there is one.

    Empty, or a reserved Windows device name, gives `fallback`. No regular expression: one
    pass.
    """
    ascii_text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    out: list[str] = []
    for char in ascii_text.lower():
        if char in _SLUG_CHARS:
            out.append(char)
        elif out and out[-1] != "-":
            out.append("-")
    slug = "".join(out).strip("-")
    if len(slug) > SLUG_MAX_CHARS:
        cut = slug[:SLUG_MAX_CHARS]
        slug = (cut[: cut.rindex("-")] if "-" in cut else cut).strip("-")
    if not slug or not is_safe_name(slug):
        return fallback
    return slug


# What Obsidian or one of its plugins acts on, written as an HTML entity so that the reading view
# shows the character and nothing acts on it (2026-11-25, independent review). `&` goes first, so
# that every entity in the result is the harness's own and a model's literal `&lt;` stays
# literal. Each pair is a plain `str.replace`: linear in the input, no pattern search.
INERT_REPLACEMENTS = (
    ("&", "&amp;"),
    ("<", "&lt;"),  # HTML, <script>, <!-- comments -->, Templater <% %> and <%* %>, autolinks
    ("`", "&#96;"),  # ``` fences (dataview, dataviewjs) and inline code (`= …`, `$= …`)
    ("~~", "~&#126;"),  # ~~~ fences
    ("%%", "%&#37;"),  # Obsidian comments: hidden in the reading view, read back by the memory
    ("![", "!&#91;"),  # images (a remote one is fetched when the note is shown) and embeds
    ("[[", "[&#91;"),  # wikilinks: they add links and graph edges to notes the model names
    ("::", ":&#58;"),  # Dataview inline fields: metadata that queries over the vault would read
)


def make_inert(text: str) -> str:
    """Text that Obsidian shows literally and no plugin executes, embeds or fetches."""
    for active, inert in INERT_REPLACEMENTS:
        text = text.replace(active, inert)
    return text


# A remembered note goes further (independent review of fdca5f3, BAJA-3): the owner's own tools
# file a note by its tags and follow its links, so a `#tag` typed in the text must not file the
# note under another project or tag, and a link must not open another note, a file, an app or
# a script. Every `#` becomes `&#35;` (the reading view still shows `#`; a tag needs a `#` after
# a blank or the start, and an entity's `#` follows `&`). A `](` not followed by `http://` or
# `https://` becomes `]&#40;` (no Markdown link to a vault path or another scheme), and the `:`
# of a scheme other than http/https that is glued to what follows (`obsidian://`, `file:`,
# `javascript:`, `mailto:`, `data:`) becomes `&#58;`, so no bare link or reference
# definition is followed either. http(s) URLs stay as written. The steps run after `&` is
# escaped, so no entity of the input survives to be read back as the harness's own.
_SCHEME_COLON = re.compile(r"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]*):(?=\S)")
_WEB = ("http", "https")


def _scheme_colon(match: re.Match[str]) -> str:
    word = match.group(1)
    return match.group(0) if word.lower() in _WEB else word + "&#58;"


def _link_target(text: str) -> str:
    out: list[str] = []
    start = 0
    while (found := text.find("](", start)) != -1:
        after = text[found + 2:found + 10].lower()
        out.append(text[start:found])
        out.append("](" if after.startswith(("http://", "https://")) else "]&#40;")
        start = found + 2
    out.append(text[start:])
    return "".join(out)


def make_note_inert(text: str) -> str:
    """`make_inert`, and no inline tag, no link to the vault or to a scheme but http(s)."""
    text = text.replace("&", "&amp;").replace("#", "&#35;")
    for active, inert in INERT_REPLACEMENTS[1:]:
        text = text.replace(active, inert)
    return _link_target(_SCHEME_COLON.sub(_scheme_colon, text))


def escape_line(line: str, inert: Callable[[str], str] = make_inert) -> str:
    """Text cannot open a section, draw a rule that reads as a frontmatter fence, or imitate
    the `--- <path> (<type>, <updated>)` header that `memory context` puts before each note
    (every line that starts with `---` is escaped, whatever the header looks like)."""
    line = inert(neutralise_delimiters(line))
    stripped = line.strip()
    packed = "".join(stripped.split())  # review of #75, B6: `- - -`, `* * *`, `_ _ _`
    if (
        stripped.startswith(("#", "---"))
        or (len(stripped) >= 3 and set(stripped) <= set("-=*_"))
        or (len(packed) >= 3 and len(set(packed)) == 1 and packed[0] in "-*_")
    ):
        return "\\" + line
    return line


def block(text: str, inert: Callable[[str], str] = make_inert) -> str:
    return "\n".join(escape_line(line, inert) for line in text.split("\n")).strip("\n")


def inline(text: str, inert: Callable[[str], str] = make_inert) -> str:
    return inert(neutralise_delimiters(" ".join(text.split())))
