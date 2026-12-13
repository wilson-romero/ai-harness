"""setup-assistant: the per-user settings file, `ai-harness setup`, `--show` and `--check`.

Every test uses the folder conftest gives HARNESS_CONFIG_DIR, or a temp one: never the real
user configuration folder.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from harness import settings_file
from harness.cli import main
from harness.setup_assistant import Assistant, clean_path, machine_from_host


def _config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "config"
    monkeypatch.setenv(settings_file.CONFIG_DIR_ENV, str(folder))
    return folder / settings_file.FILE_NAME


def _setup(answers: list[str], host: str = "USER-Laptop.local") -> tuple[int, list[str]]:
    said: list[str] = []
    queue = list(answers)

    def ask(prompt: str) -> str:
        said.append(prompt)
        if not queue:
            raise EOFError
        return queue.pop(0)

    code = Assistant(ask=ask, say=said.append, environ=os.environ, host=host).run()
    return code, said


# -- the file ---------------------------------------------------------------------------------


def test_file_fills_unset_variables_and_the_environment_wins(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    settings_file.write_settings(path, {"vault_root": str(tmp_path / "v"),
                                        "memory_machine": "from-file",
                                        "permission_mode": "ask"})
    monkeypatch.setenv("HARNESS_MEMORY_MACHINE", "from-env")
    environ = dict(os.environ)
    with settings_file.applied(environ) as filled:
        assert environ["HARNESS_VAULT_ROOT"] == str(tmp_path / "v")
        assert environ["HARNESS_MEMORY_MACHINE"] == "from-env"
        assert environ["HARNESS_PERMISSION_MODE"] == "ask"
        assert "HARNESS_MEMORY_MACHINE" not in filled
    assert "HARNESS_VAULT_ROOT" not in environ  # put back after the command


def test_a_blank_variable_is_filled_from_the_file(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    settings_file.write_settings(path, {"memory_machine": "from-file"})
    environ = {**os.environ, "HARNESS_MEMORY_MACHINE": "  "}
    assert settings_file.missing_from_env(environ, settings_file.load(environ)) == {
        "HARNESS_MEMORY_MACHINE": "from-file"}


@pytest.mark.parametrize("content", [b"vault_root = \n", b"vault_root = 3\n", b"\xff\xfe"])
def test_a_broken_file_warns_once_and_the_command_goes_on(tmp_path, monkeypatch, capsys,
                                                         content):
    path = _config(tmp_path, monkeypatch)
    path.parent.mkdir()
    path.write_bytes(content)
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    assert main(["session", "list"]) == 0
    err = capsys.readouterr().err
    assert err.count("warning: settings file") == 1
    assert "continuing without it" in err


def test_the_file_is_private_where_the_system_has_permission_bits(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    settings_file.write_settings(path, {"vault_root": 'D:\\notes\\"vault"'})
    assert settings_file.read_settings(path) == {"vault_root": 'D:\\notes\\"vault"'}
    if hasattr(os, "chmod") and os.stat(path).st_mode & 0o077 == 0:
        assert os.stat(path).st_mode & 0o777 == 0o600


# -- the questions ----------------------------------------------------------------------------


def test_setup_writes_the_file_from_a_quoted_path_with_a_trailing_slash(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    vault = tmp_path / "vault"
    (vault / "projects" / "alpha").mkdir(parents=True)
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    code, said = _setup([f'"{vault}{os.sep}"', "", "n", "1", ""])
    assert code == 0
    assert settings_file.read_settings(path) == {
        "vault_root": str(vault), "memory_machine": "user-laptop", "memory_capture": "off",
        "default_project": "alpha"}
    assert any("looks like a vault: projects/ with 1 project(s)" in line for line in said)
    assert f"Saved: {path}" in said
    assert "All checks passed." in said


def test_setup_expands_the_home_folder(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "notes").mkdir()
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    code, _ = _setup(["~/notes", "pc-1", "", "", ""])
    assert code == 0
    assert settings_file.read_settings(path)["vault_root"] == str(tmp_path / "notes")
    assert settings_file.read_settings(path)["memory_machine"] == "pc-1"


def test_setup_creates_a_missing_vault_and_a_new_project(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    vault = tmp_path / "new-vault"
    monkeypatch.setenv("HARNESS_DATA_DIR", str(tmp_path / "data"))
    code, _ = _setup([str(vault), "y", "", "", "work", "y", ""])
    assert code == 0
    assert (vault / "projects" / "work").is_dir()
    assert settings_file.read_settings(path)["default_project"] == "work"


def test_setup_refuses_a_missing_path_without_yes(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    code, said = _setup([str(tmp_path / "nowhere"), "", "", "", ""])
    assert not (tmp_path / "nowhere").exists()
    assert code == 0
    assert settings_file.read_settings(path) == {}
    assert "  memory: off" in said


def test_setup_skip_writes_no_vault_and_keeps_other_keys(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    settings_file.write_settings(path, {"vault_root": "/old", "permission_mode": "ask",
                                        "daily_message_limit": "60"})  # usage-stats
    code, _ = _setup(["", ""])
    assert code == 0
    assert settings_file.read_settings(path) == {"permission_mode": "ask",
                                                 "daily_message_limit": "60"}


def test_end_of_input_saves_nothing(tmp_path, monkeypatch):
    path = _config(tmp_path, monkeypatch)
    code, said = _setup([])
    assert code == 1
    assert not path.exists()
    assert "Stopped; nothing was saved." in said


@pytest.mark.parametrize(("raw", "expected"), [
    ("  'C:\\Vault\\'  ", "C:\\Vault"),
    ('"/a/b/"', "/a/b"),
    ("", ""),
    ('""', ""),
])
def test_clean_path(raw, expected):
    assert clean_path(raw) == expected


@pytest.mark.parametrize(("host", "expected"), [
    ("USER-Laptop.local", "user-laptop"),
    ("Mi Equipo (2)", "mi-equipo-2"),
    ("--x--", "x"),
    ("", "this-computer"),
    ("ñññ", "this-computer"),
    ("a" * 80, "a" * 64),
])
def test_machine_name_from_the_host_name(host, expected):
    assert machine_from_host(host) == expected


# -- --show and --check -----------------------------------------------------------------------


def test_show_says_where_each_value_comes_from(tmp_path, monkeypatch, capsys):
    path = _config(tmp_path, monkeypatch)
    settings_file.write_settings(path, {"vault_root": "/v", "memory_machine": "m1"})
    monkeypatch.setenv("HARNESS_MEMORY_MACHINE", "m2")
    assert main(["setup", "--show"]) == 0
    out = capsys.readouterr().out
    assert "HARNESS_VAULT_ROOT = /v  (file)" in out
    assert "HARNESS_MEMORY_MACHINE = m2  (env)" in out
    assert "HARNESS_MEMORY_CAPTURE = on  (default)" in out
    assert "HARNESS_PERMISSION_MODE = -  (not set)" in out


def test_check_fails_with_a_fix_for_each_problem(tmp_path, monkeypatch, capsys):
    _config(tmp_path, monkeypatch)
    vault = tmp_path / "vault"
    (vault / "projects").mkdir(parents=True)
    (vault / "a.md").write_text("# a\n", encoding="utf-8")
    monkeypatch.setenv("HARNESS_VAULT_ROOT", str(vault))
    monkeypatch.setenv("HARNESS_DATA_DIR", str(vault / "data"))
    monkeypatch.setenv("HARNESS_PROJECT", "missing")
    assert main(["setup", "--check"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  data folder is inside the vault" in out
    assert "FAIL  machine name missing or invalid" in out
    assert "FAIL  default project 'missing' has no folder" in out
    assert "PASS  search runs: 1 note(s) found" in out
    assert out.count("fix:") == 3
    assert not (vault / "data").exists()
    assert sorted(p.name for p in vault.iterdir()) == ["a.md", "projects"]


def test_check_without_a_vault(tmp_path, monkeypatch, capsys):
    _config(tmp_path, monkeypatch)
    assert main(["setup", "--check"]) == 1
    assert 'fix: run "ai-harness setup"' in capsys.readouterr().out
