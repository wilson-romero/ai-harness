"""Choosing the work folder (workspace-tools D1, B1-1, B1-2)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from harness.workspace import root as root_module
from harness.workspace.codes import WorkspaceRefused
from harness.workspace.root import HARNESS_REPO, check_root
from tests.conftest import make_symlink
from tests.workspace_support import HOME_ENVIRON


def refused(raw: str, data_dir: Path, environ=None) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        check_root(raw, data_dir=data_dir, environ={**HOME_ENVIRON, **(environ or {})})
    return caught.value.code


def test_an_ordinary_folder_is_accepted_resolved(tmp_path: Path):
    folder = tmp_path / "work"
    folder.mkdir()
    root = check_root(str(folder), data_dir=tmp_path / "data", environ=HOME_ENVIRON)
    assert root.path == folder.resolve()
    info = os.stat(folder)
    assert (root.device, root.inode) == (info.st_dev, info.st_ino)


def test_a_relative_folder_is_refused(tmp_path: Path):
    assert refused("work", tmp_path / "data") == "not_absolute"
    assert refused("", tmp_path / "data") == "not_absolute"


def test_a_missing_folder_is_refused(tmp_path: Path):
    assert refused(str(tmp_path / "missing"), tmp_path / "data") == "root_not_found"


def test_a_file_is_refused(tmp_path: Path):
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    assert refused(str(tmp_path / "file.txt"), tmp_path / "data") == "not_a_directory"


def test_a_link_as_the_folder_is_refused(tmp_path: Path):
    (tmp_path / "real").mkdir()
    make_symlink(tmp_path / "alias", tmp_path / "real")
    assert refused(str(tmp_path / "alias"), tmp_path / "data") == "link"


def test_a_junction_as_the_folder_is_refused(tmp_path: Path, monkeypatch):
    # Windows behaviour simulated: a directory junction is not a symlink for `lstat`.
    folder = tmp_path / "junction"
    folder.mkdir()
    real = Path.is_junction
    monkeypatch.setattr(Path, "is_junction", lambda self: self == folder or real(self))
    assert refused(str(folder), tmp_path / "data") == "link"


def test_a_folder_under_a_system_link_is_accepted_resolved(tmp_path: Path):
    (tmp_path / "real" / "work").mkdir(parents=True)
    make_symlink(tmp_path / "alias", tmp_path / "real")
    root = check_root(str(tmp_path / "alias" / "work"), data_dir=tmp_path / "data",
                      environ=HOME_ENVIRON)
    assert root.path == (tmp_path / "real" / "work").resolve()


@pytest.mark.parametrize("where", ["itself", "inside"])
def test_the_harness_repository_is_refused(tmp_path: Path, where: str):
    target = HARNESS_REPO if where == "itself" else HARNESS_REPO / "harness"
    assert refused(str(target), tmp_path / "data") == "harness_repo"


def test_a_folder_containing_the_harness_repository_is_refused(tmp_path: Path):
    assert refused(str(HARNESS_REPO.parent), tmp_path / "data") == "harness_repo"


@pytest.mark.parametrize("where", ["itself", "inside", "containing"])
def test_the_data_dir_is_refused_both_ways(tmp_path: Path, where: str):
    data = tmp_path / "outer" / "data"
    (data / "sub").mkdir(parents=True)
    target = {"itself": data, "inside": data / "sub", "containing": tmp_path / "outer"}[where]
    assert refused(str(target), data) == "data_dir"


def test_a_data_dir_that_does_not_exist_yet_is_still_protected(tmp_path: Path):
    (tmp_path / "work").mkdir()
    assert refused(str(tmp_path / "work"), tmp_path / "work" / "data") == "data_dir"


@pytest.mark.parametrize("where", ["itself", "inside", "containing"])
def test_the_vault_is_refused_both_ways(tmp_path: Path, where: str):
    vault = tmp_path / "outer" / "vault"
    (vault / "projects").mkdir(parents=True)
    target = {"itself": vault, "inside": vault / "projects", "containing": tmp_path / "outer"}
    code = refused(str(target[where]), tmp_path / "data", {"HARNESS_VAULT_ROOT": str(vault)})
    assert code == "vault"


def test_no_vault_configured_protects_nothing_more(tmp_path: Path):
    (tmp_path / "work").mkdir()
    check_root(str(tmp_path / "work"), data_dir=tmp_path / "data",
               environ={**HOME_ENVIRON, "HARNESS_VAULT_ROOT": "  "})


def test_the_home_folder_itself_is_refused_but_not_inside_it(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    (home / "code").mkdir(parents=True)
    assert refused(str(home), tmp_path / "data", {"HOME": str(home)}) == "home"
    check_root(str(home / "code"), data_dir=tmp_path / "data", environ={"HOME": str(home)})


def test_a_filesystem_root_is_refused(tmp_path: Path):
    anchor = Path(tmp_path.anchor)
    code = refused(str(anchor), tmp_path / "data")
    # A root holds the protected folders on it, and the first of them (the repository, then
    # the data directory) already says no: the repository where it is on that root, else the
    # data directory, always under the temporary folder (CI on windows-latest has the
    # repository on D: and the temporary folder on C:). The root rule alone is tested below.
    on_this_root = Path(HARNESS_REPO).resolve().is_relative_to(anchor.resolve())
    assert code == ("harness_repo" if on_this_root else "data_dir")


def test_the_filesystem_root_rule_alone(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(root_module, "protected_folders", lambda data_dir, environ: [])
    assert refused(str(Path(tmp_path.anchor)), tmp_path / "data") == "filesystem_root"


def test_protected_folder_written_with_other_case_is_refused(tmp_path: Path):
    data = tmp_path / "Data"
    data.mkdir()
    # The protected folder is named with other case (as a person may type it on a file
    # system that does not tell case apart): the name rule alone refuses it.
    assert refused(str(data), tmp_path / "DATA") == "data_dir"


def test_containment_by_identity_when_names_differ(tmp_path: Path, monkeypatch):
    real = tmp_path / "real"
    (real / "data").mkdir(parents=True)
    make_symlink(tmp_path / "alias", real)
    # As on a file system where resolving does not give one spelling (case on APFS or NTFS):
    # the protected path keeps a name that differs from the folder's, only the identity
    # (st_dev, st_ino) of the ancestors says they are the same.
    monkeypatch.setattr(root_module, "_resolved", lambda path: path)
    assert refused(str(real), tmp_path / "alias" / "data") == "data_dir"
    assert refused(str(real / "data"), tmp_path / "alias") == "data_dir"


def _refused(raw: Path, **kwargs) -> str:
    with pytest.raises(WorkspaceRefused) as caught:
        check_root(str(raw), **kwargs)
    return caught.value.code


def test_a_vault_that_does_not_exist_yet_is_still_protected_by_name(tmp_path: Path, monkeypatch):
    # No identity to compare (the folder is not there, or the system gives none): the name
    # rule alone must refuse a work folder that would contain the vault later.
    monkeypatch.setattr(root_module, "_identity", lambda path: None)
    parent = tmp_path / "projects"
    parent.mkdir()
    env = {**HOME_ENVIRON, "HARNESS_VAULT_ROOT": str(parent / "vault-later")}
    assert _refused(parent, data_dir=tmp_path / "data", environ=env) == "vault"


def test_the_name_rule_ignores_case(tmp_path: Path, monkeypatch):
    # On a case-sensitive system `Projects` and `projects` are two folders and identity does
    # not tie them; the name rule still refuses (a protected name is protected in every case).
    monkeypatch.setattr(root_module, "_identity", lambda path: None)
    folder = tmp_path / "projects"
    folder.mkdir()
    env = {**HOME_ENVIRON, "HARNESS_VAULT_ROOT": str(tmp_path / "PROJECTS" / "vault")}
    assert _refused(folder, data_dir=tmp_path / "data", environ=env) == "vault"


# -- independent review of d0a65d8, finding 1: a second path to the same folders ----------------


def _mirror(monkeypatch, tmp_path: Path, volume: Path) -> None:
    """As APFS firmlinks (`/System/Volumes/Data/Users` is `/Users`) or a bind mount: under
    `volume`, `real/...` is the very directory `tmp_path/real/...` (same st_dev, st_ino) under
    another name; `volume` itself has an identity of its own, as the Data volume's root does."""
    real_identity = root_module._identity

    def identity(path):
        try:
            inside = Path(path).relative_to(volume)
        except ValueError:
            return real_identity(path)
        if inside.parts[:1] == ("real",):
            return real_identity(tmp_path / inside)
        return real_identity(path)

    monkeypatch.setattr(root_module, "_identity", identity)


