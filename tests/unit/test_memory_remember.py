"""The note of `/remember` (memory-remember D3-D5): identifier, name and deterministic render,
checked against a synthetic reference note and against the reader of the memory."""

from __future__ import annotations

import re
from datetime import date

import pytest

from harness.memory import remember as r
from harness.memory.notes import declares_project, frontmatter_problem, parse_frontmatter
from harness.memory.paths import is_safe_file_name
from tests.conftest import REPO_ROOT

EXPECTED = REPO_ROOT / "tests" / "fixtures" / "memory-remember" / "referencia.md"
DAY = date(2026, 11, 29)
RUN = "01900000-0000-7000-8000-000000000001"
TEXT = ('Responder en español y con un diagrama de contexto: breve.\n'
        'Sin "relleno" ni [[enlaces]] ni `código`.\n# no es un título')
# The standard frontmatter of the owner's system, in its order, then the harness's own fields.
STANDARD = ("type", "machine", "created", "updated", "tags", "description")
OWN = ("source", "origin", "memory_id", "run_id")


def draft(**changes) -> r.NoteDraft:
    base = dict(kind="feedback", text=TEXT, project="demo-alpha", machine="equipo-demo")
    base.update(changes)
    return r.NoteDraft(**base)


def test_the_note_is_byte_for_byte_the_reference():
    assert r.render_note(draft(), DAY, RUN).encode("utf-8") == EXPECTED.read_bytes()


def test_same_inputs_same_bytes():
    assert r.render_note(draft(), DAY, RUN) == r.render_note(draft(), DAY, RUN)


def test_the_frontmatter_is_the_owner_systems_then_the_harness_fields():
    frontmatter, body = parse_frontmatter(r.render_note(draft(), DAY, RUN))
    assert frontmatter.syntax_ok and not frontmatter.yaml_error
    assert frontmatter_problem(frontmatter, "Memoria-CC/x.md") is None
    assert tuple(frontmatter.fields) == STANDARD + OWN
    fields = frontmatter.fields
    assert fields["source"] == "ai-harness" and fields["origin"] == "owner"
    assert fields["machine"] == "equipo-demo" and fields["run_id"] == RUN
    assert r.is_memory_id(fields["memory_id"])
    assert declares_project(frontmatter, "demo-alpha")  # today's recall picks it up by its tag
    assert body.startswith("# Responder en español")


def test_the_description_is_quoted_on_one_line_even_with_colons_and_quotes():
    text = 'Regla: "nunca" usar \\ sin escapar\nsegunda línea'
    rendered = r.render_note(draft(text=text), DAY, RUN)
    line = next(li for li in rendered.split("\n") if li.startswith("description: "))
    assert line == 'description: "Regla: \\"nunca\\" usar \\\\ sin escapar"'
    frontmatter, _ = parse_frontmatter(rendered)
    assert not frontmatter.yaml_error


def test_a_global_note_has_empty_tags():
    frontmatter, _ = parse_frontmatter(r.render_note(draft(project=None), DAY, RUN))
    assert frontmatter.fields["tags"] == ()
    assert "tags: []" in r.render_note(draft(project=None), DAY, RUN)


def test_the_body_cannot_open_a_section_or_act_in_obsidian():
    rendered = r.render_note(draft(text="primera\n# Sección\n---\n[[otra]] `x` <b>"), DAY, RUN)
    body = rendered.split("---\n", 2)[2]
    assert "\n&#35; Sección\n" in body and "\n\\---\n" in body  # not a heading, not a tag
    assert "[[" not in body and "`" not in body and "<b>" not in body


@pytest.mark.parametrize("kind", r.NOTE_TYPES)
def test_every_type_is_written_with_its_prefix(kind):
    ident = r.memory_id(kind, None, TEXT)
    name = r.note_file_name(kind, TEXT, ident)
    assert name.startswith(f"{kind}_") and name.endswith(f"-{ident[4:12]}.md")
    assert is_safe_file_name(name)
    assert f"type: {kind}\n" in r.render_note(draft(kind=kind), DAY, RUN)


def test_the_identifier_follows_text_type_and_project():
    base = r.memory_id("feedback", "demo-alpha", TEXT)
    assert r.memory_id("feedback", "demo-alpha", "  " + TEXT.upper() + "  ") == base
    assert r.memory_id("user", "demo-alpha", TEXT) != base
    assert r.memory_id("feedback", None, TEXT) != base
    assert r.memory_id("feedback", "demo-alpha", TEXT + " más") != base


@pytest.mark.parametrize("text", ["CON", "...", "¿?", "../../Memoria/personas"])
def test_a_text_that_makes_no_slug_or_a_hostile_one_still_gives_a_safe_name(text):
    name = r.note_file_name("feedback", text, r.memory_id("feedback", None, text))
    assert is_safe_file_name(name) and "/" not in name and ".." not in name


