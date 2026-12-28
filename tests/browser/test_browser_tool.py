"""The `browser` tools in the harness's own Edge, against synthetic local pages (browser-tool).

A fake web mail (two messages with signatures, a settings form with a signature box and Save)
served on 127.0.0.1 from `tests/fixtures/browser-mail`; the scripted Mock as the model; the
dedicated profile in a temporary folder, headless. Nothing real is ever opened.
"""

from __future__ import annotations

import asyncio
import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from harness.browser.edge import EdgeLauncher
from harness.browser.page_text import READ_PAGE_CHARS
from harness.browser_server import box_rows
from harness.browser_tab import BrowserTab, BrowserToolError
from harness.mcp.config import LoadedConfig
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, ScriptedTerminal, make_conversation
from tests.unit.test_workspace_shell import Recording

pytestmark = pytest.mark.edge

SITE = Path(__file__).resolve().parent.parent / "fixtures" / "browser-mail"
NO_LIST = LoadedConfig(None)
SIGNATURE = "Sam Example\\nSynthetic Team"  # as the model writes it in a plan string


class Mail:
    """The fake web mail on 127.0.0.1, which records each signature saved."""

    def __init__(self) -> None:
        self.saved: list[str] = []
        mail = self

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - the standard library's name
                parts = urlsplit(self.path)
                if parts.path == "/saved":
                    mail.saved.append(parse_qs(parts.query).get("sig", [""])[0])
                    self.send_response(204)
                    self.end_headers()
                    return
                super().do_GET()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          functools.partial(Handler, directory=str(SITE)))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> Mail:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()

    def url(self, page: str) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/{page}"


@pytest.fixture
def mail():
    with Mail() as running:
        yield running


def step(ident: str, tool: str, **args) -> dict:
    return {"id": ident, "server": "browser", "tool": tool, "args": args}


def test_the_agent_reads_a_message_and_saves_a_signature(conn, data_dir, tmp_path, mail):
    # Each turn's key is the id of the step whose result it carries: it appears in that turn
    # only (turn 1: the question).
    responses = {
        "crea mi firma": plan_reply(step("open1", "open", url=mail.url("index.html"))),
        "(open1)": plan_reply(step("read1", "read")),
        "(read1)": plan_reply(step("click1", "click", target="e3")),
        "(click1)": plan_reply(step("read2", "read", selector="pre.signature")),
        "(read2)": plan_reply(step("nav1", "open", url=mail.url("settings.html"))),
        "(nav1)": plan_reply(step("read3", "read")),
        "(read3)": plan_reply(step("type1", "type", target="e6", text=SIGNATURE),
                              step("save1", "click", target="e7")),
        "(save1)": plan_reply(step("read4", "read", selector="#st")),
        "(read4)": "Firma guardada en los ajustes.",
    }
    provider = Recording(responses)
    terminal = ScriptedTerminal(["/browser on", "crea mi firma como las de los mensajes"],
                                [CODE] * 5)
    launcher = EdgeLauncher(data_dir, tmp_path / "edge-profile", headless=True)
    conversation, _, _ = make_conversation(
        conn, data_dir, terminal, provider,
        environ={"HARNESS_LOOP_MAX_TURNS": "10", "HARNESS_OUTPUT": "explain"},
        mcp_config=lambda: NO_LIST, browser_launcher=lambda: launcher)
    asyncio.run(conversation.run())
    text = terminal.text
    Path(tmp_path / "transcript.txt").write_text(text, encoding="utf-8")
    assert mail.saved == ["Sam Example\nSynthetic Team"], text
    assert text.count("Browser action approval requested") == 5
    assert "typed 26 characters into e6 textbox \"Signature\"" in text
    assert "clicked e7 button \"Save\"" in text
    assert "completed (answer)" in text
    # The model saw the signature of the message and the page's elements as foreign text.
    sent = "\n".join(provider.prompts)
    assert "| Finance Analyst | Example Corp" in sent
    assert '| e6 textbox "Signature" value=""' in sent
    assert "| Saved: Sam Example Synthetic Team" in sent
    # Each browser call is audited, with no address or text.
    assert rows(conn, "SELECT tool, status FROM tool_calls WHERE server = 'browser' "
                      "ORDER BY created_at, rowid") == [
        ("open", "completed"), ("read", "completed"), ("click", "completed"),
        ("read", "completed"), ("open", "completed"), ("read", "completed"),
        ("type", "completed"), ("click", "completed"), ("read", "completed")]
    assert "Sam" not in repr(rows(conn, "SELECT * FROM tool_calls"))


