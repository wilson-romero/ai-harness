"""Permission modes: how much of the agent's work in the work folder asks a box.

Chosen only by the person (`/permissions`, or `HARNESS_PERMISSION_MODE` at start), per
conversation process, never stored, never changed by anything a model or a tool returns:

- `ask` (the default): every file change and every command asks in its own box.
- `edits`: the model's file changes inside the work folder (`workspace.write`/`edit`) are
  written without a box; its commands (`workspace.run`) still ask.
- `auto`: its changes and its commands inside the work folder run without a box, except the
  commands `run_danger` names, which still ask.

What still asks in every mode: `/undo`, `/remember`, `/run` and `!` typed by the person (they
are not the model's), anything outside the work folder (refused before any box, as before),
the writes of an MCP server (refused, as before), and the first send of results to a provider
outside this machine.

`run_danger` is a convenience, not a control: a command runs with the person's account and no
sandbox, and a program can do anything its words do not show (a script the model wrote, a
test runner, a build file). Pure functions: no disk, no process, no clock.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from pathlib import PurePosixPath, PureWindowsPath

from harness.core.errors import UsageError

ASK = "ask"
EDITS = "edits"
AUTO = "auto"
MODES: tuple[str, ...] = (ASK, EDITS, AUTO)
ENV = "HARNESS_PERMISSION_MODE"

SAID = {
    ASK: "every file change and every command of the agent asks in its own box",
    EDITS: ("the agent's file changes inside the work folder are written without a box (each "
            "one is still shown as a line with its size); its commands still ask"),
    AUTO: ("the agent's file changes inside the work folder are written without a box, and "
           "its commands run without one only when they are on the read-only list or match a "
           "command you allowed with Always allow, and no always-ask check fires"),
}
# Said whenever a mode other than `ask` is set or shown (requirement 3: honest).
NOT_A_CONTROL = ("this is a convenience, not a control: commands run with your account and no "
                 "sandbox, and the list of dangerous commands is best-effort; /permissions ask "
                 "puts every box back")
# The words a write outcome carries when no box was shown (`write_flow`, `loop.write_state`).
UNASKED = "written without a box (permission mode {mode})"


def parse(raw: str) -> str:
    """A mode typed by the person: exactly one of MODES."""
    if raw in MODES:
        return raw
    shown = raw if raw.isascii() and raw.isprintable() and len(raw) <= 20 else "that"
    raise UsageError(f"unknown permission mode {shown!r}; use {', '.join(MODES)}")


def from_environ(environ: Mapping[str, str]) -> str:
    """`HARNESS_PERMISSION_MODE`: unset or blank, `ask`; else one of MODES, or refused."""
    raw = (environ.get(ENV) or "").strip()
    if not raw:
        return ASK
    try:
        return parse(raw)
    except UsageError:
        raise UsageError(f"{ENV} must be one of {', '.join(MODES)}") from None


def writes_unasked(mode: str) -> bool:
    return mode in (EDITS, AUTO)


def runs_unasked(mode: str) -> bool:
    return mode == AUTO


def long_tasks(mode: str) -> bool:
    """Whether the loop's bounds rise for multi-step tasks (`loop.loop_settings`)."""
    return mode in (EDITS, AUTO)


# -- the dangerous commands (auto mode) ---------------------------------------------------------

# Programs that delete, move, change rights, end processes, touch the system or reach the
# network; also as any word of the command (`uv run rm x`, `xargs rm`).
DELETING = frozenset({
    "rm", "rmdir", "del", "erase", "rd", "remove-item", "ri", "unlink", "shred", "srm",
    "trash", "truncate", "clear-content", "mv", "move", "move-item", "mi", "ren", "rename",
    "rename-item"})
SYSTEM = frozenset({
    "shutdown", "reboot", "halt", "poweroff", "stop-computer", "restart-computer", "format",
    "format-volume", "diskpart", "fdisk", "parted", "dd", "sudo", "su", "doas", "runas",
    "chown", "chgrp", "icacls", "takeown", "cacls", "kill", "killall", "pkill", "taskkill",
    "stop-process", "crontab", "schtasks", "launchctl", "systemctl", "service", "reg",
    "setx", "set-itemproperty", "mount", "umount", "diskutil", "chflags", "attrib"})
