"""Demo of memory-curator, slice D2: two closed sessions are summarised into the vault by
themselves when the conversation opens, one new digest note each, next to their captures;
`/curate` says it; nothing is sent; a second opening writes nothing; with
`HARNESS_MEMORY_CURATE=off` nothing is written and the opening line says so.

Usage: uv run python scripts/demo_memory_curator.py

Same code on every platform. The vault is a copy of `tests/fixtures/vault-synthetic/` in a
temporary directory with its own data directory; nothing outside them is read or written, and
nothing is sent to any provider (the scripted Mock of the tests would answer, and is asked
nothing). The captures are written by the capture's real flow; the sessions are aged two hours
so that they are closed. It drives the plain conversation in this process with the scripted
terminal of the tests.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

from demo_common import ROOT, check, header, run, step

sys.path.insert(0, str(ROOT))

VAULT = ROOT / "tests" / "fixtures" / "vault-synthetic"


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.storage.database import open_database
    from tests.conftest import fingerprint
    from tests.curation_support import ENV, age, digests, make_capture, new_session
    from tests.shell_support import CountingProvider, ScriptedTerminal, make_conversation

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        vault = Path(work) / "vault"
        shutil.copytree(VAULT, vault)
        data = Path(work) / "data"
        conn = open_database(data)
        try:
            def converse(lines, environ=ENV):
                provider = CountingProvider()
                terminal = ScriptedTerminal(list(lines))
                conversation, _, _ = make_conversation(
                    conn, data, terminal, provider, vault=vault, environ=environ,
                    mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
                return "\n".join(terminal.shown), provider

            step("(0) two sessions of earlier conversations, captured by the capture's flow")
            for project, words in (("demo-alpha", ["cómo configuro la cola", "y los reintentos"]),
                                   (None, ["qué es idempotente"])):
                held = new_session(conn, project)
                for message in words:
                    print("captured:", make_capture(conn, data, vault, held, message=message,
                                                    answer="respuesta sintética"))
                age(conn, held)  # two hours ago: closed
            before = fingerprint(vault)

            step("(1) open the conversation: both are summarised before the first prompt")
            text, provider = converse(["/curate"])
            print(text)
            made = digests(vault)
            check(len(made) == 2, f"expected two digests, found {made}")
            check("memory: curated 2 session(s)" in text, "the line after the pass is missing")
            check(provider.calls == 0, "something was sent to the provider")
            after = fingerprint(vault)
            check(set(after) - set(before) == set(made), "something else appeared in the vault")
            check(all(after[k] == v for k, v in before.items()
                      if not k.endswith("/harness")), "a note of the vault changed")
            print("--- the digest of demo-alpha:")
            print((vault / next(m for m in made if m.startswith("projects/"))).read_text(
                encoding="utf-8"))

            step("(2) open again: nothing new to summarise")
            text, _ = converse([])
            check("memory: curated" not in text and digests(vault) == made,
                  "a second opening wrote again")
            print("no digest written; the two are unchanged")

            step("(3) HARNESS_MEMORY_CURATE=off: one more closed session, nothing written")
            held = new_session(conn, "demo-alpha")
            make_capture(conn, data, vault, held, message="otra pregunta")
            age(conn, held)
            text, _ = converse(["/curate now"], environ={**ENV, "HARNESS_MEMORY_CURATE": "off"})
            print("\n".join(line for line in text.split("\n") if "summarised" in line
                            or line.startswith("curate:")))
            check(digests(vault) == made, "a digest was written with the switch off")
        finally:
            conn.close()
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
