"""The per-user settings file, `settings.toml`, written by `ai-harness setup`.

It lives in the user configuration folder of `platformdirs` (app `ai-harness`), or in
`HARNESS_CONFIG_DIR` when that variable holds an absolute path (tests use it, so they never
touch the real folder). Each key fills one environment variable, and only when that variable
is unset or blank: an environment variable always wins. A file that cannot be read or parsed
is reported in one warning line and ignored. It never holds a password or a token.
"""

from __future__ import annotations

import contextlib
import json
import tomllib
from collections.abc import Callable, Iterator, Mapping, MutableMapping
from pathlib import Path

from harness.storage.private import private_dir, private_file

APP = "ai-harness"
FILE_NAME = "settings.toml"
CONFIG_DIR_ENV = "HARNESS_CONFIG_DIR"

# key in the file -> environment variable it fills
KEYS: dict[str, str] = {
    "vault_root": "HARNESS_VAULT_ROOT",
    "memory_machine": "HARNESS_MEMORY_MACHINE",
    "memory_capture": "HARNESS_MEMORY_CAPTURE",
    "default_project": "HARNESS_PROJECT",
    "permission_mode": "HARNESS_PERMISSION_MODE",
    "data_dir": "HARNESS_DATA_DIR",
    "daily_message_limit": "HARNESS_DAILY_MESSAGE_LIMIT",  # usage-stats: the known quota
}


class SettingsFileError(Exception):
    """The file exists but cannot be used; the message is one short line."""


def config_dir(environ: Mapping[str, str]) -> Path:
    raw = (environ.get(CONFIG_DIR_ENV) or "").strip()
    if raw and Path(raw).is_absolute():
        return Path(raw)
    from platformdirs import user_config_dir

    return Path(user_config_dir(APP, appauthor=False))


def settings_path(environ: Mapping[str, str]) -> Path:
    return config_dir(environ) / FILE_NAME


def read_settings(path: Path) -> dict[str, str]:
    """The known keys of the file ({} when there is no file). Raises SettingsFileError."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise SettingsFileError(f"cannot be read ({exc.strerror or exc})") from None
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise SettingsFileError(f"is not valid TOML ({exc})") from None
    values: dict[str, str] = {}
    for key in KEYS:
        if key not in data:
            continue
        value = data[key]
        if key == "daily_message_limit" and isinstance(value, int) \
                and not isinstance(value, bool):
            value = str(value)  # a number may be written without quotes
        if not isinstance(value, str):
            raise SettingsFileError(f"key {key} must be a text in quotes")
        values[key] = value
    return values


def load(environ: Mapping[str, str],
         warn: Callable[[str], None] | None = None) -> dict[str, str]:
    """The file's values, or {} with one warning when it cannot be used."""
    path = settings_path(environ)
    try:
        return read_settings(path)
    except SettingsFileError as exc:
        if warn is not None:
            warn(f"warning: settings file {path} {exc}; continuing without it")
        return {}


def missing_from_env(environ: Mapping[str, str], values: Mapping[str, str]) -> dict[str, str]:
    """The variables the file fills: those unset or blank in `environ`."""
    filled: dict[str, str] = {}
    for key, value in values.items():
        name = KEYS[key]
        if not (environ.get(name) or "").strip() and value.strip():
            filled[name] = value
    return filled


@contextlib.contextmanager
def applied(environ: MutableMapping[str, str],
            warn: Callable[[str], None] | None = None) -> Iterator[dict[str, str]]:
    """Fill the unset variables from the file for the time of one command, then put the
    environment back (an in-process caller keeps its own). Yields what was filled."""
    filled = missing_from_env(environ, load(environ, warn))
    previous = {name: environ.get(name) for name in filled}
    environ.update(filled)
    try:
        yield filled
    finally:
        for name, value in previous.items():
            if value is None:
                environ.pop(name, None)
            else:
                environ[name] = value


def write_settings(path: Path, values: Mapping[str, str]) -> None:
    """Write the known keys, owner-only where the system has permission bits."""
    private_dir(path.parent)
    private_file(path)
    lines = ["# ai-harness settings, written by `ai-harness setup`.",
             "# An environment variable with the same meaning always wins over this file.", ""]
    for key in KEYS:
        if values.get(key):
            # A JSON string is a valid TOML basic string.
            lines.append(f"{key} = {json.dumps(values[key], ensure_ascii=False)}")
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