def test_a_rejected_action_does_nothing(conn, data_dir, tmp_path, mail):
    responses = {"abre el correo": plan_reply(step("open1", "open", url=mail.url("index.html"))),
                 "(open1)": "No se abrió."}
    provider = Recording(responses)
    terminal = ScriptedTerminal(["/browser on", "abre el correo"], ["n", "reject"])
    launcher = EdgeLauncher(data_dir, tmp_path / "edge-profile", headless=True)
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ={}, mcp_config=lambda: NO_LIST,
                                           browser_launcher=lambda: launcher)
    asyncio.run(conversation.run())
    assert "not done: browser.open: rejected; nothing was done" in terminal.text
    assert rows(conn, "SELECT tool, status FROM tool_calls WHERE server = 'browser'") == [
        ("open", "denied")]
    assert launcher.peak_open == 0  # nothing was even launched


# -- the tab alone: extraction, handles, refusals ------------------------------------------------


async def _with_tab(tmp_path, work, forbidden=()):
    launcher = EdgeLauncher(tmp_path / "data", tmp_path / "edge-profile", headless=True)
    async with launcher.open() as context:
        async def acquire():
            return context
        tab = BrowserTab(acquire, lambda: tuple(forbidden))
        try:
            return await work(tab)
        finally:
            await tab.aclose()


def test_read_of_the_fake_inbox_is_compact_and_lists_handles(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("index.html"))
        return await tab.read()

    text = asyncio.run(_with_tab(tmp_path, work))
    print(f"browser.read of the fake inbox: {len(text)} characters\n{text}")
    assert len(text) < 1_000
    assert "Quarterly numbers - from Ana Example" in text
    assert 'e1 link "Inbox"' in text and 'e3 link "Quarterly numbers - from Ana Example"' in text


def test_hidden_and_offscreen_text_is_skipped(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("settings.html"))
        return await tab.read()

    text = asyncio.run(_with_tab(tmp_path, work))
    assert "Settings" in text and 'textbox "Signature"' in text and 'button "Save"' in text
    assert "hidden helper" not in text and "offscreen helper" not in text


def test_a_big_page_comes_in_parts_within_the_limit(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("index.html"))
        await tab.page.evaluate("""() => { const p = document.createElement('p');
            p.textContent = 'HEAD ' + 'palabra '.repeat(5000) + ' TAIL';
            document.body.appendChild(p); }""")
        return await tab.read()

    text = asyncio.run(_with_tab(tmp_path, work))
    assert len(text) <= READ_PAGE_CHARS
    assert "HEAD" in text and "TAIL" not in text and "[cut: showing characters 0-" in text


def test_a_handle_goes_stale_when_the_page_navigates(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("index.html"))
        await tab.read()
        target = await tab.target("e3")
        await tab.click(target)
        with pytest.raises(BrowserToolError) as stale:
            await tab.target("e3")
        return stale.value.code, await tab.where()

    code, where = asyncio.run(_with_tab(tmp_path, work))
    assert code == "stale_handle" and where.startswith("\"Fake Mail - Message 1\"")


def test_the_providers_chat_origin_and_other_schemes_are_refused(tmp_path, mail):
    async def work(tab):
        codes = []
        for url in (mail.url("index.html"), "file:///etc/hosts", "javascript:alert(1)"):
            try:
                await tab.open(url)
            except BrowserToolError as refused:
                codes.append(refused.code)
        return codes

    forbidden = ("127.0.0.1",)
    codes = asyncio.run(_with_tab(tmp_path, work, forbidden))
    assert codes == ["provider_origin", "bad_url", "bad_url"]


# -- independent review of #107 ------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["edits", "auto"])
def test_every_action_asks_its_box_in_every_permission_mode(conn, data_dir, tmp_path, mail,
                                                             mode):
    responses = {"abre el correo": plan_reply(step("open1", "open", url=mail.url("index.html"))),
                 "(open1)": "Abierto."}
    provider = Recording(responses)
    terminal = ScriptedTerminal(["/browser on", "abre el correo"], [CODE])
    launcher = EdgeLauncher(data_dir, tmp_path / "edge-profile", headless=True)
    conversation, _, _ = make_conversation(
        conn, data_dir, terminal, provider, mcp_config=lambda: NO_LIST,
        environ={"HARNESS_PERMISSION_MODE": mode, "HARNESS_OUTPUT": "concise"},
        browser_launcher=lambda: launcher)
    asyncio.run(conversation.run())
    text = terminal.text
    assert "Browser action approval requested" in text  # asked, not unasked
    box = text[text.index("Browser action approval requested"):text.index("opened \"Fake")]
    assert "Always allow" not in box and "always" not in terminal.questions[-1].lower()
    assert 'opened "Fake Mail - Inbox" — http://127.0.0.1:' in text  # visible in concise
    assert "loop" in text and "of 20" in text  # the long-task turn cap holds with the browser


