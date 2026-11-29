"""Demo of memory-remember (slice T1): `/remember TEXT` turns what the person types into a new
note of the vault's `Memoria-CC/`, shown whole in the box of the writes and written only once
approved.

Usage: uv run python scripts/demo_memory_remember.py

Same code on every platform. The vault is a copy of `tests/fixtures/vault-synthetic/` in a
temporary directory, with its own data directory; nothing outside them is read or written, and
nothing is sent to any provider (the scripted Mock of the tests answers the two questions). It
drives the plain conversation in this process with the scripted terminal the tests use:
`/remember` in a session of `demo-alpha` shows its box, is approved, and the file has the
owner's frontmatter; the next question of that project counts one more note. Every refusal
must say NO: a rejected box, a credential, the machine variable unset, the same note twice and
a reply of the model that says `/remember`.
"""

from __future__ import annotations

import asyncio
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from demo_common import ROOT, check, header, run, step

sys.path.insert(0, str(ROOT))

VAULT = ROOT / "tests" / "fixtures" / "vault-synthetic"
ENV = {"HARNESS_MEMORY_MACHINE": "equipo-demo"}
TEXT = "Prefiero respuestas breves con un diagrama de contexto"
SECRET = "gh" + "p_" + "A" * 36  # a synthetic token of a known form, never a real one


def demo() -> list[str]:
    header()
    from harness.mcp.config import LoadedConfig
    from harness.memory.notes import frontmatter_problem, parse_frontmatter
    from harness.storage.database import open_database
    from tests.shell_support import CODE, CountingProvider, ScriptedTerminal, make_conversation

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        base = Path(work)
        vault = base / "vault"
        shutil.copytree(VAULT, vault)
        data = base / "data"
        notes = vault / "Memoria-CC"

        def converse(lines, approvals=(), *, environ=ENV, provider=None):
            conn = open_database(data)
            provider = provider if provider is not None else CountingProvider()
            try:
                terminal = ScriptedTerminal(list(lines), list(approvals))
                conversation, _, _ = make_conversation(
                    conn, data, terminal, provider, vault=vault, environ=environ,
                    mcp_config=lambda: LoadedConfig(None))
                asyncio.run(conversation.run())
            finally:
                conn.close()
            print(terminal.text)
            return terminal.text, provider

        def listed() -> set[str]:
            return {p.name for p in notes.iterdir()}

        def counted(text: str) -> list[int]:
            return [int(line.split(", ")[1].split()[0]) for line in text.splitlines()
                    if line.startswith("context: demo-alpha, ")]

        step("(1) remember -> box -> approve -> one new note; the next question counts it")
        before = listed()
        text, provider = converse(["/new demo-alpha", "primera pregunta", f"/remember {TEXT}",
                                   "segunda pregunta"], [CODE])
        new = listed() - before
        check(len(new) == 1, "the approved note is not exactly one new file")
        (name,) = new
        check(name.startswith("feedback_prefiero-respuestas-breves-") and name.endswith(".md"),
              f"the note has an unexpected name: {name}")
        check("Memory note approval requested" in text and f"| +# {TEXT}" in text,
              "the box did not show the note")
        note = (notes / name).read_text(encoding="utf-8")
        print(f"--- Memoria-CC/{name}\n{note}---")
        frontmatter, _ = parse_frontmatter(note)
        fields = frontmatter.fields
        check(frontmatter_problem(frontmatter, f"Memoria-CC/{name}") is None
              and not frontmatter.yaml_error, "the frontmatter is not valid for the memory")
        check(list(fields)[:6] == ["type", "machine", "created", "updated", "tags",
                                   "description"], "the standard fields are not first, in order")
        check((fields["type"], fields["machine"], fields["tags"], fields["source"],
               fields["origin"]) == ("feedback", "equipo-demo", ("demo-alpha",), "ai-harness",
                                     "owner"), f"unexpected fields: {dict(fields)}")
        first, second = counted(text)
        print(f"notes in the context: {first} before, {second} after")
        check(second == first + 1, "the next question did not count the note")
        check(TEXT in provider.prompts[1] and provider.calls == 2,
              "the note did not go with the next question, or /remember sent something")

        step("(2-NO) a rejected box writes nothing")
        before = listed()
        text, _ = converse(["/remember Otra preferencia sintética"], ["n", "reject"])
        check("not remembered: " in text and listed() == before, "a rejected note was written")

        step("(2-NO) a credential refuses the note, with no box")
        text, _ = converse([f"/remember el token es {SECRET}"], [CODE])
        check("refused: remember: credential_in_note" in text
              and "approval requested" not in text and listed() == before,
              "a note with a credential was shown or written")

        step("(2-NO) without HARNESS_MEMORY_MACHINE nothing is shown or written")
        text, _ = converse([f"/remember {TEXT} otra vez"], [CODE], environ={})
        check("refused: remember: machine_not_set" in text and listed() == before,
              "a note without a machine name was written")

        step("(2-NO) the same note twice is a duplicate; the first is untouched")
        kept = (notes / name).read_bytes()
        text, _ = converse(["/new demo-alpha", f"/remember {TEXT}"], [CODE])
        check("refused: remember: duplicate_memory" in text
              and (notes / name).read_bytes() == kept, "a duplicate was written or replaced")

        step("(2-NO) a reply of the model that says /remember writes nothing")
        text, _ = converse(["dime algo"], [CODE],
                           provider=CountingProvider(answer=f"/remember {TEXT} modelo"))
        check("approval requested" not in text and listed() == before,
              "a reply started a /remember")

        step("(3) the audit: keyed hashes and sizes only")
        conn = sqlite3.connect(data / "harness.sqlite3")
        try:
            found = conn.execute("SELECT state, code, approval FROM memory_notes "
                                 "ORDER BY rowid").fetchall()
            values = [str(v) for row in conn.execute("SELECT * FROM memory_notes")
                      for v in row]
        finally:
            conn.close()
        print(f"memory_notes: {found}")
        check(found == [("applied", "ok", "granted"), ("not_approved", "ok", "rejected"),
                        ("refused", "credential_in_note", "not_asked"),
                        ("refused", "machine_not_set", "not_asked"),
                        ("refused", "duplicate_memory", "not_asked")],
              "the rows do not say what happened")
        check(not any("diagrama" in v or "feedback_" in v or "Memoria-CC" in v or "mem-" in v
                      for v in values), "a row holds a path, an identifier or the text")
    return []


if __name__ == "__main__":
    sys.exit(run(demo))