@pytest.mark.parametrize("level", [0, 1, 2], ids=["the-volume", "its-parent", "its-grandparent"])
def test_a_folder_that_reaches_a_protected_folder_by_a_second_path_is_refused(
        tmp_path: Path, monkeypatch, level: int):
    data = tmp_path / "real" / "outer" / "data"
    data.mkdir(parents=True)
    volume = tmp_path / "system" / "volumes" / "data-volume"
    (volume / "real" / "outer" / "data").mkdir(parents=True)  # the second path, as a directory
    _mirror(monkeypatch, tmp_path, volume)
    candidate = [volume, volume.parent, volume.parent.parent][level]
    assert refused(str(candidate), data) == "data_dir"


def test_a_folder_beside_the_second_path_is_still_accepted(tmp_path: Path, monkeypatch):
    data = tmp_path / "real" / "outer" / "data"
    data.mkdir(parents=True)
    volume = tmp_path / "system" / "volumes" / "data-volume"
    (volume / "real" / "outer" / "data").mkdir(parents=True)
    (volume / "projects" / "work").mkdir(parents=True)
    _mirror(monkeypatch, tmp_path, volume)
    check_root(str(volume / "projects" / "work"), data_dir=data, environ=HOME_ENVIRON)


def test_a_folder_containing_the_home_folder_is_refused(tmp_path: Path, monkeypatch):
    home = tmp_path / "users" / "person"
    home.mkdir(parents=True)
    environ = {"HOME": str(home)}
    assert refused(str(tmp_path / "users"), tmp_path / "data", environ) == "home"
    # Two layers: the containment rule alone, without the search for a second path.
    monkeypatch.setattr(root_module, "_second_path", lambda candidate, protected: None)
    assert refused(str(tmp_path / "users"), tmp_path / "data", environ) == "home"


