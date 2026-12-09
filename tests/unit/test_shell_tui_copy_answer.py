"""`/copy` copies the model's last answer, whichever way it came (bugfix/copy-last-answer).

Seen by hand: a plain message answered through the agent loop, then `/copy`, put the loop's
own status lines on the clipboard (`loop …: completed (answer) after 1 send(s) …`), not the
reply, because the newest block shown after a loop is a harness line. Here the same paths run
on the full screen with the scripted Mock and a fake clipboard: the loop with no plan (with
and without a vault), the loop after a plan with tool steps, `/plan`, plain chat, and a slash
command that printed after the answer. Everything is synthetic; nothing leaves the machine.
"""

from __future__ import annotations

import pytest

from harness.mcp.config import LoadedConfig
from harness.shell.blocks import body_text
from tests.mcp_support import DEFAULT_TOOLS, hang_guard  # noqa: F401
from tests.plan_support import ALPHA, BETA, McpList, plan_reply
from tests.tui_support import SIZE, FakeClipboard, Tui
from tests.unit.test_shell_agent import FINAL, LoopMock, turn
from tests.workspace_support import builder

AUTO = {**DEFAULT_TOOLS, "get_project_metadata": {**DEFAULT_TOOLS["get_project_metadata"],
                                                   "auto_read": True}}
LOOP = {"HARNESS_LOOP_PROVIDERS": "mock"}
MEMORY = {**LOOP, "HARNESS_MEMORY_MACHINE": "equipo-demo"}
CHAT = {"HARNESS_LOOP_PROVIDERS": "none"}
GREETING = "Hola, soy una respuesta sintetica sin plan."


@pytest.fixture
def mcp(tmp_path, hang_guard) -> McpList:  # noqa: F811
    return McpList(tmp_path / "mcp", tools=AUTO)


def _said(tui: Tui) -> list[str]:
    return [line for block in tui.blocks("harness") for line in block.split("\n")
            if line.startswith("copy: ")]


def _copied(tui: Tui) -> list[str]:
    return [data.decode("utf-8") for _, data in tui.clipboard.taken]


def _text(block) -> str:
    return "\n".join(body_text(row) for row in block.rows)


def _data_dir(tmp_path):
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    return data_dir


async def _work_folder(tui: Tui, pilot, root) -> None:
    await tui.send(pilot, f"/workspace {root}")
    await tui.until(pilot, lambda: str(root.resolve()) in tui.side().replace("\n", ""))


async def _copy(tui: Tui, pilot, count: int = 1) -> list[str]:
    await tui.send(pilot, "/copy")
    await tui.until(pilot, lambda: len(_said(tui)) == count)
    return _copied(tui)


async def _loop_done(tui: Tui, pilot, sends: int) -> None:
    await tui.until(pilot, lambda: f"completed (answer), {sends} send(s)" in tui.side())
    await tui.ready(pilot)


async def test_copy_after_a_loop_answer_with_no_plan_yields_exactly_the_answer(tmp_path, mcp):
    tui = Tui(_data_dir(tmp_path), LoopMock({turn(1): GREETING}),
              clipboard=FakeClipboard({"pbcopy": 0}), environ=LOOP, mcp_config=mcp.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "hola")
        await _loop_done(tui, pilot, 1)
        # tui-messages: the loop's narration is in the turn's details (part of `/copy all`)
        assert "the reply holds no plan; it is the answer" in tui.app.shown_text("all")
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


async def test_copy_after_a_loop_answer_with_a_vault_and_a_work_folder_yields_only_the_answer(
        tmp_path, vault):
    """The owner's case: memory lines before the reply, loop and capture lines after it."""
    built = builder.build(tmp_path / "base")
    tui = Tui(_data_dir(tmp_path), LoopMock({turn(1): GREETING}),
              clipboard=FakeClipboard({"pbcopy": 0}), vault=vault, environ=MEMORY,
              mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=(140, 40)) as pilot:
        await _work_folder(tui, pilot, built.root)
        await tui.send(pilot, "hola")
        await _loop_done(tui, pilot, 1)
        harness = tui.app.shown_text("all")  # the details included (tui-messages)
        assert "context:" in harness and "it is the answer" in harness
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


async def test_copy_after_a_loop_answer_with_a_vault_only_yields_only_the_answer(tmp_path,
                                                                                  vault):
    tui = Tui(_data_dir(tmp_path), LoopMock({turn(1): GREETING}),
              clipboard=FakeClipboard({"pbcopy": 0}), vault=vault, environ=MEMORY,
              mcp_config=lambda: LoadedConfig(None))
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "hola")
        await _loop_done(tui, pilot, 1)
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


async def test_copy_after_a_plan_with_tool_steps_yields_the_final_answer_only(tmp_path, mcp):
    provider = LoopMock({turn(1): plan_reply(ALPHA), turn(2): plan_reply(BETA),
                         turn(3): FINAL})
    tui = Tui(_data_dir(tmp_path), provider, clipboard=FakeClipboard({"pbcopy": 0}),
              environ=LOOP, mcp_config=mcp.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "pregunta con pasos")
        await _loop_done(tui, pilot, 3)
        assert await _copy(tui, pilot) == [FINAL]
        await tui.send(pilot, "/exit")


async def test_copy_after_a_plan_mode_answer_yields_exactly_the_answer(tmp_path, mcp):
    tui = Tui(_data_dir(tmp_path), LoopMock({turn(1): GREETING}),
              clipboard=FakeClipboard({"pbcopy": 0}), environ=LOOP, mcp_config=mcp.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "/plan hola")
        await _loop_done(tui, pilot, 1)
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


async def test_copy_after_a_chat_only_answer_yields_exactly_the_answer(tmp_path):
    tui = Tui(_data_dir(tmp_path), clipboard=FakeClipboard({"pbcopy": 0}), environ=CHAT)
    tui.provider.answer = GREETING
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "hola")
        await tui.until(pilot, lambda: tui.blocks("foreign"))
        await tui.ready(pilot)
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


@pytest.mark.parametrize("command", ["/status", "/context"])
async def test_copy_after_a_slash_command_that_printed_yields_the_last_answer(tmp_path, mcp,
                                                                             command):
    tui = Tui(_data_dir(tmp_path), LoopMock({turn(1): GREETING}),
              clipboard=FakeClipboard({"pbcopy": 0}), environ=LOOP, mcp_config=mcp.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "hola")
        await _loop_done(tui, pilot, 1)
        shown = len(tui.app.session_log.turns)
        await tui.send(pilot, command)
        await tui.until(pilot, lambda: len(tui.app.session_log.turns) > shown
                        and tui.app.session_log.turns[-1].items)
        await tui.ready(pilot)
        # what the command printed is the newest block, and it is not the answer
        assert _text(tui.app.session_log.turns[-1].items[-1]) != GREETING
        assert await _copy(tui, pilot) == [GREETING]
        await tui.send(pilot, "/exit")


async def test_copy_before_any_answer_copies_the_newest_block_shown(tmp_path):
    tui = Tui(_data_dir(tmp_path), clipboard=FakeClipboard({"pbcopy": 0}), environ=CHAT)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, "/status")
        await tui.until(pilot, lambda: tui.app.session_log.turns[-1].items)
        await tui.ready(pilot)
        [copied] = await _copy(tui, pilot)
        assert copied and "/copy" not in copied
        assert tui.provider.calls == 0
        await tui.send(pilot, "/exit")
