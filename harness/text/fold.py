"""How text is folded to be compared (memory-search-ranking D1): NFKC, case folded, then each
character in NFKD without its marks (Mn, Mc, Me) and without invisible format characters
(Cf: a soft hyphen or a zero-width space inside a word). `memory.search` compares notes and
terms this way, and the credential line detector looks at a line this way too (review of
#81, item 1), so that no line the search can find by a folded word escapes the detector.
Pure functions: only `unicodedata`. Linear in the text."""

from __future__ import annotations

import unicodedata


class FoldTable(dict):
    """`str.translate`'s table for one call: each character to its NFKD form without its
    marks and format characters, worked out the first time the call meets it. Built anew for
    each call by its caller: no state is kept between calls."""

    def __missing__(self, code: int) -> str:
        plain = "".join(char for char in unicodedata.normalize("NFKD", chr(code))
                        if not unicodedata.category(char).startswith("M")
                        and unicodedata.category(char) != "Cf")
        self[code] = plain
        return plain


def fold(text: str, table: FoldTable, *, case: bool = True) -> str:
    """`text` folded: `Configuración`, `configuracion` and its NFD spelling are one word.
    `case=False` keeps the case (the detector also looks at that form, since some of its
    rules read the case)."""
    if text.isascii():
        return text.lower() if case else text
    text = unicodedata.normalize("NFKC", text)
    if case:
        text = text.casefold()
    return text.translate(table)
