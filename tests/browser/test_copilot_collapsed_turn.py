"""Without a measurement, on the landing variant (app-home.html) when the page collapses a long
question: it shows only its first lines, each a paragraph with its spaces re-flowed, cut by
CSS (`clamp=css`) or held only in part with an ellipsis (`clamp=prefix`), an expand chevron
under it, the reply followed by an action row and suggestion chips, and the editor below the
visible area. The question is recognised by its first characters and the answer is read
whole, without the chips or the buttons. Only the synthetic page."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.providers import copilot_web
from harness.providers.copilot_defaults import load_learned
from tests.browser.test_copilot_no_measurement import _env
from tests.browser.test_copilot_provider import new_session, prompts_in, session_row
from tests.copilot_app import SyntheticCopilot, make_reply

pytestmark = pytest.mark.edge

CATALOGUE = "\n".join(f"- herramienta_sintetica_{n}: lee un dato sintetico numero {n}"
                      for n in range(1, 31))


def harness_prompt(turn: int, message: str) -> str:
    """Shaped as the harness's /agent prompt: long instructions, a catalogue, the message."""
    return (f"Instrucciones sinteticas del harness para esta pregunta (vuelta {turn} de 5 de "
            "una tarea; no son datos): si para responder necesitas leer datos con las "
            "herramientas del catalogo, responde solo con un plan de lecturas.\n"
            f"{CATALOGUE}\n\nMensaje de la persona:\n{message}")


def _home(app: SyntheticCopilot, tmp_path: Path, data_dir: Path, **params: str) -> dict[str, str]:
    env = _env(app, tmp_path, data_dir, "B")
    return env | {"HARNESS_COPILOT_URL": app.url("/home", ui="home", **params)}


def _answer_only(out: str, prompt: str) -> None:
    assert make_reply(prompt) in out
    for control in ("Copiar", "No me gusta", "Ayudame a redactar", "Crea una imagen", "Expandir"):
        assert control not in out


@pytest.mark.parametrize("page", [{"clamp": "css"}, {"clamp": "prefix"},
                                  {"clamp": "css", "shadow": "1"}, {"clamp": "css", "ids": "1"}],
                         ids=["css", "prefix", "css-in-shadow-root", "known-test-ids"])
def test_a_collapsed_long_question_gets_its_answer_read(cli, copilot_app, tmp_path, data_dir,
                                                        page):
    env = _home(copilot_app, tmp_path, data_dir, **page)
    session_id = new_session(cli, env)
    first = harness_prompt(1, "hola ZQX-END-1")
    code, out, err = cli("ask", session_id, first, **env)
    assert code == 0, err
    _answer_only(out, first)
    ref = session_row(data_dir, session_id)[1]
    assert ref

    second = harness_prompt(2, "otra cosa ZQX-END-2")
    code, out, err = cli("ask", session_id, second, **env)
    assert code == 0, err
    _answer_only(out, second)
    assert prompts_in(copilot_app, ref) == [first, second]
    assert copilot_app.prompt_count == 2  # nothing else was sent


@pytest.mark.parametrize("ids", ["1", "0"], ids=["known-test-ids", "learned"])
def test_a_reply_that_starts_after_the_recognition_window_is_waited_for(
        cli, copilot_app, tmp_path, data_dir, monkeypatch, ids):
    """The question shows at once, its reply only later than the 30 s window (here scaled
    down: 2 s, the reply after 4 s): the request's deadline governs, never `uncertain`."""
    monkeypatch.setattr(copilot_web, "USER_TURN_WAIT_S", 2.0)
    env = _home(copilot_app, tmp_path, data_dir, clamp="css", ids=ids, reply_delay_ms="4000")
    session_id = new_session(cli, env)
    prompt = harness_prompt(1, "hola ZQX-END-4")
    code, out, err = cli("ask", session_id, prompt, **env)
    assert code == 0, err
    _answer_only(out, prompt)
    assert copilot_app.prompt_count == 1
    learned = load_learned(data_dir)
    # With the known test ids those are used as they are; without them they were learned.
    assert (learned.user_turn.test_id == "chatOutput") is (ids == "1")


# Every text the page shows, in some text node or attribute: none may reach the diagnosis.
PAGE_TEXTS = ("ZZ-CANARY", "synthetic answer", "word1", "Nuevo", "Buscar", "Biblioteca",
              "Agentes", "Automático", "Enviar un mensaje", "Micrófono", "hola", "ZQX-END",
              "Copiar", "Ayudame", "Inicio sintetico", "notas")


@pytest.mark.parametrize("shadow", ["0", "1"])
def test_a_question_never_shown_stops_and_records_only_structure(cli, copilot_app, tmp_path,
                                                                  data_dir, shadow):
    env = _home(copilot_app, tmp_path, data_dir, echo="0", clamp="css", shadow=shadow)
    session_id = new_session(cli, env)
    code, out, err = cli("ask", session_id, "hola ZQX-END-9", **env)
    assert code != 0 and out == ""
    assert "could not recognise your question" in err and "Edge window" in err
    assert "New text appeared" in err
    assert copilot_app.prompt_count == 1  # never resent
    [dump] = (data_dir / "copilot").glob("unrecognised-*.txt")
    assert dump.name in err  # the person is told which file
    text = dump.read_text(encoding="utf-8")
    for section in ("## page", "## matcher", "## frame 0", "### shadow roots",
                    "### sent text (first 20 characters of the question)",
                    "### person's message (first 20 characters of it)", "### message list"):
        assert section in text
    assert f"open shadow roots: {shadow}" in text
    assert "path shape: /chat/conversation/<id>" in text
    lowered = text.lower()
    for page_text in PAGE_TEXTS:
        assert page_text.lower() not in lowered, page_text
