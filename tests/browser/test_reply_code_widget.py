"""A page that shows a code block as a widget (a header with the language in capitals and a
copy button, then pre > code) gives a plan the plan reader accepts: the header becomes the
block's label, in lowercase, and the copy button's text is left out."""

from __future__ import annotations

import asyncio
import json

import pytest
from playwright.async_api import async_playwright

from harness.mcp.plan import Plan, read_plan
from harness.providers.copilot_web import REPLY_TEXT_JS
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
            await reply.locator("pre").wait_for()
            _, text, cut = await reply.evaluate(REPLY_TEXT_JS, [200_000, None])
            await browser.close()
            assert not cut
            return text

    text = asyncio.run(go())
    assert text.startswith("```json\n") and "Copiar" not in text and "JSON" not in text
    assert isinstance(read_plan(text, nonce=NONCE, config=CONFIG), Plan)
