"""A page that shows a code block as a widget (a header with the language in capitals and a
copy button, then a code viewer) gives a plan the plan reader accepts: the header becomes the
block's label, in lowercase, and the copy button's text is left out."""

from __future__ import annotations

import asyncio
import json

import pytest
from playwright.async_api import async_playwright

from harness.mcp.config import LoadedConfig
from harness.mcp.plan import Plan, read_plan
from harness.providers.copilot_web import REPLY_TEXT_JS
from harness.workspace import session as workspace
from harness.workspace.paths import Root
from harness.workspace.server import Folder
from tests.unit.test_mcp_plan import CONFIG, NONCE, TWO_READS

pytestmark = pytest.mark.edge


def test_a_plan_in_a_code_widget_is_read_as_a_json_block(edge_ready, copilot_app):
    async def go() -> str:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="msedge", headless=True)
            page = await browser.new_page()
            await page.goto(copilot_app.url("/home", ui="home", ids="1", code="1"))
            await page.fill(".box", "Crea dos ficheros\n" + json.dumps(TWO_READS))
            await page.keyboard.press("Enter")
            reply = page.locator('[data-testid="markdown-reply"]').last
            await reply.locator("[role=textbox]").wait_for()
            _, text, cut = await reply.evaluate(REPLY_TEXT_JS, [200_000, None])
            await browser.close()
            assert not cut
            return text

    text = asyncio.run(go())
    assert text.startswith("```json\n") and "Copiar" not in text and "JSON" not in text
    assert isinstance(read_plan(text, nonce=NONCE, config=CONFIG), Plan)


# A plan the model wrote with an indented line, as the real page drew it: one logical line
# soft-wrapped over visual lines of token spans (review 2026-12-09: the run of four spaces
# came back as one).
EDIT_PLAN = {"format": TWO_READS["format"], "nonce": NONCE, "steps": [
    {"id": "fix", "server": "workspace", "tool": "edit",
     "args": {"path": "calc.py", "old_lines": ["def suma(a, b):", "    return a - b"],
              "new_lines": ["def suma(a, b):", "    return a + b"]}}]}


@pytest.mark.parametrize("ws", ["normal", "nbsp", "split"])
def test_a_code_block_keeps_every_space_of_its_code(edge_ready, copilot_app, tmp_path, ws):
    async def go() -> str:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="msedge", headless=True)
            page = await browser.new_page()
            await page.goto(copilot_app.url("/home", ui="home", ids="1", code="1", code_ws=ws))
            await page.fill(".box", "Corrige\n" + json.dumps(EDIT_PLAN))
            await page.keyboard.press("Enter")
            reply = page.locator('[data-testid="markdown-reply"]').last
            await reply.locator("[role=textbox]").wait_for()
            _, text, _ = await reply.evaluate(REPLY_TEXT_JS, [200_000, None])
            await browser.close()
            return text

    text = asyncio.run(go())
    config = workspace.with_workspace(LoadedConfig(None), Folder(Root(tmp_path.resolve(), 0, 0)),
                                      b"k" * 32, writes=True)
    plan = read_plan(text, nonce=NONCE, config=config)
    assert isinstance(plan, Plan), (plan, text)
    assert plan.steps[0].arguments["old_lines"] == ["def suma(a, b):", "    return a - b"]
    assert plan.steps[0].arguments["new_lines"] == ["def suma(a, b):", "    return a + b"]
