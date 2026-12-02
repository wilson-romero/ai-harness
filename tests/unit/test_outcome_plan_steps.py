"""outcome-always-visible, review of #87: in a plan of several file changes, the outcome that
stopped the plan stays on the screen. Before: each later step said its own `not done` block
(`step N of 8 … not run: an earlier change was not written`) and moved the pane, so at 80x24
an `uncertain` first step was pushed off by seven yellow badges. Now the skipped steps are one
plain line, and the pane keeps the turn's first outcome not done in view (an uncertain one
first) while the rest of the turn arrives, the loop's next reply included.

Read on the composed screen cut to the pane. Synthetic folder, the Mock held between turns."""

from __future__ import annotations

import pytest

from harness.mcp.config import LoadedConfig
from tests.outcome_support import (
    FILL_OF,
    WORDS,
    Held,
    badges,
    decide,
    last_said,
    outcome_shown,
    pane,
    refreshed,
    squash,
)
from tests.plan_support import plan_reply
from tests.tui_support import Tui
from tests.workspace_support import builder

NO_LIST = LoadedConfig(None)
SIZES = [(80, 24), (60, 18)]
SIZE_IDS = ["80x24", "60x18"]
TOTAL = 8


def _plan() -> str:
    return plan_reply(*[{"id": f"w{n}", "server": "workspace", "tool": "write",
                         "args": {"path": f"docs/nota-{n}.md",
                                  "lines": [f"Linea {k} sintetica." for k in range(6)]}}
                        for n in range(1, TOTAL + 1)])


def _data(tmp_path):
    data_dir = tmp_path / "datos"
    data_dir.mkdir()
    return data_dir


def _stops_at(write_flow, monkeypatch, step: int, error: Exception) -> None:
    """`apply_change` writes the steps before `step` and raises `error` on that one."""
    real = write_flow.apply_change
    calls: list[int] = []

    def apply(*args, **kwargs):
        calls.append(1)
        if len(calls) == step:
            raise error
        return real(*args, **kwargs)

    monkeypatch.setattr(write_flow, "apply_change", apply)


async def _stays(tui, pilot, line: str, state: str) -> None:
    """`line` whole in the pane after its state's words, on its fill."""
    await refreshed(tui, pilot)
    screen = squash(pane(tui))
    assert squash(line) in screen, f"not on the screen:\n{line}\n--- the pane:\n{pane(tui)}"
    assert (WORDS[state], FILL_OF[state]) in badges(tui), (WORDS[state], badges(tui))


@pytest.mark.parametrize("size", SIZES, ids=SIZE_IDS)
@pytest.mark.parametrize("case", ["uncertain-1", "refused-1", "uncertain-3"])
async def test_the_outcome_that_stopped_a_plan_stays_on_the_screen(tmp_path, monkeypatch,
                                                                    size, case):
    from harness.workspace import write_flow
    from harness.workspace.codes import WorkspaceRefused
    from harness.workspace.write import WriteUncertain

    state, step = {"uncertain-1": ("uncertain", 1), "refused-1": ("not_done", 1),
                   "uncertain-3": ("uncertain", 3)}[case]
    error = (WriteUncertain("the file may or may not have changed") if state == "uncertain"
             else WorkspaceRefused("changed", "the file changed while the box was open"))
    _stops_at(write_flow, monkeypatch, step, error)
    made = builder.build(tmp_path / "base")
    provider = Held({"escribe-ocho": _plan()})
    tui = Tui(_data(tmp_path), provider, arm_s=0.0, environ={}, mcp_config=lambda: NO_LIST)
    word = "uncertain" if state == "uncertain" else "refused"
    async with tui.app.run_test(size=size) as pilot:
        await tui.send(pilot, f"/workspace {made.root}")
        await tui.until(pilot, lambda: "Workspace" in tui.side() or "workspace:" in tui.text())
        await tui.ready(pilot)
        await tui.send(pilot, "escribe-ocho")
        for position in range(1, step + 1):
            await decide(tui, pilot, "approve")
            if position < step:  # written; the core then waits at the next step's box
                await tui.until(pilot, lambda p=position: last_said(
                    tui, f"written: step {p} of {TOTAL}") is not None)
        line = await outcome_shown(
            tui, pilot, f"{word}: step {step} of {TOTAL} (w{step})", state,
            waiting=lambda: provider.waiting() or tui.terminal.waiting_for_line())
        # The steps it stopped: one plain line, no badge of their own.
        skipped = last_said(tui, f"of {TOTAL} not run ({TOTAL - step} file change(s))")
        assert skipped is not None and f"steps {step + 1}-{TOTAL} of {TOTAL}" in skipped
        assert [w for w, _ in badges(tui)].count(WORDS["not_done"]) == (state == "not_done")
        # The loop's next turn (its reply) arrives in the same turn: the outcome stays.
        provider.release()
        await tui.ready(pilot)
        await _stays(tui, pilot, line, state)
        await tui.send(pilot, "/exit")
    written = sorted(p.name for p in (made.root / "docs").glob("nota-*.md"))
    assert written == [f"nota-{n}.md" for n in range(1, step)]
