"""memory-curator, slice D1 (task 1.5): `memory curate --dry-run`, read-only. It prints which
digests, context lines and archive moves a pass would make, without a word of any note, and
the vault's fingerprint (paths, sizes, times, bytes) is the same before and after."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from harness.storage.database import open_database, transaction
from tests.conftest import fingerprint
from tests.unit.test_curation_sources import make_capture, new_session

CANARY = "CANARIO-CLI-CURADOR-8820"


def captures(data_dir, vault):
    """Three sessions captured by the capture's flow: two closed two hours ago, one live."""
    conn = open_database(data_dir)
    try:
        sessions = [new_session(conn), new_session(conn, None), new_session(conn)]
        for held, count in zip(sessions, (3, 1, 1), strict=True):
            for n in range(count):
                make_capture(conn, data_dir, vault, held,
                             message=f"pregunta {n} con bastante texto {CANARY}",
                             answer=f"respuesta {CANARY}")
        then = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        with transaction(conn):
            for held in sessions[:2]:
                conn.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                             (then, str(held.session_id)))
    finally:
        conn.close()
    return sessions


ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo"}


def test_the_dry_run_lists_what_a_pass_would_write_and_changes_nothing(cli, data_dir, vault):
    sessions = captures(data_dir, vault)
    before = fingerprint(vault)
    code, out, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 0, err
    assert fingerprint(vault) == before
    assert out.count("  digest: ") == 2 and out.count("-harness-resumen-<id8>.md") == 2
    assert f"waiting: session {sessions[2].session_id}" in out
    assert out.rstrip().endswith("curate: would write 2 digest(s) and 2 context line(s), and "
                                 "archive 4 capture(s); 1 session(s) waiting")
    assert CANARY not in out + err and "pregunta" not in out + err
    assert "curate: dry run, nothing in the vault was changed" in err


def test_without_dry_run_it_refuses_and_reads_nothing(cli, data_dir, vault):
    code, out, err = cli("memory", "curate", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 2 and "only exists as --dry-run" in err and out == ""


def test_without_a_vault_it_says_so(cli, data_dir):
    code, _, err = cli("memory", "curate", "--dry-run", **ENV)
    assert code != 0 and "HARNESS_VAULT_ROOT" in err


def test_a_data_directory_inside_the_vault_is_refused(cli, vault, monkeypatch):
    monkeypatch.setenv("HARNESS_DATA_DIR", str(vault / "datos"))
    before = fingerprint(vault)
    code, _, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault),
                       HARNESS_DATA_DIR=str(vault / "datos"), **ENV)
    assert code != 0 and fingerprint(vault) == before


def test_without_a_machine_it_says_nothing_would_be_written(cli, data_dir, vault):
    captures(data_dir, vault)
    code, out, _ = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault))
    assert code == 0 and "HARNESS_MEMORY_MACHINE is not set or not valid" in out
    assert "would write 0 digest(s)" in out


# -- review of #79, item 1: a dry run changes nothing in the DATA folder either ----------------
#
# The dry run reads the key without creating or replacing it, opens the database read-only
# without migrating it (and without SQLite's `-wal`/`-shm` when the database was closed
# cleanly), and takes no lock. A missing or damaged key means no capture can be verified: it
# says so and stops with a non-zero exit.

KEY = ("keys", "mcp-args.key")


def test_the_dry_run_leaves_the_data_folder_as_it_was(cli, data_dir, vault):
    captures(data_dir, vault)
    before = fingerprint(data_dir)
    code, _, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 0, err
    assert fingerprint(data_dir) == before


def test_a_damaged_key_is_said_and_never_replaced(cli, data_dir, vault):
    captures(data_dir, vault)
    data_dir.joinpath(*KEY).write_bytes(b"shortkey")
    before, vault_before = fingerprint(data_dir), fingerprint(vault)
    code, out, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 1
    assert "the key of this data folder is damaged: no capture can be verified" in err
    assert "digest" not in out
    assert fingerprint(data_dir) == before and fingerprint(vault) == vault_before


def test_a_missing_key_is_said_and_never_created(cli, data_dir, vault):
    captures(data_dir, vault)
    data_dir.joinpath(*KEY).unlink()
    before = fingerprint(data_dir)
    code, _, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 1 and "the key of this data folder is missing" in err
    assert fingerprint(data_dir) == before


def test_without_a_database_nothing_is_created(cli, data_dir, vault):
    assert not data_dir.exists()
    code, out, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 0, err
    assert "no database in the data folder" in out
    assert not data_dir.exists()


