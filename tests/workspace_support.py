"""Shared helpers of the workspace-tools tests: the synthetic folder and an accepted root."""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

from harness.workspace.paths import Root
from harness.workspace.root import check_root

BUILD = Path(__file__).resolve().parent / "fixtures" / "workspace" / "build.py"
# The home folder of this process, as `check_root` reads it from the environment it is given
# (windows-parity-5, G): a test that hands it no environment of its own hands it this one.
HOME_ENVIRON = {name: os.environ[name] for name in ("HOME", "USERPROFILE", "HOMEDRIVE",
                                                     "HOMEPATH") if name in os.environ}
# What a program lookup needs from the platform besides PATH (Windows run 14, A): on Windows
# the extensions a bare name may take (`python` is the file `python.exe`), absent elsewhere.
LOOKUP_NAMES = ("PATHEXT",)


def lookup_environ(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The names of `LOOKUP_NAMES` that `environ` (this process's by default) holds."""
    environ = os.environ if environ is None else environ
    return {name: environ[name] for name in LOOKUP_NAMES if name in environ}


LOOKUP_ENVIRON = lookup_environ()


def run_environ(path: str, *, process: Mapping[str, str] | None = None,
                **extra: str) -> dict[str, str]:
    """A synthetic start environment for `/run`: the PATH given, what the lookup needs from
    `process` (this process's environment by default: `LOOKUP_ENVIRON`) and `extra`. A test
    that asserts exactly which names reach the command names `LOOKUP_ENVIRON` itself."""
    lookup = LOOKUP_ENVIRON if process is None else lookup_environ(process)
    return {"PATH": path, **lookup, **extra}


def load_builder():
    spec = importlib.util.spec_from_file_location("workspace_fixture_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclasses look their module up while building
    spec.loader.exec_module(module)
    return module


builder = load_builder()


@pytest.fixture
def built(tmp_path: Path):
    return builder.build(tmp_path / "base")


@pytest.fixture
def root(built, tmp_path: Path) -> Root:
    return check_root(str(built.root), data_dir=tmp_path / "data", environ=HOME_ENVIRON)
