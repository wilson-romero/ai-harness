"""The commands the person allowed with "Always allow" (permission-modes, owner decision of
2026-12-09: an allow-list the person builds, like a coding assistant's permission prompts).

One file of the data folder, `permissions.toml`, with one table per work folder, keyed by the
folder's keyed hash (the one its boxes show), so an allowance in one project never holds in
another. Only the person adds to it (the "Always allow" choice of a Run box, which is a
press or a typed code, never text) and only `/permissions forget` takes from it: nothing a
model or a tool returns reaches this file.

A pattern is the command's prefix and ` *`: the program, or the program and its subcommand
for the tools that have them (`pytest *`, `git commit *`, `python -m unittest *`). It is
matched with `*` and `?` on the words joined by single spaces; a trailing ` *` also matches the
prefix alone. A match only removes the box in `auto`; the always-ask checks
(`permission.run_danger`, a program or script the agent wrote) still win.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

from harness.workspace.permission import program_name

FILE_NAME = "permissions.toml"
MAX_PATTERNS = 200
MAX_PATTERN_CHARS = 200
# Tools whose second word is the command that runs (`git commit`, `npm test`, `uv run`).
SUBCOMMANDS = frozenset({"git", "npm", "pnpm", "yarn", "uv", "pip", "cargo", "go", "dotnet",
                         "docker", "kubectl", "gh", "poetry", "bun", "deno"})
# Patterns that run code of the folder (tests, builds, scripts): the box says so in one line.
RUNNERS = frozenset({"pytest", "python", "node", "make", "npm", "pnpm", "yarn", "uv", "cargo",
                     "go", "dotnet", "bun", "deno", "ruby", "perl", "tox", "nox", "jest",
                     "vitest", "mocha", "gradle", "mvn", "rake", "bundle", "php", "pwsh",
                     "bash", "sh", "just", "task", "invoke", "hatch", "pdm", "poetry"})
RUNNER_NOTE = ("this lets the code the model writes (tests, scripts, build files) run "
               "without a box from now on")
_KEY = re.compile(r"[0-9a-f]{16,64}")


def path(data_dir: Path) -> Path:
    return data_dir / FILE_NAME


def suggest(argv: tuple[str, ...] | list[str]) -> str:
    """The pattern "Always allow" offers for this command: its prefix and ` *`."""
    words = [str(word) for word in argv]
    name = program_name(words[0]) if words else ""
    prefix = [words[0]] if words else []
    rest = words[1:]
    if name.startswith("python") and len(rest) >= 2 and rest[0] == "-m":
        prefix += rest[:2]  # python -m unittest
    elif name in SUBCOMMANDS and rest and not rest[0].startswith("-"):
        prefix.append(rest[0])
        if name in ("npm", "pnpm", "yarn", "uv") and rest[0] == "run" and len(rest) > 1:
            prefix.append(rest[1])  # npm run lint, uv run pytest
    return " ".join(prefix) + " *"


def runner_like(pattern: str) -> bool:
    first = pattern.split(" ", 1)[0]
    return program_name(first) in RUNNERS


def matches(pattern: str, argv: tuple[str, ...] | list[str]) -> bool:
    line = " ".join(str(word) for word in argv)
    if fnmatchcase(line, pattern):
        return True
    return pattern.endswith(" *") and line == pattern[:-2]


def _read(data_dir: Path) -> dict[str, list[str]]:
    try:
        raw = path(data_dir).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError:
        return {}  # a broken file allows nothing
    folders = data.get("folders")
    if not isinstance(folders, dict):
        return {}
    kept: dict[str, list[str]] = {}
    for key, table in folders.items():
        allow = table.get("allow") if isinstance(table, dict) else None
        if _KEY.fullmatch(str(key)) and isinstance(allow, list):
            kept[key] = [p for p in allow if isinstance(p, str) and _valid(p)][:MAX_PATTERNS]
    return kept


def _valid(pattern: str) -> bool:
    return (0 < len(pattern) <= MAX_PATTERN_CHARS and pattern.isprintable()
            and pattern.strip() == pattern and not pattern.startswith("*"))


def _write(data_dir: Path, folders: dict[str, list[str]]) -> None:
    lines = ['# ai-harness: the commands you allowed with "Always allow", by work folder',
             "# (its keyed hash). /permissions forget PATTERN|all removes them.", ""]
    for key in sorted(folders):
        if not folders[key]:
            continue
        lines.append(f"[folders.{key}]")
        lines.append("allow = [" + ", ".join(json.dumps(p, ensure_ascii=True)
                                            for p in folders[key]) + "]")
        lines.append("")
    target = path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass  # a file system without modes: the data folder's own rights hold
    os.replace(temporary, target)


def allowed(data_dir: Path, folder_key: str) -> list[str]:
    return list(_read(data_dir).get(folder_key, []))


def match(data_dir: Path, folder_key: str, argv) -> str | None:
    """The first pattern of this folder that matches the command, or None."""
    return next((p for p in allowed(data_dir, folder_key) if matches(p, argv)), None)


def add(data_dir: Path, folder_key: str, pattern: str) -> bool:
    if not _KEY.fullmatch(folder_key) or not _valid(pattern):
        return False
    folders = _read(data_dir)
    patterns = folders.setdefault(folder_key, [])
    if pattern not in patterns and len(patterns) < MAX_PATTERNS:
        patterns.append(pattern)
        _write(data_dir, folders)
    return True


def forget(data_dir: Path, folder_key: str, pattern: str) -> int:
    """Remove one pattern of this folder, or every one (`all`); how many were removed."""
    folders = _read(data_dir)
    patterns = folders.get(folder_key, [])
    if pattern == "all":
        removed, folders[folder_key] = len(patterns), []
    elif pattern in patterns:
        patterns.remove(pattern)
        removed = 1
    else:
        return 0
    _write(data_dir, folders)
    return removed
