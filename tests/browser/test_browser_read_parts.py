"""browser.read on pages shaped like real ones (browser-tool): an article with navigation,
side bars, a `<main>` of about 30 KB and a footer; a web mail without `<main>`. The main
region is read by default, its text joined into lines, cut into parts with offsets that cover
it all, and the elements are capped. Synthetic pages on 127.0.0.1 only."""

from __future__ import annotations

import asyncio
import re

import pytest

from harness.browser.page_text import MAX_ELEMENTS, READ_PAGE_CHARS
from tests.browser.test_browser_tool import _with_tab, mail  # noqa: F401 - the fixture

pytestmark = pytest.mark.edge

CUT = re.compile(r"\[cut: showing characters (\d+)-(\d+) of (\d+); call browser.read with "
                 r"offset (\d+) for the next part")


def _text_of(read: str) -> str:
    """The page text of one part: between the header lines and the cut line or elements."""
    lines = read.split("\n")[2:]
    end = next((n for n, line in enumerate(lines) if line.startswith(("[cut:",
                "interactive elements visible"))), len(lines))
    return "\n".join(lines[:end])


def test_the_article_reads_its_main_region_in_parts_that_cover_it_all(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("article.html"))
        parts = [await tab.read()]
        while (found := CUT.search(parts[-1])) is not None:
            parts.append(await tab.read(offset=int(found.group(4))))
        return parts, tab.handles.text, await tab.read(selector="body")

    parts, whole, body = asyncio.run(_with_tab(tmp_path, work))
    first = parts[0]
    print(f"first browser.read of the article: {len(first)} characters\n"
          + "\n".join(first.split("\n")[:30]))
    assert len(parts) >= 4 and all(len(part) <= READ_PAGE_CHARS for part in parts)
    head = first.split("\n")
    assert head[1].startswith("text of the main region; the whole page has ")
    assert head[1].endswith('more characters: use selector "body" for everything:')
    assert head[2] == "## Synthetic River"
    # The region alone: no portal links, side menu, page tools, footer nor hidden text.
    for absent in ("Portal link 7", "Appearance hide", "Standard", "View history",
                   "Footer text", "hidden helper", "aria hidden helper"):
        assert absent not in whole
    # Inline text joined, headings, list items and table rows marked.
    assert re.search(r"inline link 1\.1 and bold words stay on the same line", whole)
    assert "\n## Section 3\n" in whole and "\n- Item 2.3: " in whole
    assert "\nTown 4 | 480 | 1804\n" in whole and "\n\n\n" not in whole
    # The parts, one after the other, are the whole text: no gap and no overlap.
    spans = [tuple(map(int, CUT.search(part).groups()[:3])) for part in parts[:-1]]
    assert spans[0][0] == 0 and all(a[1] == b[0] for a, b in zip(spans, spans[1:]))
    assert all(span[2] == len(whole) for span in spans)
    joined = "".join(whole[a:b] for a, b, _ in spans) + whole[spans[-1][1]:]
    assert joined == whole and "Sam Example, Synthetic Team." in _text_of(parts[-1])
    # The elements come with the first part only, capped with a count.
    assert "interactive elements visible" in first
    assert f"e{MAX_ELEMENTS} " in first and f"e{MAX_ELEMENTS + 1} " not in first
    assert "more interactive elements not listed; read a smaller part" in first
    assert all("interactive elements visible" not in part for part in parts[1:])
    # The selector "body" reads everything, navigation included.
    assert "Portal link 0" in body


def test_find_jumps_to_a_word_and_controls_lists_the_elements_only(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("article.html"))
        await tab.read()
        found = tab.find("FIRMA")
        controls = await tab.read(mode="controls")
        await tab.open(mail.url("index.html"))
        return found, controls, tab.find("firma")

    found, controls, after = asyncio.run(_with_tab(tmp_path, work))
    assert '"FIRMA" in the text of the last read of this page' in found
    assert "The firma of the synthetic author" in found and "at character " in found
    assert "Section 3" not in controls and 'link "Portal link 0"' in controls
    assert len(controls) <= READ_PAGE_CHARS
    assert after.startswith("no text is kept for this page")  # gone with the navigation


def test_a_web_mail_without_main_falls_back_to_the_body_and_fits(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("webmail.html"))
        return await tab.read()

    text = asyncio.run(_with_tab(tmp_path, work))
    assert len(text) <= READ_PAGE_CHARS
    assert text.split("\n")[1] == "text of the page:"
    assert "Message 3 - " in text and "## Reading pane subject" in text
    assert "Folder 4" not in _text_of(text)  # the navigation is left out of the text
    assert "Example Mail footer" not in text