NETWORK = frozenset({
    "curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm", "start-bitstransfer",
    "bitsadmin", "certutil", "nc", "ncat", "netcat", "telnet", "ftp", "tftp", "sftp", "scp",
    "ssh", "rsync", "http", "https", "xh", "aria2c", "socat", "gh", "twine", "npx", "pnpx",
    "uvx", "pipx", "bunx", "send-mailmessage", "mail", "sendmail"})
# Programs that run other programs or code from a string: what they run is not in argv.
WRAPPERS = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh", "cmd", "powershell", "pwsh",
    "env", "xargs", "nohup", "nice", "timeout", "time", "watch", "start", "start-process",
    "invoke-expression", "iex", "invoke-command", "osascript", "wscript", "cscript",
    "mshta", "rundll32", "regsvr32", "open", "xdg-open", "explorer"})
INTERPRETERS = frozenset({"python", "python3", "py", "node", "deno", "bun", "ruby", "perl",
                          "php", "lua", "r", "rscript", "julia"})
INLINE_FLAGS = frozenset({"-c", "-e", "--eval", "-p", "--print", "-r", "--command",
                          "-command", "-encodedcommand", "-enc", "/c", "/k", "-x"})
PACKAGE_MANAGERS = frozenset({"pip", "pip3", "npm", "pnpm", "yarn", "uv", "poetry", "pdm",
                              "conda", "mamba", "cargo", "gem", "bundle", "go", "dotnet",
                              "nuget", "brew", "apt", "apt-get", "dnf", "yum", "pacman",
                              "choco", "winget", "scoop", "composer", "mvn", "gradle"})
PACKAGE_VERBS = frozenset({"install", "i", "add", "ci", "remove", "rm", "uninstall", "un",
                           "update", "upgrade", "up", "sync", "publish", "upload", "push",
                           "login", "logout", "adduser", "owner", "unpublish", "deprecate",
                           "link", "global", "exec", "dlx", "x", "self", "get", "download",
                           "tool", "yank", "release", "deploy"})
# The git subcommands that only look or add to history in the folder; any other asks.
GIT_SAFE = frozenset({"status", "diff", "log", "show", "add", "commit", "blame", "grep",
                      "ls-files", "rev-parse", "describe", "shortlog", "whatchanged",
                      "init", "version", "help"})
GIT_RISKY_WORDS = frozenset({"--hard", "--force", "-f", "-d", "-D", "--delete", "--amend",
                             "--exec", "--upload-pack", "--receive-pack"})
FIND_RISKY = frozenset({"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fls"})
_SUFFIXES = (".exe", ".cmd", ".bat", ".com", ".ps1", ".sh")
_VERSION = re.compile(r"(?<=[a-z])[0-9][0-9.]*$")  # python3.12 -> python, pip3 -> pip
_ENV_REF = re.compile(r"\$[A-Za-z_{(]|%[A-Za-z_]+%|\$env:", re.IGNORECASE)


def program_name(word: str) -> str:
    """The bare name of a program as both platforms would write it, lower case, without the
    folder, the trailing dots and spaces Windows ignores, a Windows extension or a version
    number (`C:\\bin\\RM.EXE.` is `rm`)."""
    name = re.split(r"[\\/]", word)[-1].casefold().rstrip(". ")
    for suffix in _SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    base = _VERSION.sub("", name)
    return base or name


def _absolute(value: str) -> bool:
    return bool(PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
                or PureWindowsPath(value).drive or value.startswith("\\"))


def _escapes(value: str, cwd_relative: str) -> bool:
    """A relative path with `..` that leaves the work folder from the working directory
    (`cwd_relative`, relative to the folder, `.` at its top). No disk: by its words only."""
    parts = re.split(r"[\\/]+", value)
    if ".." not in parts:
        return False
    base = cwd_relative.replace("\\", "/") if cwd_relative not in ("", ".") else ""
    joined = posixpath.normpath(posixpath.join("/folder", base, "/".join(parts)))
    return not (joined == "/folder" or joined.startswith("/folder/"))


