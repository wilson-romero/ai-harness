"""Whether a note of the vault is still the one the harness wrote for the owner (memory-recall
D1), from the rows of `memory_notes` (migration 019): keyed hashes only, never text.

The keyed hashes of `/remember` live here, so that the conversation can check provenance
without importing `remember_flow` and, with it, the vault writer (memory-remember D8: a
command that only reads the memory never loads the writer). `remember_flow` uses these same
functions; one definition, one domain each.
"""

from __future__ import annotations

import hashlib
import hmac
import sqlite3

from harness.memory.recall import APPLIED, CHANGED, UNKNOWN, Provenance

PATH_DOMAIN = b"ai-harness/memory-path/v1\n"
CONTENT_DOMAIN = b"ai-harness/memory-content/v1\n"
ID_DOMAIN = b"ai-harness/memory-id/v1\n"


def _hmac(key: bytes, domain: bytes, data: bytes) -> str:
    return hmac.new(key, domain + data, hashlib.sha256).hexdigest()


def path_hmac(key: bytes, relative: str) -> str:
    return _hmac(key, PATH_DOMAIN, relative.encode("utf-8"))


def content_hmac(key: bytes, data: bytes) -> str:
    return _hmac(key, CONTENT_DOMAIN, data)


def memory_hmac(key: bytes, ident: str) -> str:
    return _hmac(key, ID_DOMAIN, ident.encode("ascii"))


def checker(conn: sqlite3.Connection, key: bytes) -> Provenance:
    """What `recall.preference_section` asks of each note that claims the owner: APPLIED when
    its bytes are those of an `applied` row the owner wrote, CHANGED when its `memory_id` is
    one of those rows' but its bytes are not (edited outside the harness), else UNKNOWN.
    The rows are read once, when the checker is made: once per question."""
    applied: set[str] = set()
    idents: set[str] = set()
    for content, ident in conn.execute(
            "SELECT content_hmac, memory_hmac FROM memory_notes "
            "WHERE state = 'applied' AND origin = 'owner' AND content_hmac IS NOT NULL"):
        applied.add(content)
        if ident is not None:
            idents.add(ident)

    def check(data: bytes, ident: str | None) -> str:
        if content_hmac(key, data) in applied:
            return APPLIED
        if ident is not None and ident.isascii() and memory_hmac(key, ident) in idents:
            return CHANGED
        return UNKNOWN

    return check