def test_a_mount_point_is_refused(tmp_path: Path, monkeypatch):
    # A volume mounted on a folder: its st_dev differs from its parent's. Simulated, so that
    # the test does not depend on the machine's mounts.
    folder = tmp_path / "mounted"
    folder.mkdir()
    real_identity = root_module._identity

    def identity(path):
        found = real_identity(path)
        if found is not None and Path(path) == folder.resolve():
            return (found[0] + 1, found[1])
        return found

    monkeypatch.setattr(root_module, "_identity", identity)
    assert refused(str(folder), tmp_path / "data") == "mount_point"


@pytest.mark.parametrize("raw", [
    "\\\\?\\GLOBALROOT\\Device\\HarddiskVolume3\\Users",
    "\\\\localhost\\C$\\Users",
    "\\\\server\\share\\work",
    "//server/share/work",
    "/\\server\\share",
    "\\\\.\\C:\\work",
])
def test_a_network_or_device_path_is_refused_on_every_platform(tmp_path: Path, raw: str):
    assert refused(raw, tmp_path / "data") == "device_path"


def test_a_resolved_network_path_is_refused(tmp_path: Path, monkeypatch):
    # As a mapped network drive on Windows, which `resolve` may give back as UNC.
    folder = tmp_path / "mapped"
    folder.mkdir()
    real_resolve = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: (
        Path("//server/share/mapped") if self == folder else real_resolve(self, strict=strict)))
    assert refused(str(folder), tmp_path / "data") == "device_path"


_DATA_VOLUME = Path("/System/Volumes/Data")


def _data_volume_mirrors(path: Path) -> bool:
    try:
        twin = _DATA_VOLUME / path.relative_to(path.anchor)
        a, b = os.stat(twin), os.stat(path)
    except (OSError, ValueError):
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


