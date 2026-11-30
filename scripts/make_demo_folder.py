"""Write the example folder of the five-minute demo (`docs/demo/mvp-5-minutos.md`).

Usage:
    python3 scripts/make_demo_folder.py TARGET [--mock-responses FILE]

TARGET is created if it does not exist; an existing TARGET must be an empty folder, so that
nothing of the presenter's is ever overwritten. It gets two synthetic files:

- `calc.py`: `add` and `average`, with a deliberate bug: `average` divides by 2, not by the
  number of values, so it is right for two values and wrong for three;
- `test_calc.py`: three `unittest` tests; one fails until the bug is fixed
  (`python3 -m unittest`, run inside TARGET).

`--mock-responses FILE` also writes the scripted answers of the Mock provider for the offline
variant of the demo (`HARNESS_MOCK_RESPONSES=FILE`): a JSON object of text found in a prompt ->
the answer. FILE must not exist yet and should be outside TARGET.

Standard library only; the same code on every platform. Files are written as UTF-8 with LF
line ends.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CALC = '''\
"""A tiny calculator for the demo."""


def add(a, b):
    return a + b


def average(numbers):
    """The mean of a non-empty list of numbers."""
    return sum(numbers) / 2
'''

TEST_CALC = '''\
import unittest

import calc


class CalcTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(calc.add(2, 3), 5)

    def test_average_of_two(self):
        self.assertEqual(calc.average([2, 4]), 3)

    def test_average_of_three(self):
        self.assertEqual(calc.average([1, 2, 3]), 2)
'''

FILES = {"calc.py": CALC, "test_calc.py": TEST_CALC}

BUG_LINE = "    return sum(numbers) / 2"
FIX_LINE = "    return sum(numbers) / len(numbers)"

# The five messages of the demo, typed as they are here.
MESSAGES = (
    "lee calc.py y test_calc.py y dime en dos frases qué hacen",
    "corre las pruebas con python3 -m unittest",
    "arregla average en calc.py",
    "corre las pruebas otra vez",
)
# The fifth step is the command `/undo`, not a message to the model.

PLAN_FORMAT = "ai-harness/plan/1"
NONCE = "{{plan_nonce}}"  # the Mock puts the nonce of the question here


def _plan(*steps: dict) -> str:
    body = json.dumps({"format": PLAN_FORMAT, "nonce": NONCE, "steps": list(steps)},
                      ensure_ascii=False)
    return f"Propongo este plan:\n\n```json\n{body}\n```\n"


def _step(sid: str, tool: str, **args) -> dict:
    return {"id": sid, "server": "workspace", "tool": tool, "args": args}


def mock_responses() -> dict[str, str]:
    """The Mock's answers, keyed by a text each prompt of the demo holds and no other does.

    The Mock answers with the first key, in alphabetical order, that the prompt contains; so
    the key of the failing run ("FAILED (failures=1)") sorts before the passing one ("Ran 3
    tests"), which a failing run's output also holds.
    """
    run_tests = _plan(_step("t", "run", argv=["python3", "-m", "unittest"]))
    return {
        # 1. read both files (a read runs by rule, without a box)
        MESSAGES[0]: _plan(_step("a", "read", path="calc.py"),
                           _step("b", "read", path="test_calc.py")),
        "def test_average_of_three": (
            "calc.py define add y average; average divide la suma entre 2 en lugar de entre "
            "el número de valores. test_calc.py tiene tres pruebas de unittest; la de tres "
            "valores debería fallar."),
        # 2. and 4. run the tests (the run box shows each word)
        "corre las pruebas": run_tests,
        "FAILED (failures=1)": (
            "Falla test_average_of_three: average([1, 2, 3]) da 3.0 y se esperaba 2, porque "
            "divide entre 2. Las otras dos pasan."),
        "Ran 3 tests": "Las tres pruebas pasan.",
        # 3. the fix (the edit box shows the exact diff)
        MESSAGES[2]: _plan(_step("e", "edit", path="calc.py", old_lines=[BUG_LINE],
                                 new_lines=[FIX_LINE])),
        "la persona aprobó su diff": ("Cambié la división entre 2 por la división entre "
                                      "len(numbers)."),
    }


def make(target: Path) -> list[Path]:
    """Write the example folder in `target`; refuse a file or a folder that is not empty."""
    if target.exists():
        if not target.is_dir():
            raise SystemExit(f"error: {target} exists and is not a folder")
        if any(target.iterdir()):
            raise SystemExit(f"error: {target} is not empty; choose a new or empty folder")
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in FILES.items():
        path = target / name
        path.write_bytes(text.encode("utf-8"))
        written.append(path)
    return written


def write_mock_responses(path: Path) -> None:
    if path.exists():
        raise SystemExit(f"error: {path} already exists")
    text = json.dumps(mock_responses(), ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the example folder of the demo.")
    parser.add_argument("target", type=Path, help="a new or empty folder")
    parser.add_argument("--mock-responses", type=Path, metavar="FILE",
                        help="also write the Mock's scripted answers here (offline variant)")
    args = parser.parse_args(argv)
    target = args.target.expanduser().resolve()
    mock = args.mock_responses.expanduser().resolve() if args.mock_responses else None
    if mock is not None and (mock == target or target in mock.parents):
        raise SystemExit("error: write the Mock's answers outside the example folder")
    if mock is not None and mock.exists():
        raise SystemExit(f"error: {mock} already exists")
    for path in make(target):
        print(f"wrote {path}")
    if mock is not None:
        write_mock_responses(mock)
        print(f"wrote {mock}")
    print(f"next: cd {target} && python3 -m unittest   (one test fails: the bug is in average)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
