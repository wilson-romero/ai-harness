"""memory-curator D8 (slice D2, task 2.7): the second unboxed write of the vault, the session
digest, has one path, pinned by name, like the capture's (`test_memory_capture_structure.py`).

`decisions.write_digest` is called only by `curation_flow._digest`, once; `curation_flow.
curate_pass` only by `Conversation._curate`; and that only at the opening (`run`), after a
session switch (`_switch_to`) and with `/curate now` (`_cmd_curate`), never inside a turn. No
tool of the model (the memory server, a plan, the agent loop, the work folder's tools, an MCP
server) imports the curator's write, and the folder of a digest can only come from
`capture_folder`. A change that adds a caller fails here first and must be argued in the
design. Every entry of the allowed sets below is stated, nothing is loosened from the capture's
test."""

from __future__ import annotations

import ast
from pathlib import Path

from tests.security.test_memory_capture_structure import HARNESS, REPO_ROOT, _calls_by_function

# The model's ways into the harness: none may name the curator.
MODEL_REACHABLE = ("memory_server.py", "mcp/plan_run.py", "mcp/plan_flow.py", "mcp/loop.py",
                   "mcp/loop_flow.py", "mcp/worker.py", "mcp/gateway.py", "mcp/client.py",
                   "workspace/server.py", "workspace/tools.py", "workspace/run_flow.py")


def _calls_in(module: str, name: str) -> int:
    tree = ast.parse((REPO_ROOT / module).read_text(encoding="utf-8"))
    return sum(1 for node in ast.walk(tree) if isinstance(node, ast.Call) and (
        getattr(node.func, "attr", None) == name or getattr(node.func, "id", None) == name))


def test_only_the_curation_flow_calls_the_digest_writer_and_once():
    assert _calls_by_function("write_digest") == {("harness/curation_flow.py", "_digest")}
    assert _calls_in("harness/curation_flow.py", "write_digest") == 1


def test_only_the_curation_flow_drops_a_digest_temp():
    assert _calls_by_function("drop_digest_temp") == {("harness/curation_flow.py",
                                                       "_reconcile")}


def test_only_the_conversation_starts_a_pass():
    assert _calls_by_function("curate_pass") == {("harness/shell/conversation.py", "_curate")}


def test_the_conversation_curates_only_between_turns():
    """At the opening (`run`, after the header), after a session switch (`_switch_to`) and
    with `/curate now` (`_cmd_curate`): never from `_question`, `_run_agent` or a plan."""
    assert _calls_by_function("_curate") == {
        ("harness/shell/conversation.py", "run"),
        ("harness/shell/conversation.py", "_switch_to"),
        ("harness/shell/conversation.py", "_cmd_curate"),
        ("harness/curation_flow.py", "_pass"),  # its own inner `_curate`, inside a pass
    }


def test_no_tool_of_the_model_can_reach_the_curator():
    for module in MODEL_REACHABLE:
        source = (HARNESS / module).read_text(encoding="utf-8")
        for name in ("curation_flow", "write_digest", "curate_pass", "drop_digest_temp"):
            assert name not in source, (module, name)


def test_the_curator_never_writes_through_the_boxed_writers():
    source = (HARNESS / "curation_flow.py").read_text(encoding="utf-8")
    for boxed in ("write_note", "write_decision", "write_flow", "remember_flow",
                  "write_capture", "archive_note"):
        assert boxed not in source, boxed


def test_the_folder_of_a_digest_only_comes_from_capture_folder():
    """`write_digest` takes a project slug, never a folder: the folder is `capture_folder`'s
    (`projects/<slug>/sessions/harness/` or `daily/harness/`), checked by the writer."""
    tree = ast.parse((HARNESS / "memory" / "decisions.py").read_text(encoding="utf-8"))
    (function,) = [node for node in ast.walk(tree)
                   if isinstance(node, ast.FunctionDef) and node.name == "write_digest"]
    assert [arg.arg for arg in function.args.args] == ["root", "project", "name", "data",
                                                       "temp_name"]
    called = {getattr(node.func, "id", getattr(node.func, "attr", None))
              for node in ast.walk(function) if isinstance(node, ast.Call)}
    assert "capture_folder" in called and "_capture_dir" in called
    assert "mkdir" not in called and "_make_dirs" not in called


def test_the_curator_s_write_and_its_pass_never_import_a_provider():
    """A pass sends nothing: neither the flow nor the curator imports a provider or the
    network."""
    for module in ("curation_flow.py", "memory/curator.py", "curation_plan.py"):
        source = (HARNESS / module).read_text(encoding="utf-8")
        for name in ("providers", "provider", "socket", "urllib", "http", "playwright"):
            assert f"import {name}" not in source and f"from harness.{name}" not in source, (
                module, name)
