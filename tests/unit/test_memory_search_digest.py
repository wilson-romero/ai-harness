"""memory-curator D13 (slice D2, task 2.6): `memory.search` and `memory.read` show a session
digest of the harness as the layer `resumen`, a forgery only wins the label, and with the same
score curated layers go before the vault's other notes and these before the captures. The
digests are written by the curator's REAL pass from captures of the REAL capture flow."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from harness import curation_flow
from harness.memory import tools
from harness.memory_server import denied
from tests.conftest import write_note
from tests.curation_support import ENV, age, make_capture, new_session


def search(vault, terms, **options):
    return tools.search_notes(vault, terms, denied=denied, **options)


def rows(answer) -> list[str]:
    return [line for line in answer.text.split("\n") if line.startswith("| ")]


def curated(conn, data_dir, vault, *, messages, project="demo-alpha"):
    """A closed session of the real capture flow and its digest, by the curator's real pass:
    (digest path, capture paths)."""
    held = new_session(conn, project)
    captures = [make_capture(conn, data_dir, vault, held, message=text, answer="de acuerdo")
                for text in messages]
    age(conn, held)
    outcome = curation_flow.curate_pass(conn, data_dir=data_dir, environ=ENV,
                                        vault=lambda: vault.resolve(), open_session=None)
    (written,) = outcome.written
    return written.relative, captures


def test_un_resumen_encontrado(conn, data_dir, vault):
    """Un resumen encontrado: the digest is listed with the layer `resumen`, and read as one."""
    digest, captures = curated(conn, data_dir, vault,
                               messages=["cómo se cocina la berenjena-sintetica"])
    found = rows(search(vault, "berenjena-sintetica"))
    (row,) = [r for r in found if digest in r]
    assert row.startswith(f"| resumen {digest} ")
    (capture_row,) = [r for r in found if captures[0] in r]
    assert capture_row.startswith("| captura ")
    read = tools.read_note(vault.resolve(), ident=tools.handle(digest), denied=denied)
    assert read.text.startswith(f"read: {digest} (resumen, session, ")


def test_un_resumen_y_su_captura(conn, data_dir, vault):
    """Un resumen y su captura: on the real pair, the digest goes before its capture."""
    digest, captures = curated(conn, data_dir, vault, messages=["la chirimoya-sintetica"])
    found = [r.split()[2] for r in rows(search(vault, "chirimoya-sintetica"))]
    assert found.index(digest) < found.index(captures[0])


def _item(relative, *, captured=False, digest=False, updated="2026-11-01"):
    note = SimpleNamespace(relative=relative, updated=updated)
    return tools._Visible(note, False, captured, 50, {"zorvex": 1}, 1, digest=digest)


DIGEST = "projects/p/sessions/harness/2026-11-01-090000-harness-resumen-0123abcd.md"


def test_un_resumen_y_su_captura_on_an_exact_tie(monkeypatch):
    """Un resumen y su captura, same count and same length, the weights set to 1 so the scores
    tie exactly: the layer's rank decides before the date and the path (M14: an order by
    matches alone puts the newer capture, first by path, first)."""
    monkeypatch.setattr(tools, "CAPTURE_WEIGHT", 1.0)
    monkeypatch.setattr(tools, "DIGEST_WEIGHT", 1.0)
    digest = _item(DIGEST, digest=True, updated="2026-01-01")
    capture = _item("projects/p/sessions/harness/a.md", captured=True, updated="2026-12-01")
    ranked = tools._rank([capture, digest], ("zorvex",), {"zorvex": 1.0})
    assert ranked[0][0] == ranked[1][0]
    assert [item for _, item in ranked] == [digest, capture]


def test_with_the_same_score_curated_then_the_rest_then_the_captures(monkeypatch):
    """D13: preferencia, índice, decisión, lección, contexto, resumen, memoria-cc, curado = 2;
    proyecto, sesión, diario, agentes, sueño, nota = 1; captura = 0; then `updated` desc,
    then path asc."""
    monkeypatch.setattr(tools, "CAPTURE_WEIGHT", 1.0)
    items = [
        _item("projects/p/sessions/harness/b.md", captured=True, updated="2026-12-09"),
        _item("notas/suelta.md", updated="2026-12-08"),
        _item("daily/2026-11-01.md", updated="2026-12-07"),
        _item(DIGEST, digest=True, updated="2026-11-02"),
        _item("Decisiones/2026-11-01-algo.md", updated="2026-11-03"),
        _item("Lecciones/2026-11-01-algo.md", updated="2026-11-02"),
    ]
    order = [item.note.relative for _, item in tools._rank(items, ("zorvex",),
                                                           {"zorvex": 1.0})]
    assert order == ["Decisiones/2026-11-01-algo.md", "Lecciones/2026-11-01-algo.md", DIGEST,
                     "notas/suelta.md", "daily/2026-11-01.md",
                     "projects/p/sessions/harness/b.md"]


def test_every_layer_has_a_rank():
    """No layer the search shows can miss the table (a KeyError would empty a search)."""
    shown = {tools.layer(path, preference, captured, digest) for path, preference, captured,
             digest in [("_index.md", False, False, False), ("Memoria-CC/MEMORY.md", 0, 0, 0),
                        ("Memoria-CC/x.md", True, False, False), ("Memoria-CC/x.md", 0, 0, 0),
                        ("Lecciones/x.md", 0, 0, 0), ("Decisiones/x.md", 0, 0, 0),
                        ("Memoria/contexto-reciente.md", 0, 0, 0),
                        ("Memoria/Suenos/a/b.md", 0, 0, 0), ("Memoria/x.md", 0, 0, 0),
                        ("projects/p/sessions/x.md", 0, 0, 0), ("projects/p/x.md", 0, 0, 0),
                        ("daily/x.md", 0, 0, 0), ("agents/x.md", 0, 0, 0), ("x.md", 0, 0, 0),
                        ("x.md", 0, 1, 0), (DIGEST, 0, 0, 1)]}
    assert shown == set(tools.LAYER_RANK)


@pytest.mark.parametrize(("relative", "fields", "expected"), [
    # a digest's name, not in a capture folder: only what its path says
    ("Memoria/2026-11-01-090000-harness-resumen-0123abcd.md", {}, "curado"),
    # in a capture folder (shown as `proyecto`, by its path), but the owner's
    (DIGEST, {"origin": "owner"}, "proyecto"),
    (DIGEST, {"source": "otro"}, "proyecto"),
    (DIGEST, {"type": "lesson"}, "proyecto"),
    # the right fields, under a name that is not a digest's
    ("projects/p/sessions/harness/resumen.md", {}, "proyecto"),
    # the same, in the daily capture folder
    ("daily/harness/2026-11-01-090000-harness-resumen-0123abcd.md", {"origin": "owner"},
     "diario"),
])
def test_a_forgery_is_never_a_digest(vault, relative, fields, expected):
    """A note that is not exactly a digest of the harness is shown by its path, never as
    `resumen`: and a forgery that is exactly one only wins the label (D13)."""
    base = {"type": "session", "source": "ai-harness", "origin": "curated"}
    write_note(vault, relative, "tomate-sintetico", **{**base, **fields})
    (row,) = [r for r in rows(search(vault, "tomate-sintetico")) if relative in r]
    assert row.startswith(f"| {expected} {relative} ")


def test_a_digest_one_folder_too_deep_is_not_searched(vault):
    """A subfolder of a capture folder (the archive of slice D3) is never walked
    (memory-capture): a digest's name there is not listed at all."""
    relative = "projects/p/sessions/harness/archivo/2026-11-01-090000-harness-resumen-0123abcd.md"
    write_note(vault, relative, "tomate-sintetico", type="session", source="ai-harness",
               origin="curated")
    assert not [r for r in rows(search(vault, "tomate-sintetico")) if relative in r]


