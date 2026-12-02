"""memory-curator, slice D1 (task 1.5): `memory curate --dry-run`, read-only. It prints which
digests, context lines and archive moves a pass would make, without a word of any note, and
the vault's fingerprint (paths, sizes, times, bytes) is the same before and after."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