@pytest.mark.parametrize("raw", ["/System/Volumes/Data", "/System/Volumes", "/System"])
def test_the_real_data_volume_is_refused_where_the_machine_has_one(tmp_path: Path, raw: str):
    # Skipped by capability: only where the machine really shows the repository a second time
    # under /System/Volumes/Data (macOS with APFS firmlinks).
    data = tmp_path / "data"
    data.mkdir()
    if not _data_volume_mirrors(HARNESS_REPO) and not _data_volume_mirrors(data):
        pytest.skip("no second path to the repository or the data dir on this machine")
    assert refused(raw, data) in ("harness_repo", "data_dir", "home", "system_folder")


# -- windows-parity-5 (G, H, I): the home folder, the system's folders, a bounded search -------


def test_an_undeterminable_home_folder_refuses_every_folder(tmp_path: Path, monkeypatch):
    # Windows without USERPROFILE: `Path.home()` raises. The home rule cannot be checked, so
    # nothing is accepted, with a closed reason and not a traceback.
    def no_home(cls):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", classmethod(no_home))
    monkeypatch.setattr(root_module, "account_home", lambda: "")  # no account database either
    (tmp_path / "work").mkdir()
    with pytest.raises(WorkspaceRefused) as caught:
        check_root(str(tmp_path / "work"), data_dir=tmp_path / "data", environ={})
    assert caught.value.code == "home_unknown"
    assert "cannot be determined" in caught.value.detail


@pytest.mark.parametrize("names", [("HOME",), ("USERPROFILE",), ("userprofile",),
                                   ("HOMEDRIVE", "HOMEPATH")])
def test_the_home_folder_is_read_from_the_environment_given(tmp_path: Path, monkeypatch,
                                                            names: tuple[str, ...]):
    # The variables come from the `environ` handed to `check_root`, never from this process's
    # environment (the system's account database is a second source, tested below).
    home = tmp_path / "users" / "person"
    (home / "code").mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: elsewhere))
    if names == ("HOMEDRIVE", "HOMEPATH"):
        environ = {"HOMEDRIVE": str(tmp_path), "HOMEPATH": "/users/person"}
    else:
        environ = {names[0]: str(home)}
    assert _refused(home, data_dir=tmp_path / "data", environ=environ) == "home"
    assert _refused(tmp_path / "users", data_dir=tmp_path / "data", environ=environ) == "home"
    check_root(str(home / "code"), data_dir=tmp_path / "data", environ=environ)


def test_every_home_folder_the_environment_names_is_protected(tmp_path: Path):
    one, other = tmp_path / "one", tmp_path / "other"
    one.mkdir()
    other.mkdir()
    environ = {"HOME": str(one), "USERPROFILE": str(other)}
    assert _refused(one, data_dir=tmp_path / "data", environ=environ) == "home"
    assert _refused(other, data_dir=tmp_path / "data", environ=environ) == "home"