def test_m3_a_bare_letter_outside_a_text_field_is_refused_before_any_box(conn, data_dir,
                                                                        tmp_path, mail):
    responses = {"abre y pulsa": plan_reply(step("open1", "open", url=mail.url("index.html")),
                                            step("key1", "press", key="e")),
                 "(key1)": "No se pulsó."}
    provider = Recording(responses)
    terminal = ScriptedTerminal(["/browser on", "abre y pulsa"], [CODE])
    launcher = EdgeLauncher(data_dir, tmp_path / "edge-profile", headless=True)
    conversation, _, _ = make_conversation(conn, data_dir, terminal, provider,
                                           environ={}, mcp_config=lambda: NO_LIST,
                                           browser_launcher=lambda: launcher)
    asyncio.run(conversation.run())
    assert terminal.text.count("Browser action approval requested") == 1  # the open only
    assert "refused: browser.press: shortcut_key" in terminal.text
    assert rows(conn, "SELECT tool, status FROM tool_calls WHERE server = 'browser' "
                      "ORDER BY created_at, rowid") == [("open", "completed"),
                                                        ("press", "failed")]


def test_m1_playwright_syntax_is_refused_and_a_shadow_button_is_described_as_it_acts(tmp_path,
                                                                                    mail):
    async def work(tab):
        await tab.open(mail.url("tricky.html"))
        codes = []
        for given in ("button >> nth=0", "xpath=//button", "text=Go", "internal:role=button",
                      "//button", "nth=0"):
            try:
                await tab.target(given)
            except BrowserToolError as refused:
                codes.append(refused.code)
        shadow = await tab.target("#send")
        return codes, shadow

    codes, shadow = asyncio.run(_with_tab(tmp_path, work))
    assert codes == ["bad_selector"] * 6
    assert (shadow.role, shadow.name, shadow.selector) == ("button", "Send", "css=#send")


def test_m2_the_click_box_says_where_a_link_and_a_submit_go(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("tricky.html"))
        link = await tab.target("#away")
        submit = await tab.target("#go")
        return (box_rows("click", {"target": "#away"}, link, None, tab_url=tab.current_url()),
                box_rows("click", {"target": "#go"}, submit, None, tab_url=tab.current_url()))

    link, submit = asyncio.run(_with_tab(tmp_path, work))
    assert "href:    http://elsewhere.invalid/elsewhere" in link
    assert "host:    elsewhere.invalid (leaves 127.0.0.1)" in link
    assert "submits: POST http://elsewhere.invalid/collect" in submit
    assert "host:    elsewhere.invalid (leaves 127.0.0.1)" in submit


def test_m3_the_press_box_shows_the_focus_and_its_form(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("tricky.html"))
        before = await tab.focus()
        await tab.page.locator("#note").focus()
        after = await tab.focus()
        return before, box_rows("press", {"key": "Enter"}, None, None,
                                tab_url=tab.current_url(), focus=after)

    before, rows = asyncio.run(_with_tab(tmp_path, work))
    assert before is None
    assert 'focus:   textbox "Note"' in rows
    assert ("form:    POST http://elsewhere.invalid/collect (host elsewhere.invalid (leaves "
            "127.0.0.1))") in rows
    assert "warning: this key can submit or send" in rows


def test_s1_s2_secrets_and_cheaply_hidden_text_are_never_read(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("tricky.html"))
        return await tab.read()

    text = asyncio.run(_with_tab(tmp_path, work))
    assert 'textbox "Note" value="draft"' in text
    for secret in ("synthetic-pass", "000111", "0000 1111"):
        assert secret not in text
    for hidden in ("transparent helper", "tiny helper", "far right helper"):
        assert hidden not in text


def test_s5_a_window_the_page_opens_is_closed(tmp_path, mail):
    async def work(tab):
        await tab.open(mail.url("tricky.html"))
        await tab.click(await tab.target("#pop"))
        await asyncio.sleep(1)
        return tab.take_popups(), len(tab.page.context.pages)

    popups, pages = asyncio.run(_with_tab(tmp_path, work))
    assert popups == 1 and pages <= 2  # the tab (and the launch's first blank page) only
