"""prompt-economy on the full screen: the concise-answer notice and the short note headers in
`/context` and in what is sent, and the side panel's note list (D2, D3)."""

from __future__ import annotations

import re

from harness.config import Settings
from harness.core.answer_style import CONCISE_NOTICE
from harness.core.service import SessionService
from harness.memory.recall import MEMORY_RULE
from harness.storage.database import open_database
from tests.shell_support import CountingProvider
from tests.tui_support import SIZE, Tui

NONCE = re.compile(r"\b[0-9a-f]{16}\b")
# Plain chat: with a vault a message is the agent since memory-recall cut B (D12), and
# /context then also shows what a `/plan` question sends (a second foreign block).
PLAIN_CHAT = {"HARNESS_LOOP_PROVIDERS": "none"}


def _project_session(data_dir) -> str:
    conn = open_database(data_dir)
    try:
        service = SessionService(conn, data_dir, lambda name: CountingProvider(), "mock", 5.0)
        return str(service.create_session("S", "demo-alpha").session_id)
    finally:
        conn.close()


async def test_context_and_a_question_on_the_full_screen(tmp_path, vault):
    session = _project_session(tmp_path)
    tui = Tui(tmp_path, session=session, vault=vault, answer_notice=CONCISE_NOTICE,
              environ=PLAIN_CHAT)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.ready(pilot)
        await tui.send(pilot, "/context")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.ready(pilot)
        shown = tui.blocks("foreign")[0]
        # memory-recall D7: the memory line closes the instructions; then the start block.
        assert shown.startswith(CONCISE_NOTICE + "\n" + MEMORY_RULE + "\n\nLo que sigue es memoria")
        assert "\n\nLo que sigue es memoria local del proyecto" in shown
        assert "\n--- _project (project, 2026-11-21)\n" in shown
        assert "\n--- sessions/2026-11-21-121500 (session, 2026-11-21)\n" in shown
        assert "--- nota:" not in shown
        await tui.send(pilot, "pregunta")
        await tui.until(pilot, lambda: len(tui.blocks("foreign")) == 3)
        await tui.ready(pilot)
        (sent,) = tui.provider.prompts
        assert NONCE.sub("N", sent) == NONCE.sub("N", shown) + "\n\npregunta"  # seen == sent
        # The panel lists the notes by the vault paths the context reports, not by header.
        await tui.until(pilot, lambda: "7 note(s) in the last question" in tui.side())
        assert "projects/demo-alpha/_project.md" in tui.side()
        assert "Decisiones/alpha-mensajeria.md" in tui.side()
        assert CONCISE_NOTICE not in tui.side()
        await tui.send(pilot, "/exit")
    assert tui.app.return_value == 0


async def test_by_default_the_full_screen_shows_and_sends_no_notice(tmp_path, vault):
    # The notice of the default configuration: none (owner's decision, 2026-11-27).
    default = Settings.from_env({}).answer_notice
    assert default is None
    session = _project_session(tmp_path)
    tui = Tui(tmp_path, session=session, vault=vault, answer_notice=default,
              environ=PLAIN_CHAT)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.ready(pilot)
        await tui.send(pilot, "/context")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.ready(pilot)
        shown = tui.blocks("foreign")[0]
        assert shown.startswith(MEMORY_RULE + "\n\nLo que sigue es memoria local")
        assert CONCISE_NOTICE not in shown
        await tui.send(pilot, "pregunta")
        await tui.until(pilot, lambda: len(tui.blocks("foreign")) == 3)
        await tui.ready(pilot)
        (sent,) = tui.provider.prompts
        assert NONCE.sub("N", sent) == NONCE.sub("N", shown) + "\n\npregunta"
        await tui.send(pilot, "/exit")
    assert tui.app.return_value == 0