def test_a_database_at_023_is_read_and_not_migrated(cli, data_dir, vault, tmp_path):
    from harness.storage.database import connect, migrate
    from tests.unit.test_migrations import _shipped

    conn = connect(data_dir)
    try:
        migrate(conn, _shipped(tmp_path, 23))
        held = new_session(conn)
        make_capture(conn, data_dir, vault, held, message="una pregunta bastante larga")
        then = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        with transaction(conn):
            conn.execute("UPDATE memory_captures SET created_at = ?", (then,))
    finally:
        conn.close()
    before = fingerprint(data_dir)
    code, out, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 0, err
    assert "would write 1 digest(s)" in out
    assert fingerprint(data_dir) == before


# Second review of #79, item 3: with a `-wal` file there, reading would create or touch `-shm`
# (and an `immutable` read would miss or tear another process's commits). The dry run reads
# nothing then, says why, and changes nothing.
IN_USE = ("the database of this data folder is in use or was not closed cleanly: "
          "nothing was read")


def _dry_run(cli, vault):
    return cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)


def _leftovers(data_dir, vault) -> dict[str, bytes]:
    """The `-wal` and `-shm` of a harness that died after a commit: copied while it held the
    database, then put back after it closed."""
    sessions = captures(data_dir, vault)
    other = open_database(data_dir)
    try:
        then = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        with transaction(other):
            other.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                          (then, str(sessions[2].session_id)))
        kept = {suffix: (data_dir / f"harness.sqlite3{suffix}").read_bytes()
                for suffix in ("-wal", "-shm")}
    finally:
        other.close()
    return kept


def test_while_another_process_holds_the_database_nothing_is_read(cli, data_dir, vault):
    sessions = captures(data_dir, vault)
    other = open_database(data_dir)  # keeps `-wal` and `-shm` there, as a live harness does
    try:
        then = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        with transaction(other):
            other.execute("UPDATE memory_captures SET created_at = ? WHERE session_id = ?",
                          (then, str(sessions[2].session_id)))
        before = fingerprint(data_dir)
        code, out, err = _dry_run(cli, vault)
        assert code == 1 and IN_USE in err and "digest" not in out
        assert fingerprint(data_dir) == before
    finally:
        other.close()


@pytest.mark.parametrize("kept", [("-wal",), ("-wal", "-shm")])
def test_a_crash_s_leftover_wal_is_not_read_and_not_touched(cli, data_dir, vault, kept):
    files = _leftovers(data_dir, vault)
    for suffix in kept:
        (data_dir / f"harness.sqlite3{suffix}").write_bytes(files[suffix])
    before = fingerprint(data_dir)
    code, _, err = _dry_run(cli, vault)
    assert code == 1 and IN_USE in err
    assert fingerprint(data_dir) == before  # no `-shm` created, none touched


def test_a_leftover_shm_alone_is_read_past_and_not_touched(cli, data_dir, vault):
    files = _leftovers(data_dir, vault)
    (data_dir / "harness.sqlite3-shm").write_bytes(files["-shm"])
    before = fingerprint(data_dir)
    code, out, err = _dry_run(cli, vault)
    assert code == 0, err
    assert "would write 3 digest(s)" in out  # closing checkpointed the commit
    assert fingerprint(data_dir) == before


def test_a_database_file_that_is_not_one_is_said_without_a_traceback(cli, data_dir, vault):
    data_dir.mkdir(parents=True)
    (data_dir / "harness.sqlite3").write_bytes(b"no es una base de datos\n" * 200)
    before = fingerprint(data_dir)
    code, out, err = _dry_run(cli, vault)
    assert code == 1 and "Traceback" not in err
    assert "the database of this data folder cannot be read" in err
    assert fingerprint(data_dir) == before


def test_a_database_that_is_a_folder_is_said(cli, data_dir, vault):
    (data_dir / "harness.sqlite3").mkdir(parents=True)
    code, out, err = _dry_run(cli, vault)
    assert code == 1 and "nothing was ever captured" not in out
    assert "the database of this data folder is not a regular file" in err


def test_the_key_error_says_what_was_read(cli, data_dir, vault):
    captures(data_dir, vault)
    data_dir.joinpath(*KEY).write_bytes(b"corta")
    code, _, err = _dry_run(cli, vault)
    assert code == 1 and "nothing was changed" in err and "nothing was read" not in err


def test_a_data_folder_with_sessions_and_no_capture_needs_no_key(cli, data_dir, vault):
    open_database(data_dir).close()
    before = fingerprint(data_dir)
    code, out, err = cli("memory", "curate", "--dry-run", HARNESS_VAULT_ROOT=str(vault), **ENV)
    assert code == 0, err
    assert "would write 0 digest(s)" in out
    assert fingerprint(data_dir) == before
