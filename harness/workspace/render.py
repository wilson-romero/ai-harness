"""How text from a work-folder file is shown (workspace-tools D4, B1-4).

File text is foreign: every invisible, control or line-separator character is written as
`<U+XXXX>` (the tab and ESC too, so an escape sequence or a bidirectional override is seen
rather than obeyed), then the line is redacted, cut, and redacted again: a credential that only
ends where the cut falls (`ghp_<36>_suffix` cut right after the 36) is one once cut (review of
d0a65d8, finding 2), as `loop.results_block` cleans again after its own cut. The caller prints it after
`RESULT_PREFIX`, as `mcp call` does, so no line of a file can pass for a line of the harness.
"""

from __future__ import annotations

import json
import re

from harness.skills.approvals import is_invisible
from harness.text.redaction import redact
from harness.text.safe_text import terminal_safe
from harness.workspace.paths import LINE_SEPARATORS

RESULT_PREFIX = "| "


def visible(text: str) -> str:
    return "".join(
        f"<U+{ord(c):04X}>" if is_invisible(c) or c in LINE_SEPARATORS or c == "\n" else c
        for c in text
    )


def shown_line(text: str, max_chars: int, cut_marker: str) -> tuple[str, int]:
    """One line of foreign text, safe for a terminal, and the credentials masked in it."""
    redacted = redact(visible(text))
    line, count = redacted.text, redacted.count
    if len(line) > max_chars:
        again = redact(line[:max_chars])
        line, count = again.text + cut_marker, count + again.count
    assert terminal_safe(line) == line  # nothing left that a terminal would act on
    return line, count


def prefixed(line: str) -> str:
    return RESULT_PREFIX + line if line else RESULT_PREFIX.rstrip()


# A row of a `read` result as `run_tool` writes it: `| `, the line's number right-aligned in
# six, two spaces, then the line.
_READ_ROW = re.compile(r"\| *(\d+)  (.*)")


# The chat page merges a run of spaces into one, and drops the spaces that start a line, before
# the model reads the message; a JSON string can say the same space as `\u0020`, which it keeps.
_FRAGILE_SPACES = re.compile(r"^ +| {2,}")
_SHOWN_TAB = "<U+0009>"  # how `visible` writes a tab; in a JSON string it is `\t`, copyable


def json_line(line: str) -> str:
    r"""One file line as a JSON string the page cannot change: every leading space and every
    space of a run of two or more is written `\u0020`; a single space between words stays.
    `json.loads` gives back the exact line."""
    inner = json.dumps(line, ensure_ascii=False)[1:-1]  # no escape holds a space
    inner = _FRAGILE_SPACES.sub(lambda run: "\\u0020" * len(run.group()), inner)
    return f'"{inner}"'


def json_lines(lines: list[str]) -> str:
    """Several file lines as one JSON array, each as `json_line` writes it."""
    return "[" + ", ".join(json_line(line) for line in lines) + "]"


def read_as_json_lines(text: str) -> str:
    """A `read` result as the model gets it: its rows as one JSON array of strings, one string
    per line, so that the file's indentation sits inside quotes and survives a transit that
    trims or collapses whitespace at the start of a line or of a table cell (a row starting
    with `| ` reads as a Markdown table). The same shape the model writes in `lines` and
    `old_lines`. Any other line (the header, a cut mark) is kept as it is."""
    out: list[str] = []
    rows: list[str] = []
    for line in text.split("\n"):
        found = _READ_ROW.fullmatch(line)
        if found:
            rows.append(json_line(found.group(2).replace(_SHOWN_TAB, "\t")))
            continue
        out.append(line)
    if not rows:
        return text
    array = [("[" if i == 0 else " ") + row + ("]" if i == len(rows) - 1 else ",")
             for i, row in enumerate(rows)]
    return "\n".join([*out[:1], *array, *out[1:]])