def _path_values(word: str) -> list[str]:
    values = [word]
    if "=" in word:
        values.append(word.split("=", 1)[1])
    if word.startswith("@"):
        values.append(word[1:])
    if word.startswith("-") and len(word) > 2 and not word.startswith("--"):
        values.append(word[2:])  # -I/usr/x, -o/tmp/x
    return [value for value in values if value]


def run_danger(argv: tuple[str, ...] | list[str], *, cwd_relative: str = ".",
               real: str | None = None) -> str | None:
    """Why a command of the model asks its box in `auto` mode even when the read-only list or
    a pattern the person allowed would let it run (the always-ask layer), in the harness's
    words; None when nothing here asks. `real`: the name of the file the program resolves to
    (`run.Program.real`), judged like the word typed (an alias of `rm` is `rm`). Conservative
    and by the words only: when in doubt, it asks. Never a control (see the module
    docstring)."""
    words = [word for word in argv if isinstance(word, str)]
    if not words:
        return "an empty command"
    if not _PLAIN_NAME.fullmatch(words[0]) or (real is not None
                                               and not _PLAIN_NAME.fullmatch(real)):
        return "the program's name has an unusual character"
    program = program_name(words[0])
    names = [program_name(word) for word in words]
    if real is not None:
        names.append(program_name(real))
    lowered = [word.casefold() for word in words]
    for word, value in zip(words, lowered, strict=True):
        if "://" in value:
            return "a word is a URL (the network)"
        if value.startswith("~") or _ENV_REF.search(word):
            return "a word names the home folder or an environment variable"
        for path in _path_values(word):
            if _absolute(path):
                return "a word is an absolute path"
            if _escapes(path, cwd_relative):
                return "a word is a path that leaves the work folder"
    for name in names:
        if name in DELETING:
            return f"it deletes, moves or renames ({name})"
        if name in SYSTEM or name.startswith("mkfs"):
            return f"it changes the system, rights or processes ({name})"
        if name in NETWORK:
            return f"it reaches the network or runs a downloaded package ({name})"
        if name in WRAPPERS:
            return f"it runs another program or a command string ({name})"
    if any(w == "--recursive" or (w.startswith("-") and not w.startswith("--") and "r" in w)
           for w in lowered[1:]) and program in ("chmod", "chattr", "setfacl"):
        return f"it changes rights recursively ({program} -R)"
    interpreter = program in INTERPRETERS or any(
        name in INTERPRETERS for name in names[len(words):])
    if interpreter:
        why = _inline(lowered[1:])
        if why is not None:
            return f"{why} ({program})"
    if program in ("find", "fd") and any(w in FIND_RISKY or w in ("-x", "--exec", "-X",
                                                                    "--exec-batch")
                                         for w in words[1:]):
        return "find with an action that deletes or runs"
    if program == "git":
        return _git_danger(lowered[1:])
    if program in PACKAGE_MANAGERS or (program in INTERPRETERS and "-m" in lowered[1:]
                                       and any(n in PACKAGE_MANAGERS for n in names[2:])):
        verb = next((w for w in lowered[1:] if not w.startswith("-")), "")
        if program in INTERPRETERS:  # python -m pip install
            after = lowered[lowered.index("-m") + 2:] if "-m" in lowered else []
            verb = next((w for w in after if not w.startswith("-")), "")
        if verb in PACKAGE_VERBS or any(w in PACKAGE_VERBS for w in lowered[1:3]):
            return f"it installs, removes or publishes packages ({program} {verb})"
        if program == "uv" and verb == "pip":
            return "it installs, removes or publishes packages (uv pip)"
    return None


# What a program's name may hold without asking: letters, digits, `._+-`, separators, a drive.
_PLAIN_NAME = re.compile(r"[A-Za-z0-9._+\-/\\: ]+")
# Inline code, also attached (`-cimport os`, `--eval=x`, `-pe`): any option of an interpreter
# that starts so asks.
INLINE_STARTS = ("-c", "-e", "-p", "-r", "-x", "--eval", "--print", "--command", "--exec",
                 "-command", "-enc", "/c", "/k")
