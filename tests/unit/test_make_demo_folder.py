"""The example folder of the five-minute demo (`scripts/make_demo_folder.py`) and the Mock's
scripted answers of its offline variant, driven through the plain conversation.

Everything is synthetic and written under pytest's temporary folder.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "make_demo_folder.py"


def load_script() -> Any:
    spec = importlib.util.spec_from_file_location("make_demo_folder_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


demo = load_script()


def unittest_in(folder: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "unittest"], cwd=folder, capture_output=True,
                          text=True, timeout=60, check=False)


def test_the_folder_holds_the_two_files_with_lf_line_ends(tmp_path: Path) -> None:
    target = tmp_path / "new" / "demo"
    assert demo.main([str(target)]) == 0
    assert sorted(p.name for p in target.iterdir()) == ["calc.py", "test_calc.py"]
    for name, text in demo.FILES.items():
        raw = (target / name).read_bytes()
        assert raw == text.encode("utf-8") and b"\r" not in raw


def test_its_tests_fail_on_average_until_the_bug_is_fixed(tmp_path: Path) -> None:
    demo.make(tmp_path / "demo")
    failing = unittest_in(tmp_path / "demo")
    assert failing.returncode == 1
    assert "FAIL: test_average_of_three" in failing.stderr
    assert "FAILED (failures=1)" in failing.stderr
    calc = tmp_path / "demo" / "calc.py"
    calc.write_bytes(calc.read_bytes().replace(demo.BUG_LINE.encode(), demo.FIX_LINE.encode()))
    passing = unittest_in(tmp_path / "demo")
    assert passing.returncode == 0 and "Ran 3 tests" in passing.stderr


def test_an_empty_existing_folder_is_used(tmp_path: Path) -> None:
    demo.make(tmp_path)
    assert (tmp_path / "calc.py").is_file()


@pytest.mark.parametrize("what", ["a file inside", "a hidden file inside", "a file"])
def test_a_folder_that_is_not_empty_or_a_file_is_refused_and_left_as_it_was(
        tmp_path: Path, what: str) -> None:
    target = tmp_path / "target"
    if what == "a file":
        target.write_bytes(b"mine\n")
    else:
        target.mkdir()
        (target / ("notes.txt" if what == "a file inside" else ".keep")).write_bytes(b"mine\n")
    before = sorted(p.name for p in tmp_path.rglob("*"))
    with pytest.raises(SystemExit) as refused:
        demo.main([str(target)])
    assert "error:" in str(refused.value)
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_the_mock_answers_are_written_outside_the_folder_only(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="outside"):
        demo.main([str(tmp_path / "demo"), "--mock-responses", str(tmp_path / "demo" / "m.json")])
    assert not (tmp_path / "demo").exists()
    existing = tmp_path / "taken.json"
    existing.write_bytes(b"{}")
    with pytest.raises(SystemExit, match="already exists"):
        demo.main([str(tmp_path / "demo"), "--mock-responses", str(existing)])
    assert existing.read_bytes() == b"{}" and not (tmp_path / "demo").exists()

    from harness.providers.mock import load_responses

    answers = tmp_path / "mock.json"
    assert demo.main([str(tmp_path / "demo"), "--mock-responses", str(answers)]) == 0
    assert load_responses(str(answers)) == demo.mock_responses()
    assert json.loads(answers.read_text(encoding="utf-8"))  # plain JSON, UTF-8


def test_the_offline_variant_runs_the_five_steps_with_the_mock(tmp_path: Path) -> None:
    """The demo's messages, typed in the plain conversation with the scripted Mock: two reads
    by rule, a failing run, an edit, a passing run and `/undo`, each change and each run in its
    own box, approved by its code."""
    program_dir = Path(sys.executable).parent
    if shutil.which("python3", path=str(program_dir)) is None:
        pytest.skip("no python3 next to this interpreter: the offline script runs python3")
    from harness.mcp.config import LoadedConfig
    from harness.providers.mock import MockProvider
    from harness.storage.database import open_database
    from tests.shell_support import CODE, ScriptedTerminal, make_conversation

    work = tmp_path / "demo"
    demo.make(work)
    data = tmp_path / "data"
    environ = {k: v for k, v in os.environ.items() if not k.startswith("HARNESS_")}
    environ["PATH"] = str(program_dir)
    conn = open_database(data)
    try:
        terminal = ScriptedTerminal([f"/workspace {work}", *demo.MESSAGES, "/undo"], [CODE] * 5)
        conversation, _, _ = make_conversation(
            conn, data, terminal, MockProvider(responses=demo.mock_responses()),
            environ=environ, mcp_config=lambda: LoadedConfig(None))
        asyncio.run(conversation.run())
    finally:
        conn.close()
    text = terminal.text
    assert "plan: 2 steps: workspace.read calc.py; workspace.read test_calc.py" in text
    assert text.count("Run approval requested") == 2
    assert "ran: python3 -m unittest: exit 1 in" in text
    assert "ran: python3 -m unittest: exit 0 in" in text
    assert text.count("Edit approval requested") == 1
    assert f"-{demo.BUG_LINE}" in text and f"+{demo.FIX_LINE}" in text
    assert "written: step 1 of 1 (e): workspace.edit calc.py" in text
    assert "Undo approval requested" in text and "undone: calc.py" in text
    for answer in ("Falla test_average_of_three", "Cambié la división", "Las tres pruebas pasan"):
        assert answer in text
    assert "[mock " not in text  # every prompt found its scripted answer
    assert (work / "calc.py").read_bytes() == demo.CALC.encode("utf-8")
