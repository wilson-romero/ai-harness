"""The default data folder (installable command): HARNESS_DATA_DIR wins, then ~/ai-harness-data
when it exists, then the per-user local folder. Linux and Windows are tested on any system by
giving the function the environment those systems have: the environment decides, never the
platform's name. Every path is under the test's own temporary folder."""

from __future__ import annotations

import os
from pathlib import Path

from harness import user_settings as us
from harness.cli import main


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def test_linux_without_xdg_uses_local_share(tmp_path: Path):
    home = _home(tmp_path)  # no ~/Library/Application Support: a Linux home
    assert us.default_data_dir({}, home) == home / ".local" / "share" / "ai-harness"


def test_xdg_data_home_wins(tmp_path: Path):
    home = _home(tmp_path)
    environ = {"XDG_DATA_HOME": str(tmp_path / "x"), "LOCALAPPDATA": str(tmp_path / "L")}
    assert us.default_data_dir(environ, home) == tmp_path / "x" / "ai-harness"


def test_a_relative_xdg_folder_is_ignored(tmp_path: Path):
    home = _home(tmp_path)
    assert us.default_data_dir({"XDG_DATA_HOME": "x"}, home) == \
        home / ".local" / "share" / "ai-harness"


def test_macos_uses_application_support(tmp_path: Path):
    home = _home(tmp_path)
    support = home / "Library" / "Application Support"
    support.mkdir(parents=True)
    assert us.default_data_dir({}, home) == support / "ai-harness"


def test_windows_uses_localappdata(tmp_path: Path):
    """%LOCALAPPDATA% never roams with the profile; it wins even where ~/Library exists."""
    home = _home(tmp_path)
    (home / "Library" / "Application Support").mkdir(parents=True)
    environ = {"LOCALAPPDATA": str(tmp_path / "Local"), "APPDATA": str(tmp_path / "Roaming")}
    assert us.default_data_dir(environ, home) == tmp_path / "Local" / "ai-harness"


def test_harness_data_dir_wins_over_everything(tmp_path: Path):
    home = _home(tmp_path)
    (home / "ai-harness-data").mkdir()
    environ = {"HARNESS_DATA_DIR": str(tmp_path / "chosen"), "XDG_DATA_HOME": str(tmp_path)}
    assert us.data_dir(environ, home) == tmp_path / "chosen"


def test_the_old_folder_is_used_when_it_exists(tmp_path: Path):
    """Never an empty start while ~/ai-harness-data (Edge session, HMAC key) is there."""
    home = _home(tmp_path)
    (home / "ai-harness-data").mkdir()
    (tmp_path / "x" / "ai-harness").mkdir(parents=True)  # even if the new one exists
    assert us.data_dir({"XDG_DATA_HOME": str(tmp_path / "x")}, home) == home / "ai-harness-data"


def test_an_old_name_that_is_a_file_is_not_a_data_folder(tmp_path: Path):
    home = _home(tmp_path)
    (home / "ai-harness-data").write_text("x", encoding="utf-8")
    assert us.data_dir({"XDG_DATA_HOME": str(tmp_path / "x")}, home) == \
        tmp_path / "x" / "ai-harness"


def test_a_blank_variable_counts_as_unset(tmp_path: Path):
    home = _home(tmp_path)
    assert us.data_dir({"HARNESS_DATA_DIR": "  ", "XDG_DATA_HOME": str(tmp_path / "x")},
                       home) == tmp_path / "x" / "ai-harness"


def test_after_upgrading_the_key_and_the_profile_are_found_again(tmp_path: Path):
    """0.3 ran with HARNESS_DATA_DIR=$HOME/ai-harness-data; without it, the same HMAC key and
    the same Edge profile are found."""
    from harness.config import Settings
    from harness.mcp.audit import args_key

    home = _home(tmp_path)
    old = home / "ai-harness-data"
    key = args_key(old)
    merged = us.effective_environ({"XDG_DATA_HOME": str(tmp_path / "x")}, home)
    settings = Settings.from_env(merged)
    assert settings.data_dir == old and args_key(settings.data_dir) == key
    assert settings.edge_profile == old / "edge-profile"


def test_applied_puts_the_environment_back(tmp_path: Path):
    home = _home(tmp_path)
    environ = {"XDG_DATA_HOME": str(tmp_path / "x")}
    with us.applied(environ, home):
        assert environ["HARNESS_DATA_DIR"] == str(tmp_path / "x" / "ai-harness")
    assert environ == {"XDG_DATA_HOME": str(tmp_path / "x")}


def test_a_command_without_harness_data_dir_uses_the_default(monkeypatch, capsys):
    monkeypatch.delenv("HARNESS_DATA_DIR", raising=False)
    assert main(["session", "create", "demo"]) == 0
    default = Path(os.environ["XDG_DATA_HOME"]) / "ai-harness"
    assert (default / "harness.sqlite3").is_file()
    assert "HARNESS_DATA_DIR" not in os.environ
    capsys.readouterr()


def test_the_old_folder_is_used_by_a_command(monkeypatch, capsys):
    monkeypatch.delenv("HARNESS_DATA_DIR", raising=False)
    old = us.home_folder() / "ai-harness-data"
    old.mkdir(parents=True)
    assert main(["session", "create", "demo"]) == 0
    assert (old / "harness.sqlite3").is_file()
    assert not (Path(os.environ["XDG_DATA_HOME"]) / "ai-harness").exists()
    capsys.readouterr()


def test_version_and_names(capsys):
    import tomllib

    from harness.cli import build_parser

    root = Path(__file__).resolve().parents[2]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["scripts"] == {"ai-harness": "harness.cli:run"}
    assert build_parser().format_usage().startswith("usage: main.py")
    for prog in ("ai-harness", "main.py"):
        try:
            main(["--version"], prog=prog)
        except SystemExit as done:
            assert done.code == 0
        assert capsys.readouterr().out == f"{prog} {project['project']['version']}\n"
