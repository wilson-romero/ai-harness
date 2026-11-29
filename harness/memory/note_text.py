"""The text rules shared by every note the harness writes in the vault (pure).

A decision note (decision-notes D4, D5) and a remembered note (memory-remember D3) are written
with the same slug and the same escaping, so that Obsidian shows what was approved and no
plugin acts on it. Moved here from `decisions.py` unchanged (memory-remember D2): the writer
module keeps re-exporting these names, and `remember.py` uses them without importing the
writer.
"""

from __future__ import annotations

import unicodedata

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


def escape_line(line: str) -> str:
    """Text cannot open a section, draw a rule that reads as a frontmatter fence, or imitate
    the `--- <path> (<type>, <updated>)` header that `memory context` puts before each note
    (every line that starts with `---` is escaped, whatever the header looks like)."""
    line = make_inert(neutralise_delimiters(line))
    stripped = line.strip()
    if (
        stripped.startswith(("#", "---"))
        or (len(stripped) >= 3 and set(stripped) <= set("-=*_"))
    ):
        return "\\" + line
    return line


def block(text: str) -> str:
    return "\n".join(escape_line(line) for line in text.split("\n")).strip("\n")


def inline(text: str) -> str:
    return make_inert(neutralise_delimiters(" ".join(text.split())))
