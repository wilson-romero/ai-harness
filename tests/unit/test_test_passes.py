"""The two pytest passes of `scripts/verify.sh` and of CI cover every test once.

`verify.sh` runs the tests that can share the machine with pytest-xdist and then the rest
one at a time; the CI workflow does the same without Edge, Copilot and EA. A pass that drifts
from the other leaves tests out of both, silently: these checks read the marker expressions
where they are written and compare them.
"""

from __future__ import annotations

import re

import pytest
from _pytest.mark.expression import Expression  # the parser of `-m`; pytest has no public one

from tests.conftest import REPO_ROOT

VERIFY = REPO_ROOT / "scripts" / "verify.sh"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
LOCAL_ONLY = ("edge", "copilot", "ea")  # need this machine's Edge, a Copilot session or EA


def verify_passes(script: str) -> tuple[str, str]:
    """(parallel, serial) marker expressions of verify.sh, with $SHARED expanded."""
    shared = re.search(r'^SHARED="([^"]+)"$', script, re.MULTILINE).group(1)
    found = re.findall(r'^\s*uv run pytest (-n "\$\{VERIFY_WORKERS:-\w+\}" )?-m "([^"]+)"$',
                       script, re.MULTILINE)
    expressions = {bool(workers): expression.replace("$SHARED", shared)
                   for workers, expression in found}
    assert len(found) == 2 == len(expressions), found
    # The two passes and VERIFY_SERIAL=1's single one: a third pass would go unchecked.
    every = re.findall(r"^\s*uv run pytest\b.*$", script, re.MULTILINE)
    assert len(every) == 3 and sum(line.strip() == "uv run pytest" for line in every) == 1, every
    return expressions[True], expressions[False]


def workflow_passes(workflow: str) -> tuple[str, str]:
    """(parallel, serial) marker expressions of the CI workflow's two pytest steps."""
    found = re.findall(r'^\s*run: uv run pytest (-n auto )?-m "([^"]+)"$', workflow,
                       re.MULTILINE)
    expressions = {bool(workers): expression for workers, expression in found}
    assert len(found) == 2 == len(expressions), found
    return expressions[True], expressions[False]


def complementary(parallel: str, serial: str, leave_out: tuple[str, ...] = ()) -> bool:
    """Every combination of markers lands in exactly one pass (or in none, when it carries
    a marker of `leave_out`). The expressions are evaluated by pytest's own `-m` parser."""
    names = ("serial", *LOCAL_ONLY)
    compiled = [Expression.compile(expression) for expression in (parallel, serial)]
    for bits in range(1 << len(names)):
        marks = {name: bool(bits >> n & 1) for n, name in enumerate(names)}
        here = [each.evaluate(lambda name, **_: marks.get(name, False)) for each in compiled]
        wanted = 0 if any(marks[name] for name in leave_out) else 1
        if sum(here) != wanted or (here[0] and marks["serial"]):
            return False
    return True


def test_verify_runs_every_test_in_exactly_one_pass():
    parallel, serial = verify_passes(VERIFY.read_text(encoding="utf-8"))
    assert complementary(parallel, serial), (parallel, serial)


def test_ci_runs_every_test_but_the_local_ones_in_exactly_one_pass():
    parallel, serial = workflow_passes(WORKFLOW.read_text(encoding="utf-8"))
    assert complementary(parallel, serial, leave_out=LOCAL_ONLY), (parallel, serial)


@pytest.mark.parametrize(("parallel", "serial", "leave_out"), [
    ("not serial and not edge", "serial", ()),  # edge tests in neither pass
    ("not edge", "serial or edge", ()),  # serial tests in both, and in the parallel one
    ("not serial", "serial and not edge", LOCAL_ONLY),  # edge tests run in CI
], ids=["a-test-left-out", "serial-in-parallel", "local-ones-in-ci"])
def test_the_check_says_no_to_passes_that_drift(parallel, serial, leave_out):
    assert not complementary(parallel, serial, leave_out)