def test_a_digest_weighs_what_was_measured():
    assert tools.DIGEST_WEIGHT == 1.0 and tools.CAPTURE_WEIGHT == 0.75


def test_the_open_session_s_digest_is_not_left_out_like_its_captures(conn, data_dir, vault):
    """memory-capture D9 leaves out the captures of the session in course (an echo of what
    the provider has); a digest is written only of a CLOSED session, and is not an echo: the
    narrow reading of slice D2 (D15's exclusion is for the hints of slice D6)."""
    digest, captures = curated(conn, data_dir, vault, messages=["el nabo-sintetico"])
    sid = (vault / digest).read_text(encoding="utf-8").split("session_id: ")[1].split("\n")[0]
    found = [r.split()[2] for r in rows(search(vault, "nabo-sintetico", session_id=sid))]
    assert digest in found and captures[0] not in found


def test_the_ranking_is_the_same_every_time(conn, data_dir, vault):
    curated(conn, data_dir, vault, messages=["la remolacha-sintetica uno",
                                             "la remolacha-sintetica dos"])
    curated(conn, data_dir, vault, messages=["la remolacha-sintetica tres"], project=None)
    first = search(vault, "remolacha-sintetica").text
    assert all(search(vault, "remolacha-sintetica").text == first for _ in range(5))
