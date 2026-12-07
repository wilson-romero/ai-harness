"""The built wheel, installed in a fresh environment, runs as `ai-harness` from another folder
with the Mock provider (change installable-command, D1-D2). Offline: the wheel is built by uv's
own backend from this tree, the locked dependencies come from uv's cache, and nothing is
downloaded. If uv or its cache cannot do that here, the test is skipped and says why."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tests.conftest import HARNESS_VARS, REPO_ROOT, query

pytestmark = pytest.mark.serial  # builds and installs: minutes of CPU on a shared runner


def _uv() -> str:
    found = shutil.which("uv")
    if found is None:
        pytest.skip("uv is not on PATH: the wheel cannot be built here")
    return found


def _uv_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in HARNESS_VARS and k not in ("UV_LOCKED", "UV_FROZEN", "VIRTUAL_ENV")}
    env["UV_OFFLINE"] = "1"
    return env


def _run(args: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=600, **kwargs)


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> dict[str, Path]:
    uv = _uv()
    base = tmp_path_factory.mktemp("wheel")
    dist, venv = base / "dist", base / "venv"
    built = _run([uv, "build", "--wheel", "--offline", "--no-create-gitignore", "-o", str(dist)],
                 cwd=REPO_ROOT, env=_uv_env())
    assert built.returncode == 0, built.stderr
    wheel = next(dist.glob("ai_harness-*.whl"))
    synced = _run([uv, "sync", "--frozen", "--no-dev", "--no-install-project", "--offline",
                   "--python", sys.executable, "-q"],
                  cwd=REPO_ROOT, env={**_uv_env(), "UV_PROJECT_ENVIRONMENT": str(venv)})
    if synced.returncode != 0:
        pytest.skip(f"the locked dependencies are not all in uv's cache (offline): "
                    f"{synced.stderr.strip().splitlines()[-1:]}")
    scripts = venv / ("Scripts" if (venv / "Scripts").is_dir() else "bin")
    python = next(p for p in (scripts / "python.exe", scripts / "python") if p.exists())
    before = {p.name for p in scripts.iterdir()}
    added = _run([uv, "pip", "install", "--offline", "--no-deps", "-q", "--python", str(python),
                  str(wheel)], env=_uv_env())
    assert added.returncode == 0, added.stderr
    after = {p.name for p in scripts.iterdir()}
    return {"wheel": wheel, "venv": venv, "python": python, "scripts": scripts,
            "added": Path(",".join(sorted(after - before))), "base": base}


def _tree_files() -> set[str]:
    """Every file the product needs: everything under harness/ but bytecode."""
    found = set()
    for path in (REPO_ROOT / "harness").rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            found.add(path.relative_to(REPO_ROOT).as_posix())
    return found


def test_the_wheel_holds_every_file_of_the_package_and_nothing_else(installed):
    with zipfile.ZipFile(installed["wheel"]) as archive:
        names = {n for n in archive.namelist() if not n.endswith("/")}
        entry_points = archive.read(next(n for n in names if n.endswith("entry_points.txt")))
    package = {n for n in names if not n.split("/")[0].endswith(".dist-info")}
    assert package == _tree_files()
    assert all(n.startswith("harness/") for n in package)  # no tests, scripts, .env, data
    data = {n for n in package if not n.endswith(".py")}
    assert {"harness/skills/bundled/hls-review/SKILL.md",
            "harness/skills/bundled/architecture-memory/workflow.json",
            "harness/storage/migrations/001_initial.sql"} <= data
    assert len([n for n in data if n.endswith(".sql")]) == len(
        list((REPO_ROOT / "harness" / "storage" / "migrations").glob("*.sql")))
    assert entry_points.decode("utf-8").split() == ["[console_scripts]", "ai-harness", "=",
                                                    "harness.cli:run"]


def test_installing_adds_exactly_one_command(installed):
    assert str(installed["added"]) in ("ai-harness", "ai-harness.exe")


def _command(installed, *args: str, cwd: Path, data: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in HARNESS_VARS}
    env.update(HARNESS_DATA_DIR=str(data), PYTHONUTF8="1")
    program = installed["scripts"] / str(installed["added"])
    return _run([str(program), *args], cwd=cwd, env=env)


def test_the_installed_command_runs_from_another_folder_with_the_mock(installed, tmp_path):
    elsewhere, data = tmp_path / "elsewhere", tmp_path / "data"
    elsewhere.mkdir()
    version = _command(installed, "--version", cwd=elsewhere, data=data)
    assert version.returncode == 0 and version.stdout.startswith("ai-harness ")
    created = _command(installed, "session", "create", "demo", cwd=elsewhere, data=data)
    assert created.returncode == 0, created.stderr
    session = created.stdout.strip()
    asked = _command(installed, "ask", session, "hola", cwd=elsewhere, data=data)
    assert asked.returncode == 0, asked.stderr
    assert asked.stdout.strip()
    assert query(data, "SELECT status FROM requests") == [("completed",)]
    skills = _command(installed, "skill", "list", cwd=elsewhere, data=data)
    assert skills.returncode == 0, skills.stderr
    assert [line.split("\t")[0] for line in skills.stdout.splitlines()] == [
        "architecture-memory", "hls-review"]
    where = _run([str(installed["python"]), "-c", "import harness; print(harness.__file__)"],
                 cwd=elsewhere)
    assert Path(where.stdout.strip()).resolve().is_relative_to(installed["venv"].resolve())
    assert sorted(p.name for p in elsewhere.iterdir()) == []  # nothing written where it ran


def test_the_installed_command_has_the_first_time_login(installed, tmp_path):
    """`ai-harness login` signs in from the wheel, and the provider's built-in values are in it:
    the probe is in the package, and it imports nothing from scripts/."""
    code = ("import sys, harness.probe.first_time as f, harness.providers.copilot_defaults as d; "
            "print(callable(f.first_time_login), d.DEFAULT_STABILITY_MS, "
            "any(m.startswith('scripts') for m in sys.modules))")
    found = _run([str(installed["python"]), "-I", "-c", code], cwd=tmp_path)
    assert found.returncode == 0, found.stderr
    assert found.stdout.split() == ["True", "10000", "False"]


def test_building_changes_nothing_in_the_tree(installed):
    status = _run(["git", "status", "--porcelain", "--ignored=no"], cwd=REPO_ROOT)
    assert "dist/" not in status.stdout and ".gitignore" not in status.stdout