# The modules `python -m` may run without the always-ask layer stopping it (a pattern or the
# read-only list must still let it run); any other module asks (`-m pip`, `-m http.server`).
SAFE_MODULES = frozenset({"pytest", "unittest", "doctest", "mypy", "ruff", "black", "isort",
                          "flake8", "pylint", "pyflakes", "pycodestyle", "coverage",
                          "compileall", "py_compile", "json.tool", "timeit", "tabnanny"})


def _inline(options: list[str]) -> str | None:
    for position, word in enumerate(options):
        if word.startswith("-m") and not word.startswith("--"):
            module = word[2:] or (options[position + 1] if position + 1 < len(options) else "")
            if module not in SAFE_MODULES:
                return f"it runs the module {module or '?'}"
            return None  # what follows the module is its own arguments
        if not word.startswith(("-", "/")):
            return None  # the script: what follows is its own arguments
        if word.startswith(INLINE_STARTS):
            return "it runs code given in its words"
    return None


def _git_danger(rest: list[str]) -> str | None:
    if any(word.startswith(("--output", "-o")) for word in rest):
        return "git writing its output to a file"
    if not rest or rest[0].startswith("-"):
        return "git with options before its subcommand"
    sub = rest[0]
    if sub not in GIT_SAFE:
        return f"git {sub} (only status, diff, log, show, add, commit and other looks run " \
               "without a box)"
    if any(word in GIT_RISKY_WORDS for word in rest[1:]):
        return f"git {sub} with a forcing or deleting option"
    if "--" in rest[1:] and sub not in ("diff", "log", "show", "blame", "add", "grep"):
        return f"git {sub} with paths after --"
    return None


# -- the read-only list (auto mode) ---------------------------------------------------------------

# Programs that only look: they run without a box in `auto` unless the always-ask layer stops
# them. Small and exact on purpose; anything else needs a pattern the person allowed.
READ_ONLY = frozenset({"ls", "dir", "pwd", "cat", "type", "head", "tail", "wc", "sort", "uniq",
                       "cut", "diff", "cmp", "file", "stat", "tree", "which", "where", "echo",
                       "date", "whoami", "hostname", "uname", "grep", "rg", "findstr"})
READ_ONLY_GIT = frozenset({"status", "diff", "log", "show", "blame", "ls-files", "rev-parse",
                           "describe", "shortlog"})
VERSION_ONLY = frozenset({"python", "node", "uv", "pip"})
SORT_WRITES = ("-o", "--output")  # `sort -o FILE` writes


def read_only(argv: tuple[str, ...] | list[str], *, real: str | None = None) -> bool:
    """Whether a command is on the built-in read-only list: its program (and the name of the
    file it resolves to, when given) one of READ_ONLY with no writing option; `find`/`fd`
    with no action; a looking `git` subcommand with no option before it and no output file;
    or a version or listing of python, node, uv or pip."""
    words = [str(word) for word in argv]
    if not words:
        return False
    program = program_name(words[0])
    if real is not None and program_name(real) != program:
        return False  # a name that resolves to another program is judged by neither
    rest = [word.casefold() for word in words[1:]]
    if program in READ_ONLY:
        return not (program == "sort" and any(w.startswith(SORT_WRITES) for w in rest))
    if program in ("find", "fd"):
        return not any(w in FIND_RISKY or w in ("-x", "--exec", "-X", "--exec-batch")
                       or w.startswith("-fprint") for w in words[1:])
    if program == "git":
        if not rest or rest[0].startswith("-") or any(
                w.startswith(("--output", "-o")) for w in rest):
            return False
        sub = rest[0]
        return (sub in READ_ONLY_GIT
                or (sub == "branch" and rest[1:] == ["--list"])
                or (sub == "remote" and rest[1:] == ["-v"]))
    if program in VERSION_ONLY:
        if words[1:] == ["--version"] or (program == "python" and words[1:] == ["-V"]):
            return True
        return program == "pip" and bool(rest) and rest[0] in ("list", "show")
    return False