def test_a_relative_home_variable_is_no_home(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(root_module, "account_home", lambda: "")
    (tmp_path / "work").mkdir()
    environ = {"HOME": "relative/home", "USERPROFILE": " "}
    assert _refused(tmp_path / "work", data_dir=tmp_path / "data",
                    environ=environ) == "home_unknown"


def test_the_home_folder_the_system_reports_is_protected_too(tmp_path: Path, monkeypatch):
    # Independent review of windows-parity-5: with HOME overridden, the real home folder was
    # no longer covered by the `home` rule. The system's own answer is protected as well.
    harmless = tmp_path / "harmless"
    harmless.mkdir()
    reported = tmp_path / "accounts" / "person"
    (reported / "code").mkdir(parents=True)
    monkeypatch.setattr(root_module, "account_home", lambda: str(reported))
    environ = {"HOME": str(harmless)}
    data = tmp_path / "data"
    assert _refused(reported, data_dir=data, environ=environ) == "home"
    assert _refused(tmp_path / "accounts", data_dir=data, environ=environ) == "home"
    assert _refused(harmless, data_dir=data, environ=environ) == "home"
    check_root(str(reported / "code"), data_dir=data, environ=environ)
    # Alone, with no variable at all, it is a home folder: no `home_unknown`.
    assert _refused(tmp_path / "accounts", data_dir=data, environ={}) == "home"


@pytest.mark.parametrize("answer", [None, "", "  ", "relative/home", 42, "a\x00b"])
def test_a_useless_system_home_is_ignored(tmp_path: Path, monkeypatch, answer):
    (tmp_path / "work").mkdir()
    monkeypatch.setattr(root_module, "account_home", lambda: answer)
    assert _refused(tmp_path / "work", data_dir=tmp_path / "data", environ={}) == "home_unknown"


@pytest.mark.parametrize("error", [KeyError, OSError, ImportError, AttributeError, ValueError])
def test_a_system_home_lookup_that_fails_is_ignored(tmp_path: Path, monkeypatch, error):
    def fails():
        raise error("no entry")

    (tmp_path / "work").mkdir()
    monkeypatch.setattr(root_module, "account_home", fails)
    assert _refused(tmp_path / "work", data_dir=tmp_path / "data", environ={}) == "home_unknown"
    environ = {"HOME": str(tmp_path / "home")}
    check_root(str(tmp_path / "work"), data_dir=tmp_path / "data", environ=environ)


def test_the_account_lookup_never_raises(monkeypatch):
    # Without the module (Windows has no `pwd`), without `getuid`, and with a uid that has no
    # entry in the account database: no home folder, never an exception.
    monkeypatch.setattr(root_module, "pwd", None)
    assert root_module._account_home() == ""
    monkeypatch.undo()
    if root_module.pwd is None or not hasattr(os, "getuid"):
        pytest.skip("no account database on this machine (the environment is the only source)")

    def no_entry(uid):
        raise KeyError(f"getpwuid(): uid not found: {uid}")

    monkeypatch.setattr(root_module.pwd, "getpwuid", no_entry)
    assert root_module._account_home() == ""
    monkeypatch.delattr(os, "getuid")
    assert root_module._account_home() == ""


@pytest.mark.parametrize("name", ["SystemRoot", "SYSTEMROOT", "windir", "ProgramFiles",
                                  "ProgramFiles(x86)", "ProgramData"])
def test_a_folder_of_the_operating_system_is_refused(tmp_path: Path, monkeypatch, name: str):
    # As `C:\Windows` (SystemRoot), simulated with a temporary folder on every platform.
    drive = tmp_path / "drive"
    system = drive / "Windows"
    (system / "Temp").mkdir(parents=True)
    environ = {**HOME_ENVIRON, name: str(system)}
    data = tmp_path / "data"
    assert _refused(system, data_dir=data, environ=environ) == "system_folder"
    assert _refused(drive, data_dir=data, environ=environ) == "system_folder"
    # Inside it this rule refuses nothing (as `C:\ProgramData\x` or `/usr/local/src`).
    check_root(str(system / "Temp"), data_dir=data, environ=environ)
    # Two layers: the containment rule alone, without the search for a second path.
    monkeypatch.setattr(root_module, "_second_path", lambda candidate, protected: None)
    assert _refused(drive, data_dir=data, environ=environ) == "system_folder"


def test_a_system_folder_that_does_not_exist_protects_nothing(tmp_path: Path):
    (tmp_path / "drive").mkdir()
    environ = {**HOME_ENVIRON, "SystemRoot": str(tmp_path / "drive" / "Windows")}
    check_root(str(tmp_path / "drive"), data_dir=tmp_path / "data", environ=environ)


def test_the_fixed_system_paths_are_refused(tmp_path: Path, monkeypatch):
    usr = tmp_path / "usr"
    (usr / "local" / "src").mkdir(parents=True)
    monkeypatch.setattr(root_module, "SYSTEM_PATHS", (str(usr),))
    assert refused(str(usr), tmp_path / "data") == "system_folder"
    check_root(str(usr / "local" / "src"), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


@pytest.mark.parametrize("raw", ["/usr", "/bin", "/sbin", "/Library", "/private/etc", "/etc"])
def test_the_real_system_folders_are_refused_where_the_machine_has_them(tmp_path: Path,
                                                                         raw: str):
    # Skipped by capability: only where the folder exists as a real folder (not a link).
    folder = Path(raw)
    if not folder.is_dir() or folder.is_symlink():
        pytest.skip(f"no real folder {raw} on this machine")
    assert refused(raw, tmp_path / "data") == "system_folder"


def test_a_folder_reaching_a_system_folder_by_a_second_path_is_refused(tmp_path: Path,
                                                                         monkeypatch):
    system = tmp_path / "real" / "Windows"
    system.mkdir(parents=True)
    volume = tmp_path / "system" / "volumes" / "data-volume"
    (volume / "real" / "Windows").mkdir(parents=True)
    _mirror(monkeypatch, tmp_path, volume)
    environ = {**HOME_ENVIRON, "SystemRoot": str(system)}
    assert _refused(volume, data_dir=tmp_path / "data", environ=environ) == "system_folder"


def test_a_folder_with_more_entries_than_the_search_lists_is_refused(tmp_path: Path,
                                                                       monkeypatch):
    # The search is a protection: what it did not list it cannot vouch for (fail safe).
    big = tmp_path / "big"
    for index in range(30):
        (big / f"d{index:02}").mkdir(parents=True)
    monkeypatch.setattr(root_module, "MIRROR_SEARCH_ENTRIES", 29)
    assert refused(str(big), tmp_path / "data") == "too_large_to_check"
    monkeypatch.setattr(root_module, "MIRROR_SEARCH_ENTRIES", 30)
    check_root(str(big), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def test_entries_deeper_than_the_first_level_count_too(tmp_path: Path, monkeypatch):
    big = tmp_path / "big"
    for index in range(5):
        for inner in range(5):
            (big / f"d{index}" / f"e{inner}").mkdir(parents=True)
    monkeypatch.setattr(root_module, "MIRROR_SEARCH_ENTRIES", 29)  # 5 + 25 entries
    assert refused(str(big), tmp_path / "data") == "too_large_to_check"


def test_a_search_that_runs_out_of_time_refuses(tmp_path: Path, monkeypatch):
    big = tmp_path / "big"
    for index in range(3):
        (big / f"d{index}").mkdir(parents=True)
    ticks = iter(range(0, 10_000, 2))  # two seconds pass at every look at the clock
    monkeypatch.setattr(root_module, "clock", lambda: float(next(ticks)))
    monkeypatch.setattr(root_module, "MIRROR_SEARCH_SECONDS", 3.0)
    assert refused(str(big), tmp_path / "data") == "too_large_to_check"
    monkeypatch.setattr(root_module, "clock", lambda: 0.0)
    check_root(str(big), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


POSIX_SEARCH_SHARE = 0.4


@pytest.mark.serial
def test_a_project_with_a_large_node_modules_is_accepted_quickly(tmp_path: Path):
    # 3 000 packages of 3 folders each: 12 000 folders, all within the search's two levels.
    project = tmp_path / "project"
    for index in range(3000):
        package = project / "node_modules" / f"package-{index:04}"
        for inner in ("lib", "dist", "types"):
            (package / inner).mkdir(parents=True)
    (project / "src").mkdir()
    started = time.monotonic()
    check_root(str(project), data_dir=tmp_path / "data", environ=HOME_ENVIRON)
    took = time.monotonic() - started
    # Accepted: the search ran within the product's budget (`MIRROR_SEARCH_SECONDS`, 5 s), or
    # it would have refused the folder with `too_large_to_check`. The time is printed (`-rP`
    # shows it) so each run records it.
    print(f"node_modules search: {took:.2f} s of {root_module.MIRROR_SEARCH_SECONDS:g} s")
    # POSIX also asks a share of the budget, so the test still catches a regression there:
    # macOS measured 0.26-0.29 s unloaded (2026-12-02), and 40% (2 s) leaves room for a loaded
    # run. Windows measured 3.1-4.0 s unloaded (run 14): a second bound between that and the
    # 5 s refusal would only be fragile in a loaded batch (second review of #80); the thin
    # margin there is known debt 23 (a real node_modules of some 15 000-19 000 folders in two
    # levels is refused).
    if os.name != "nt":
        assert took < POSIX_SEARCH_SHARE * root_module.MIRROR_SEARCH_SECONDS, f"{took:.2f} s"


class _Entry:
    """What the search reads of a listed entry, without a file on disk behind it."""

    def __init__(self, folder: Path, name: str, is_folder: bool) -> None:
        self.name, self.path, self._folder = name, str(folder / name), is_folder

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return self._folder


def _node_modules_lister(project: Path, packages: int, entries: int):
    # As `project/node_modules/<packages>/<entries files each>`, listed without building it.
    modules = project / "node_modules"

    def listing(folder: Path):
        if folder == project:
            return [_Entry(folder, "node_modules", True), _Entry(folder, "src", True)]
        if folder == modules:
            return [_Entry(folder, f"package-{index:04}", True) for index in range(packages)]
        if folder.parent == modules:
            return [_Entry(folder, f"file-{index:02}.js", False) for index in range(entries)]
        return []

    return listing


def test_a_node_modules_of_108_000_entries_is_accepted(tmp_path: Path, monkeypatch):
    # Owner decision (independent review of windows-parity-5): a JavaScript project whose
    # node_modules has 1 200 packages of 90 entries (2 + 1 200 + 108 000 listed) was refused
    # with the old bound of 100 000 entries.
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(root_module, "list_folder", _node_modules_lister(project, 1200, 90))
    check_root(str(project), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def test_a_folder_past_the_real_entry_bound_is_refused(tmp_path: Path, monkeypatch):
    # The bound itself, not a lowered one: one entry more than it allows refuses the folder.
    big = tmp_path / "big"
    big.mkdir()
    entry = _Entry(big, "file.js", False)
    entries = root_module.MIRROR_SEARCH_ENTRIES
    monkeypatch.setattr(root_module, "list_folder", lambda folder: [entry] * (entries + 1))
    with pytest.raises(WorkspaceRefused) as caught:
        check_root(str(big), data_dir=tmp_path / "data", environ=HOME_ENVIRON)
    assert caught.value.code == "too_large_to_check"
    assert f"more than {entries} entries" in caught.value.detail
    # The search lists the folder, its subfolders and theirs: three levels, not two.
    assert "three levels" in caught.value.detail and "two levels" not in caught.value.detail
    monkeypatch.setattr(root_module, "list_folder", lambda folder: [entry] * entries)
    check_root(str(big), data_dir=tmp_path / "data", environ=HOME_ENVIRON)


def test_the_search_lists_three_levels_of_folders(tmp_path: Path, monkeypatch):
    listed = []
    real = root_module.list_folder
    monkeypatch.setattr(root_module, "list_folder",
                        lambda folder: listed.append(folder) or real(folder))
    deep = tmp_path / "top" / "a" / "b" / "c"
    deep.mkdir(parents=True)
    check_root(str(tmp_path / "top"), data_dir=tmp_path / "data", environ=HOME_ENVIRON)
    top = (tmp_path / "top").resolve()
    assert listed == [top, top / "a", top / "a" / "b"]


def test_a_link_inside_the_folder_is_no_second_path(tmp_path: Path):
    # Review note: `<name>/Code -> <the protected folder's parent>` used to be followed and
    # refused as a mirror. The tools never follow a link, so it reaches nothing.
    data = tmp_path / "users" / "person" / "Code" / "data"
    data.mkdir(parents=True)
    project = tmp_path / "project"
    (project / "person").mkdir(parents=True)
    make_symlink(project / "person" / "Code", tmp_path / "users" / "person" / "Code")
    check_root(str(project), data_dir=data, environ=HOME_ENVIRON)


def test_a_second_path_past_two_thousand_folders_is_still_found(tmp_path: Path, monkeypatch):
    # The old bound (2 000 folders listed, then silence) accepted this folder: the second path
    # sits after 2 100 sibling folders. Now it is found, and with a bound it cannot reach the
    # folder is refused instead of accepted.
    data = tmp_path / "real" / "outer" / "data"
    data.mkdir(parents=True)
    volume = tmp_path / "volume"
    for index in range(2100):
        (volume / f"a{index:04}").mkdir(parents=True)
    (volume / "zz" / "real" / "outer" / "data").mkdir(parents=True)
    _mirror(monkeypatch, tmp_path, volume / "zz")
    assert refused(str(volume), data) == "data_dir"
    monkeypatch.setattr(root_module, "MIRROR_SEARCH_ENTRIES", 1000)
    assert refused(str(volume), data) == "too_large_to_check"
