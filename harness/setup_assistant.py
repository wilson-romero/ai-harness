"""`ai-harness setup`: a short set of plain questions that writes the settings file, then a
self-check of the second memory that sends nothing to any provider.

`setup --show` prints the effective values and where each comes from; `setup --check` runs
the self-check only. Nothing here asks for or stores a password or a token.
"""

from __future__ import annotations

import os
import re
import socket
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from harness import settings_file, user_settings
from harness.core.errors import HarnessError
from harness.memory.paths import PROJECTS_DIR, validate_project_slug
from harness.memory.remember import MEMORY_DIR

Ask = Callable[[str], str]
Say = Callable[[str], None]

_MACHINE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
DEFAULT_MACHINE = "this-computer"
TRIES = 3


class SetupCancelled(Exception):
    """End of input in the middle of the questions: nothing is written."""


def clean_path(raw: str) -> str:
    """A pasted path: blanks and one pair of quotes off, `~` expanded, trailing slash off."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    if not text:
        return ""
    text = os.path.expanduser(text)
    stripped = text.rstrip("/\\")
    return stripped if stripped and not stripped.endswith(":") else text


def machine_from_host(host: str) -> str:
    """A short machine name from the host name: its first label, lower case, with every
    character outside letters, digits, `.`, `_` and `-` turned into `-`."""
    first = host.strip().split(".")[0].lower()
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", first).strip("-._")[:64].strip("-._")
    return cleaned if cleaned and _MACHINE_RE.fullmatch(cleaned) else DEFAULT_MACHINE


def vault_summary(root: Path) -> str:
    """What the folder holds that the harness uses."""
    projects = list_projects(root)
    has_memory = (root / MEMORY_DIR).is_dir()
    if not (root / PROJECTS_DIR).is_dir() and not has_memory:
        return f"no {PROJECTS_DIR}/ or {MEMORY_DIR}/ yet: it looks like a new, empty vault"
    parts = [f"{PROJECTS_DIR}/ with {len(projects)} project(s)"
             if (root / PROJECTS_DIR).is_dir() else f"no {PROJECTS_DIR}/"]
    parts.append(f"{MEMORY_DIR}/ found" if has_memory else f"no {MEMORY_DIR}/")
    return "looks like a vault: " + ", ".join(parts)


def list_projects(root: Path) -> list[str]:
    folder = root / PROJECTS_DIR
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [name for name in names if not slug_error(name)
            and (folder / name).is_dir() and not (folder / name).is_symlink()]


def slug_error(name: str) -> str:
    """Why `name` cannot be a project folder, or empty when it can."""
    try:
        validate_project_slug(name)
    except HarnessError as exc:
        return str(exc)
    return ""


def _yes(answer: str, default: bool) -> bool:
    text = answer.strip().lower()
    if not text:
        return default
    return text in ("y", "yes", "s", "si", "sí")


@dataclass
class Assistant:
    ask: Ask
    say: Say
    environ: Mapping[str, str]
    host: str = ""

    def _ask(self, prompt: str) -> str:
        try:
            return self.ask(prompt)
        except EOFError:
            raise SetupCancelled from None

    # -- questions ------------------------------------------------------------------------

    def vault(self) -> str:
        for _ in range(TRIES):
            raw = self._ask("Second-memory folder (vault). Paste its path, or press Enter to "
                            "skip memory: ")
            path = clean_path(raw)
            if not path:
                return ""
            root = Path(path)
            if not root.is_absolute():
                self.say("  Use the full path, for example starting with ~ or a drive letter.")
                continue
            if root.is_dir():
                self.say(f"  Found it: {vault_summary(root)}.")
                return str(root)
            if root.exists():
                self.say("  That is a file, not a folder.")
                continue
            if _yes(self._ask(f"  {root} does not exist. Create an empty vault there? [y/N] "),
                    False):
                (root / PROJECTS_DIR).mkdir(parents=True, exist_ok=True)
                self.say(f"  Created {root} with an empty {PROJECTS_DIR}/ folder.")
                return str(root)
        self.say("  No vault set; memory stays off.")
        return ""

    def machine(self) -> str:
        default = machine_from_host(self.host)
        for _ in range(TRIES):
            answer = self._ask(f"Short name for this computer [{default}]: ").strip()
            value = answer or default
            if _MACHINE_RE.fullmatch(value):
                return value
            self.say("  Use 1 to 64 letters, digits, '.', '_' or '-', starting with a letter "
                     "or a digit.")
        return default

    def capture(self) -> str:
        self.say("Each finished turn (your message and the answer) is saved in the vault as a "
                 "new note, without asking.")
        return "on" if _yes(self._ask("Keep that on? [Y/n] "), True) else "off"

    def project(self, root: Path) -> str:
        projects = list_projects(root)
        if projects:
            self.say("Projects in the vault:")
            for number, name in enumerate(projects, start=1):
                self.say(f"  {number}. {name}")
        for _ in range(TRIES):
            answer = self._ask("Default project for new conversations (number, new name, or "
                               "Enter for none): ").strip()
            if not answer:
                return ""
            if answer.isdigit() and 1 <= int(answer) <= len(projects):
                return projects[int(answer) - 1]
            if answer in projects:
                return answer
            problem = slug_error(answer)
            if problem:
                self.say(f"  {problem}")
                continue
            if _yes(self._ask(f"  Create {PROJECTS_DIR}/{answer}/ in the vault? [y/N] "),
                    False):
                (root / PROJECTS_DIR / answer).mkdir(parents=True, exist_ok=True)
                self.say(f"  Created {PROJECTS_DIR}/{answer}/.")
                return answer
        return ""

    # -- the whole run --------------------------------------------------------------------

    def run(self) -> int:
        path = settings_file.settings_path(self.environ)
        try:
            current = settings_file.read_settings(path)
        except settings_file.SettingsFileError as exc:
            self.say(f"The settings file {exc}; it will be replaced.")
            current = {}
        kept = ("permission_mode", "data_dir", "daily_message_limit")  # not asked here
        values = {key: current[key] for key in kept if key in current}
        try:
            vault = self.vault()
            if vault:
                values["vault_root"] = vault
                values["memory_machine"] = self.machine()
                values["memory_capture"] = self.capture()
                project = self.project(Path(vault))
                if project:
                    values["default_project"] = project
            self.say("")
            self.say("Summary:")
            for key in settings_file.KEYS:
                if key in values:
                    self.say(f"  {key} = {values[key]}")
            if not vault:
                self.say("  memory: off")
            if not _yes(self._ask("Save? [Y/n] "), True):
                self.say("Nothing was saved.")
                return 1
        except SetupCancelled:
            self.say("")
            self.say("Stopped; nothing was saved.")
            return 1
        settings_file.write_settings(path, values)
        self.say(f"Saved: {path}")
        self.say('To change it later, run "ai-harness setup" again.')
        if vault:
            self.say("")
            return self_check(self.environ, self.say)
        return 0


# -- show and check ---------------------------------------------------------------------------


def show(environ: Mapping[str, str], say: Say) -> int:
    path = settings_file.settings_path(environ)
    say(f"settings file: {path}" + ("" if path.exists() else " (not created yet)"))
    from_file = settings_file.load(environ, say)
    for key, name in settings_file.KEYS.items():
        env_value = (environ.get(name) or "").strip()
        if env_value:
            value, source = env_value, "env"
        elif (from_file.get(key) or "").strip():
            value, source = from_file[key], "file"
        elif key == "data_dir":
            value = str(user_settings.data_dir(environ, user_settings.home_folder()))
            source = "default"
        elif key == "memory_capture":
            value, source = "on", "default"
        else:
            value, source = "-", "not set"
        say(f"  {name} = {value}  ({source})")
    return 0


def self_check(environ: Mapping[str, str], say: Say) -> int:
    """Resolve the configuration as a conversation does and check the memory. Sends nothing;
    the only write is a temporary file, created and deleted, where captures go."""
    from harness.config import Settings
    from harness.core.errors import DataDirInsideVault, MemoryNotConfigured
    from harness.memory.capture import DAILY_DIR, SESSIONS_DIR
    from harness.memory.config import ensure_data_dir_outside_vault, load_memory_settings
    from harness.memory.paths import resolve_project, walk_vault
    from harness.memory.remember import MACHINE_ENV, RememberRefused, check_machine

    env = dict(environ)
    env.update(settings_file.missing_from_env(env, settings_file.load(env, say)))
    env = user_settings.effective_environ(env, user_settings.home_folder())
    results: list[tuple[bool, str, str]] = []

    def check(ok: bool, what: str, fix: str = "") -> None:
        results.append((ok, what, fix))

    say("Self-check (nothing is sent):")
    try:
        root = load_memory_settings(env).vault_root
        check(True, f"vault readable: {root.name}")
    except MemoryNotConfigured as exc:
        check(False, f"vault: {exc}", 'run "ai-harness setup" and give the vault folder')
        root = None
    if root is not None:
        try:
            ensure_data_dir_outside_vault(Settings.from_env(env).data_dir, root)
            check(True, "data folder is outside the vault")
        except DataDirInsideVault:
            check(False, "data folder is inside the vault",
                  "set HARNESS_DATA_DIR (or data_dir in the file) to a folder outside it")
    try:
        machine = check_machine(env.get(MACHINE_ENV))
        check(True, f"machine name: {machine}")
    except RememberRefused:
        check(False, "machine name missing or invalid", 'run "ai-harness setup"')
    capture_on = (env.get("HARNESS_MEMORY_CAPTURE") or "on").strip() == "on"
    check(True, "capture: " + ("on" if capture_on else "off (your choice)"))
    project = (env.get(settings_file.KEYS["default_project"]) or "").strip()
    target: Path | None = None
    if root is not None:
        target = root / DAILY_DIR
        if project:
            try:
                target = resolve_project(root, project) / SESSIONS_DIR
                check(True, f"default project: {project}")
            except HarnessError:
                check(False, f"default project {project!r} has no folder in the vault, so "
                      "turns are not saved", f"create {PROJECTS_DIR}/{project}/ or run "
                      '"ai-harness setup" and choose another')
                target = None
    if root is not None and target is not None and capture_on:
        check(*_writable(target, root))
    if root is not None:
        walk = walk_vault(root)
        notes = sum(1 for item in walk.files if item.relative.endswith(".md"))
        check(True, f"search runs: {notes} note(s) found")
    failed = 0
    for ok, what, fix in results:
        say(f"  {'PASS' if ok else 'FAIL'}  {what}")
        if not ok:
            failed += 1
            say(f"        fix: {fix}")
    say("All checks passed." if not failed else f"{failed} check(s) failed.")
    return 0 if not failed else 1


def _writable(target: Path, root: Path) -> tuple[bool, str, str]:
    """The capture folder, or its nearest existing parent inside the vault, takes a new file:
    one temporary file is created there and deleted at once."""
    folder = target
    while not folder.is_dir() and folder != root:
        folder = folder.parent
    try:
        handle, name = tempfile.mkstemp(prefix=".ai-harness-check-", dir=folder)
        os.close(handle)
        os.unlink(name)
    except OSError:
        return False, f"cannot write in {folder.relative_to(root).as_posix() or '.'}", \
            "check the folder's permissions"
    return True, "capture folder is writable", ""


def run_setup(*, show_only: bool, check_only: bool, environ: Mapping[str, str],
              ask: Ask = input, say: Say = print) -> int:
    if show_only:
        return show(environ, say)
    if check_only:
        return self_check(environ, say)
    return Assistant(ask=ask, say=say, environ=environ, host=socket.gethostname()).run()
