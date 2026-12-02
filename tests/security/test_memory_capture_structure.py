"""memory-capture D6: the one unboxed write of the vault has one path, pinned by name.

`decisions.write_capture` is called only by `capture_flow._capture`; `capture_flow.capture_turn`
only by `Conversation._capture`; and that only after a completed turn (`_question`, `_run_agent`).
No other module of `harness/` names `write_capture`, `capture_turn` or the capture's folders as a
write target. A change that adds a second caller, or lets the capture write through
`write_note`, fails here first and must be argued in the design."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HARNESS = REPO_ROOT / "harness"


def _calls_by_function(name: str) -> set[tuple[str, str]]:
    """(module, enclosing function) of every call of a function named `name` in harness/."""
    found: set[tuple[str, str]] = set()
    for path in sorted(HARNESS.rglob("*.py")):
        module = path.relative_to(REPO_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))

        def visit(node: ast.AST, where: str) -> None:
            for child in ast.iter_child_nodes(node):
                inner = where
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = child.name
                if isinstance(child, ast.Call):
                    func = child.func
                    called = func.attr if isinstance(func, ast.Attribute) else (
                        func.id if isinstance(func, ast.Name) else None)
                    if called == name:
                        found.add((module, where))
                visit(child, inner)

        visit(tree, "<module>")
    return found


def test_only_the_capture_flow_calls_the_capture_writer():
    assert _calls_by_function("write_capture") == {("harness/capture_flow.py", "_capture")}


def test_only_the_conversation_starts_a_capture():
    assert _calls_by_function("capture_turn") == {("harness/shell/conversation.py", "_capture")}


def test_the_conversation_captures_only_after_a_completed_turn():
    assert _calls_by_function("_capture") == {
        ("harness/shell/conversation.py", "_question"),
        ("harness/shell/conversation.py", "_run_agent"),
        ("harness/capture_flow.py", "capture_turn"),  # its own inner `_capture`
    }


def test_the_capture_never_writes_through_the_boxed_writers():
    source = (HARNESS / "capture_flow.py").read_text(encoding="utf-8")
    for boxed in ("write_note", "write_decision", "write_flow", "remember_flow"):
        assert boxed not in source, boxed


def test_no_tool_of_the_model_can_reach_the_capture():
    """The memory server and the work folder's tools never import the capture's write."""
    for module in ("memory_server.py", "mcp/plan_run.py", "mcp/loop_flow.py",
                   "workspace/server.py"):
        source = (HARNESS / module).read_text(encoding="utf-8")
        assert "capture_flow" not in source and "write_capture" not in source, module


def test_a_capture_never_lands_in_the_owner_s_own_sessions_or_daily():
    """Review of #75, M2-M4: the owner's scripts list `sessions/*.md` and `daily/*.md` with
    `ls` and `find -maxdepth 1`; a capture is always one folder deeper, in `harness/`."""
    from harness.memory.capture import capture_folder
    from harness.memory.decisions import _CREATABLE
    from harness.memory.paths import CAPTURE_DIR, is_capture_dir

    assert CAPTURE_DIR == "harness"
    for project in ("demo-alpha", None):
        parts = capture_folder(project)
        assert parts[-1] == CAPTURE_DIR and parts[-2] in ("sessions", "daily")
        assert is_capture_dir("/".join(parts))
        assert not is_capture_dir("/".join(parts[:-1]))
    assert _CREATABLE == 2  # sessions/ or daily/, and harness/: never a project's folder
