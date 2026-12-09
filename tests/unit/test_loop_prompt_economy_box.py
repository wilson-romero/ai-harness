"""loop-prompt-economy D5, D6: the box of a file change shows the change first and its
technical fields after it, and on the full screen the folded blocks of each output style.

Security invariants, in every output style: the content rows of the box are the diff that is
written, byte for byte; the warning line is above the diff, never folded; invisible characters
are shown escaped; the hash shown is the one recorded and bound (its domain unchanged); Approve
waits for the end of the content to have been shown; an expired box writes nothing. Synthetic
folder in `tmp_path`, scripted Mock; nothing real is read or written."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from harness.mcp.config import LoadedConfig
from harness.skills.approvals import APPROVAL_RULE
from harness.workspace import write as w
from harness.workspace.write_flow import WARNING, Asker, ask, header_lines
from tests.mcp_support import hang_guard  # noqa: F401
from tests.plan_support import plan_reply, rows
from tests.shell_support import CODE, ScriptedTerminal
from tests.tui_support import SIZE, Tui
from tests.unit.test_shell_tui_buttons import _box, _button, _enabled, _text
from tests.unit.test_workspace_shell import Recording
from tests.unit.test_workspace_write import reads_of
from tests.unit.test_workspace_write_shell import ASK_EDIT, ASK_READ, EDIT_APP, READ_APP, _run
from tests.workspace_support import builder, built, root  # noqa: F401 - fixtures

ASK_TAB = "cambia la segunda linea"
READ_TAB = {"id": "r", "server": "workspace", "tool": "read", "args": {"path": "docs/tab.txt"}}
EDIT_TAB = {"id": "t", "server": "workspace", "tool": "edit",
            "args": {"path": "docs/tab.txt", "old_lines": ["segunda"],
                     "new_lines": ["tercera"]}}
STYLES = ("concise", "normal", "explain")


@pytest.fixture
def folder(tmp_path):
    return builder.build(tmp_path / "base")


def _box_of(text_lines: list[str]) -> tuple[list[str], list[str], list[str]]:
    """(above the diff, the diff rows, below it) of the last box in the plain mode."""
    start = max(i for i, line in enumerate(text_lines)
                if line.endswith("approval requested"))
    first = text_lines.index(APPROVAL_RULE, start)
    second = text_lines.index(APPROVAL_RULE, first + 1)
    end = next(i for i in range(second + 1, len(text_lines))
               if not text_lines[i].startswith("  "))
    return text_lines[start:first], text_lines[first + 1:second], text_lines[second + 1:end]


# -- D5: the order of the box, and what it binds ---------------------------------------------------


def test_the_box_shows_the_file_its_change_and_the_warning_first_then_the_diff_then_details(
        conn, data_dir, folder):
    text, _ = _run(conn, data_dir, folder, {ASK_READ: plan_reply(READ_APP),
                                            ASK_EDIT: plan_reply(EDIT_APP)},
                   [ASK_READ, ASK_EDIT], approvals=[CODE])
    above, diff, below = _box_of(text.split("\n"))
    assert [line.split(":")[0].strip() for line in above] == [
        "Edit approval requested", "file", "warning", "bytes"]
    assert above[1] == "  file:     src/app.py: an edit of a file read in this session"
    assert above[2] == f"  warning:  {WARNING}" and "no sandbox" in above[2]
    assert "virtual environment's Python" in WARNING  # finding 5: the meaning kept
    assert re.fullmatch(r"  bytes:    \d+ -> \d+; lines \+1 -1", above[3])
    assert diff[0].startswith("| ") and '| -    return f"hello, {name}"' in diff
    assert [line.split(":")[0].strip() for line in below] == ["details", "source", "hash",
                                                              "expires"]
    shown_hash = below[2].split()[-1]
    assert rows(conn, "SELECT approval_hash FROM workspace_writes") == [(shown_hash,)]


def test_the_hash_domain_is_unchanged_and_binds_the_diff_not_the_layout(root):  # noqa: F811
    assert w.CHANGE_DOMAIN == b"ai-harness/workspace-change/v1\n"
    (root.path / "docs" / "f.txt").write_bytes(b"uno\ndos\n")
    reads = reads_of(root, "docs/f.txt")
    change = w.prepare_edit(root, "docs/f.txt", ["dos"], ["tres"], reads)
    digest = w.change_hash(change, session="s", source="src", folder="f" * 64)
    notice = header_lines(change, where="w", folder="f" * 64, source="src",
                          approval_hash=digest, expires="e")
    seen: list[tuple] = []

    def show(head, content, details):
        seen.append((head, content, details))
        return "\n".join([*head, *content, *details])

    for explain in (False, True):
        asker = Asker(terminal=ScriptedTerminal([], [], interactive=False), show=show,
                      say=lambda _: None, ttl_s=900, explain=explain)
        assert ask(asker, notice, list(change.diff), digest, datetime.now(UTC))[0] == \
            "undecided"
    (head_a, rows_a, below_a), (head_b, rows_b, below_b) = seen
    assert rows_a == rows_b == list(change.diff)  # the content is the diff, in every style
    assert head_a == head_b and f"  warning:  {WARNING}" in head_a
    assert below_a != below_b and any(digest in line for line in below_a) and \
        any(digest in line for line in below_b)
    assert w.change_hash(change, session="s", source="src", folder="f" * 64) == digest


@pytest.mark.parametrize("style", STYLES)
def test_in_every_style_the_box_keeps_its_warning_its_exact_diff_and_escapes(
        conn, data_dir, folder, style):
    (folder.root / "docs" / "tab.txt").write_bytes("\tuno‮\nsegunda\n".encode())
    text, _ = _run(conn, data_dir, folder, {ASK_READ: plan_reply(READ_TAB),
                                            ASK_TAB: plan_reply(EDIT_TAB)},
                   [f"/output {style}", ASK_READ, ASK_TAB],
                   approvals=[CODE])
    above, diff, below = _box_of(text.split("\n"))
    assert f"  warning:  {WARNING}" in above
    assert "| -segunda" in diff and "| +tercera" in diff
    assert any("<U+0009>uno<U+202E>" in line for line in diff)
    assert "‮" not in text and "\t" not in "\n".join(diff)
    labels = [line.split(":")[0].strip() for line in below]
    assert labels == (["folder", "format", "source", "shown", "hash", "expires"]
                      if style == "explain" else ["details", "source", "hash", "expires"])
    assert (folder.root / "docs" / "tab.txt").read_bytes().endswith(b"tercera\n")


# -- D5 on the full screen ------------------------------------------------------------------------

LINES = [f"linea {n} de una nota sintetica" for n in range(150)]
LONG = {"id": "w", "server": "workspace", "tool": "write",
        "args": {"path": "docs/larga.md", "lines": LINES}}


async def test_the_full_screen_box_puts_the_details_below_and_approve_still_waits_for_the_end(
        tmp_path):
    built_folder = builder.build(tmp_path / "base")
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({"crea una nota larga": plan_reply(LONG)}), arm_s=0.2,
              environ={}, mcp_config=lambda: LoadedConfig(None))
    target = built_folder.root / "docs" / "larga.md"
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, f"/workspace {built_folder.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, "crea una nota larga")  # a plain message: the agent
        box = await tui.approval_box(pilot)
        header = _text(tui, "approval-header")
        details = _text(tui, "approval-details")
        assert "file:" in header and "warning:" in header and "no sandbox" in header
        assert "hash:" not in header and "folder" not in header
        assert "hash:" in details and box.approval_hash in details and "expires:" in details
        # One scrolling region, in this order (independent review of #63, BLOQUEA-1).
        parts = [w.id for w in box.query("#approval-scroll > *")]
        assert parts == ["approval-header", "approval-content", "approval-details"]
        order = [w.id for w in box.query("#approval-box > *")]
        assert order.index("approval-scroll") < order.index("approval-more")
        await _enabled(tui, pilot, "reject")
        await pilot.pause(0.2)
        assert _button(tui, "approve").disabled  # the end of the diff is not shown yet
        # What must be seen is the whole box: its header and details as well as the diff.
        assert box._key == (*box._header, "\x00", *box._content, "\x00", *box._details)
        await tui.read_box(pilot)  # every row of the box, page by page (review of #63)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.exists())
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert target.read_text(encoding="utf-8") == "\n".join(LINES) + "\n"


# -- review of #62, finding 4: a usable box in a small window -------------------------------------

DEEP = "docs/carpeta-de-nombre-largo/otra-carpeta-larga/nota-larga.md"  # 61 of 64 characters
LONG_DEEP = {"id": "w", "server": "workspace", "tool": "write",
             "args": {"path": DEEP, "lines": LINES}}


@pytest.mark.parametrize(("size", "whole_head"), [((80, 24), True), ((60, 20), True),
                                                  ((60, 16), False), ((30, 30), False)])
async def test_a_small_window_still_shows_the_file_the_warning_and_a_diff_that_scrolls(
        tmp_path, size, whole_head):
    """At 80x24 and 60x20 the file and the warning are on the screen with the diff. Smaller
    still, the header scrolls inside its share of the box; the diff keeps its rows and its
    end can be reached, so Approve can be enabled at every size (before: NO_ROOM)."""
    built_folder = builder.build(tmp_path / "base")
    (built_folder.root / DEEP).parent.mkdir(parents=True)
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    tui = Tui(data_dir, Recording({"crea una nota larga": plan_reply(LONG_DEEP)}), arm_s=0.2,
              environ={}, mcp_config=lambda: LoadedConfig(None))
    target = built_folder.root / DEEP
    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, f"/workspace {built_folder.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side())
        await tui.send(pilot, "crea una nota larga")  # a plain message: the agent
        box = await tui.approval_box(pilot)
        await _enabled(tui, pilot, "reject")
        await pilot.pause(0.3)
        area = box.query_one("#approval-content")
        assert area.size.height >= 3  # the diff always has rows (never NO_ROOM here)
        screen = tui.screen()
        assert "file:" in screen and "Approve" in screen
        assert ("warning:" in screen) or not whole_head
        assert _button(tui, "approve").disabled  # the end of the diff is not shown yet
        await tui.read_box(pilot)  # every row of the box, page by page (review of #63)
        await _enabled(tui, pilot, "approve")
        await pilot.click("#approve")
        await tui.until(pilot, lambda: target.exists())
        await tui.ready(pilot)
        await tui.send(pilot, "/exit")
    assert target.read_text(encoding="utf-8") == "\n".join(LINES) + "\n"


# -- D6 on the full screen ------------------------------------------------------------------------


async def _agent_on_screen(tmp_path, style):
    from tests.plan_support import McpList
    from tests.unit.test_loop_prompt_economy import PlainMock
    from tests.unit.test_shell_agent import AGENT_LINE, AUTO, THREE

    mcp_list = McpList(tmp_path / f"mcp-{style}", tools=AUTO)
    data_dir = tmp_path / f"datos-{style}"
    data_dir.mkdir()
    provider = PlainMock(THREE)
    tui = Tui(data_dir, provider, environ={"HARNESS_LOOP_PROVIDERS": "mock"},
              mcp_config=mcp_list.load)
    async with tui.app.run_test(size=SIZE) as pilot:
        await tui.send(pilot, f"/output {style}")
        await tui.send(pilot, AGENT_LINE)
        await tui.until(pilot, lambda: "completed (answer), 3 send(s)" in tui.side())
        await tui.ready(pilot)
        from harness.shell.tui import ForeignBlock
        blocks = list(tui.app.query(ForeignBlock))
        result = [(b.kind, b.fold.value, b.folded) for b in blocks]
        if style == "normal":  # one keypress opens a folded block
            detail = next(b for b in blocks if b.kind == "detail")
            tui.app.toggle_item(detail)
            await pilot.pause(0.05)
            result.append(("opened", detail.fold.value, None))
        await tui.send(pilot, "/exit")
    return result, provider.prompts


async def test_each_style_on_the_full_screen(tmp_path, hang_guard):  # noqa: F811
    concise, sent_concise = await _agent_on_screen(tmp_path, "concise")
    normal, sent_normal = await _agent_on_screen(tmp_path, "normal")
    explain, sent_explain = await _agent_on_screen(tmp_path, "explain")
    # concise (tui-messages): the answer is the only foreign block on the full screen; the
    # two `running plan:` step lists (the canonical plan that runs) went whole to the turn's
    # details, and every send, raw plan and result is a line.
    assert [kind for kind, _, _ in concise] == ["reply"]
    # normal: the sends and the plans are folded blocks, the results whole.
    details = [(fold, folded[0]) for kind, fold, folded in normal if kind == "detail"]
    assert len(details) == 4 and {fold for fold, _ in details} == {"collapsed"}
    assert sum(words.startswith("sending to mock: turn") for _, words in details) == 2
    assert sum(words.startswith("plan: 1 step") for _, words in details) == 2
    assert normal[-1] == ("opened", "expanded", None)
    # explain: nothing folded.
    assert all(kind != "detail" for kind, _, _ in explain) and len(explain) >= 7
    assert len(sent_concise) == len(sent_normal) == len(sent_explain) == 3