def test_long_first_lines_are_cut_in_title_and_description_never_in_the_body():
    text = "palabra " * 40
    rendered = r.render_note(draft(text=text.strip()), DAY, RUN)
    title = next(li for li in rendered.split("\n") if li.startswith("# "))
    assert len(title) <= 2 + r.TITLE_MAX_CHARS and title.endswith(r.ELLIPSIS)
    assert text.strip() in rendered  # the body keeps every word


@pytest.mark.parametrize(("raw", "code"), [
    (None, "machine_not_set"), ("", "machine_not_set"), ("  ", "machine_not_set"),
    ("equipo con espacios", "machine_invalid"), ("-x", "machine_invalid"),
    ("a" * 65, "machine_invalid"), ("equipo/../x", "machine_invalid"),
])
def test_the_machine_comes_from_its_variable_and_is_checked(raw, code):
    with pytest.raises(r.RememberRefused) as caught:
        r.check_machine(raw)
    assert caught.value.code == code


def test_the_machine_is_never_the_host_name(monkeypatch):
    import socket

    monkeypatch.setattr(socket, "gethostname", lambda: "equipo-real")
    with pytest.raises(r.RememberRefused):
        r.check_machine(None)
    assert r.check_machine("equipo-demo") == "equipo-demo"


def test_a_type_outside_the_closed_list_is_refused():
    for bad in ("lesson", "persona", "decision", "Feedback", ""):
        with pytest.raises(r.RememberRefused) as caught:
            r.check_type(bad)
        assert caught.value.code == "bad_type"


def test_the_text_is_normalised_before_it_is_identified_and_shown():
    assert r.normalise_text("  é uno  \r\ndos \r\n\n") == "é uno\ndos"


# -- tags and links (independent review of fdca5f3, BAJA-3) ------------------------------------

TAG_START = re.compile(r"(?:^|\s)#[^\s#]")  # what Obsidian files as a tag in the body
ACTIVE_TARGET = re.compile(r"\]\((?!https?://)", re.I)  # a link that is not http(s)
SCHEME = re.compile(r"(?<![A-Za-z0-9+.\-])(?!https?:)[A-Za-z][A-Za-z0-9+.\-]*:(?=\S)", re.I)


def body_of(text: str, **changes) -> str:
    return r.render_note(draft(text=text, **changes), DAY, RUN).split("---\n", 2)[2]


@pytest.mark.parametrize("text", [
    "texto #proyecto-b", "#proyecto-b al principio", "dos\n#otra-etiqueta", "a\t#b",
    "## sección con #tag", "C# y F#", "&#35;falso #real",
])
def test_an_inline_tag_cannot_file_the_note_elsewhere(text):
    body = body_of(text.replace("\t", " "))
    assert not TAG_START.search(body.split("\n", 1)[1]), body  # the harness's own title aside
    title = body.split("\n", 1)[0]
    assert title.startswith("# ") and not TAG_START.search(title[2:])


@pytest.mark.parametrize("text", [
    "[x](obsidian://open?vault=v&file=f)", "[x](file:///etc/passwd)",
    "[x](javascript:alert(1))", "[x](JavaScript:alert(1))", "[x](../Decisiones/otra.md)",
    "[x]: obsidian://open", "ver obsidian://open?vault=v", "mailto:alguien@example.com",
    "[x](<obsidian://a>)", "data:text/html,<b>",
])
def test_a_link_with_another_scheme_or_a_vault_path_is_inert(text):
    body = body_of(text)
    assert not ACTIVE_TARGET.search(body) and not SCHEME.search(body), body


@pytest.mark.parametrize("url", ["https://example.com/a?b=c", "http://example.com",
                                 "HTTPS://EXAMPLE.COM"])
def test_an_http_url_stays_as_written(url):
    assert f"ver {url} y [aquí]({url})" in body_of(f"ver {url} y [aquí]({url})")


@pytest.mark.parametrize("crafted", [
    "&#35;tag", "&amp;#35;tag", "]&#40;obsidian://x", "x&#58;y", "#&#35;", "&#91;[x]]",
    "\\#tag", "＃tag", "[x](https://a)(obsidian://b)", "[x](http:/a)", "https:x #y",
])
def test_crafted_text_cannot_undo_the_transformation(crafted):
    """Every `&` of the input is escaped first, so no entity of the input survives; and the
    harness's own entities hold no tag start, no link target and no scheme."""
    body = body_of(f"a {crafted} b")
    rest = body.split("\n", 1)[1]
    assert not TAG_START.search(rest) and not ACTIVE_TARGET.search(rest)
    assert not SCHEME.search(rest), rest
