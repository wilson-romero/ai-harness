"""Without a measurement, on the landing variant (app-home.html) when the page collapses a long
question: it shows only its first lines, each a paragraph with its spaces re-flowed, cut by
CSS (`clamp=css`) or held only in part with an ellipsis (`clamp=prefix`), an expand chevron
under it, the reply followed by an action row and suggestion chips, and the editor below the
visible area. The question is recognised by its first characters and the answer is read
whole, without the chips or the buttons. Only the synthetic page."""

from __future__ import annotations

from pathlib import Path

import pytest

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


@pytest.mark.parametrize("clamp", ["css", "prefix"])
def test_a_collapsed_long_question_gets_its_answer_read(cli, copilot_app, tmp_path, data_dir,
                                                        clamp):
    env = _home(copilot_app, tmp_path, data_dir, clamp=clamp)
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


def test_a_question_never_shown_stops_without_resending(cli, copilot_app, tmp_path, data_dir):
    env = _home(copilot_app, tmp_path, data_dir, echo="0")
    session_id = new_session(cli, env)
    code, out, err = cli("ask", session_id, "hola ZQX-END-9", **env)
    assert code != 0 and out == ""
    assert "could not recognise your question" in err and "Edge window" in err
    assert "New text appeared" in err and "ai-harness copilot structure" in err
    assert copilot_app.prompt_count == 1
