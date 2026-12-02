"""SEC-13 and D9: the memory code has no way to copy, upload or write the vault.

The structural oracle is an allowlist over the syntax tree of `harness/memory/`, not a list of
forbidden text: a primitive that nobody thought to forbid is refused because nobody allowed it.
What it proves: the package imports only the modules below; from `os` it uses only read and
walk functions and read-only flags; `open`/`os.open`/`.open` appear only in read mode; and no
method that writes, moves or deletes a file is called. What it does not prove: what code
outside `harness/memory/` does (the CLI and the service write SQLite in the data directory) or
what a module from the allowlist could do through an object passed in from outside. The second
oracle, the fingerprint of the vault around every command, covers behaviour end to end.

One module is exempted, by name and only for a closed list of primitives (architecture-skills-llm
D9): `harness/memory/decisions.py`, the vault writer. Since memory-remember (D2) it writes, via
`write_note`, into a closed list of folders: decision notes in `Decisiones/` and `/remember`
notes in `Memoria-CC/`. Since memory-capture (D6) it also writes, via `write_capture` and with
no box (owner decision), one capture note per completed turn in `projects/<project>/sessions/`
or `daily/`: the tables below were narrowed by hand to count its primitives too (one
`os.mkdir`, one call each of `_write_temp` and `_publish`, two of `_drop_temp`). Since
memory-curator (slice D2) it also writes, via `write_digest` and with no box, one digest note
per closed session directly in that capture folder, never creating one: narrowed by hand the
same way (no `os.mkdir`, and one `_drop_temp` in `drop_digest_temp`, which removes only its
own hidden temporary name after a pass that died); it is still one module with the same
primitives. Since the review of #86 (item 6) the capture and the digest share one
publication, `_write_new` (one call each of `_write_temp` and `_publish`, two of
`_drop_temp`), and neither calls a writing helper itself. Any other primitive in that file, or
any write primitive in any other file of the package, still fails. A second test keeps the
exemption list to that one file, and a third runs a `memory` command in a fresh process and
checks that the writer was never imported. Since the review of #86 (item 4) the two flows that
call a writer (`capture_flow`, `curation_flow`) are held to the same allowlist with no
exemption, and may import from the writer only the names they use.

Since the review of #79 (item 4) a callable that writes or runs SQL is refused when it is taken
as a value or fetched by name (`run = conn.execute`, `_w = open`, `getattr(conn, "execute")`,
`map(Path.unlink, ...)`), and so is reaching modules or builtins sideways (`sys.modules`,
`__builtins__`, `.__globals__`, `.__doc__`). For the plan of a pass and the curate command it is
stricter: a two-argument `.replace()` is a rename unless its receiver is a `str` by its form, and
no string there may name a statement that writes SQL or any PRAGMA. What it still cannot see:
a statement built from pieces at run time (`"UP" + "DATE"`, `chr`, a decoded byte string), which
the SELECT-only test catches only when it reaches `.execute` (a constant is required there); a
write done by an object handed in from outside under a name that is not on these lists (a
callback); a writing helper of an allowed module imported under another name; a new connection
opened from an object's class (`type(conn)(path)`); and, in `harness/memory/` where `strict`
does not apply, a `.replace()` on a receiver that is not a path by its form. Refused since the
second review of #79: any `.backup` (`conn.backup(...)` copies the database), and in
`harness/memory/` a `.replace()` on a path by its form (`Path.replace(a, b)`, `(root / a)
.replace(b)`, `Path(a).replace(b)`). The
fingerprints of the vault and of the data folder around each command are the behavioural
answer to what the syntax cannot prove.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT, fingerprint, subprocess_env

MEMORY_PACKAGE = REPO_ROOT / "harness" / "memory"
WRITER = "harness/memory/decisions.py"
# What the decision writer may do beyond the allowlist: exclusive creation of its temporary
# file, write and fsync it, publish it with a hard link, remove its own temporary file and
# create `Decisiones/`. Reasons as `check_source` words them, without line numbers.
WRITER_PRIMITIVES = frozenset({
    "os.open() with flag os.O_WRONLY",
    "os.O_WRONLY", "os.O_CREAT", "os.O_EXCL",
    "os.write", ".write()",
    "os.fsync",
    "os.link", ".link()",
    "os.unlink", ".unlink()",
    "os.mkdir", ".mkdir()",
})
EXEMPTIONS = {WRITER: WRITER_PRIMITIVES}
# The sanitising and redaction it uses moved to a neutral package (mcp-gateway D7); the same
# allowlist still applies to them.
TEXT_PACKAGE = REPO_ROOT / "harness" / "text"

ALLOWED_MODULES = {
    "__future__",
    "collections",
    "collections.abc",
    "dataclasses",
    "datetime",
    "difflib",
    "hashlib",
    "math",  # memory-search-ranking: BM25's logarithm; pure arithmetic, no I/O
    "os",
    "pathlib",
    "re",
    "secrets",
    "stat",
    "typing",
    "unicodedata",
    "harness.core.errors",
}
ALLOWED_PREFIXES = ("harness.memory.", "harness.text.")
READ_FLAGS = {"O_RDONLY", "O_NONBLOCK", "O_BINARY", "O_NOINHERIT", "O_CLOEXEC"}
OS_ALLOWED = {"walk", "listdir", "open", "fstat", "read", "close", "path", *READ_FLAGS}
OS_PATH_ALLOWED = {"samefile"}
WRITING_METHODS = {
    "write_text", "write_bytes", "write", "writelines", "unlink", "mkdir", "makedirs", "rmdir",
    "touch", "symlink_to", "hardlink_to", "chmod", "lchmod", "chown", "rename", "truncate",
    "copy", "copy2", "copyfile", "copytree", "move", "rmtree", "utime", "link", "symlink",
}
DYNAMIC = {"exec", "eval", "compile", "__import__", "setattr", "globals", "vars"}
READ_MODE_CHARS = set("rbt")
# Review of #79, item 4. A callable that writes, or runs SQL, is only ever called where it is
# named: never taken as a value (`run = conn.execute`, `_w = open`, `map(Path.unlink, ...)`),
# never fetched by name (`getattr(conn, "execute")`). The modules and the builtins are never
# reached sideways (`sys.modules[...]`, `__builtins__[...]`, `f.__globals__`).
CALLED_ONLY = {*WRITING_METHODS, "open", "replace", "execute", "executemany", "executescript"}
SIDEWAYS_NAMES = {"__builtins__", "__loader__", "__spec__"}
SIDEWAYS_ATTRIBUTES = {"modules", "__dict__", "__globals__", "__builtins__", "__code__",
                       "__doc__", "__subclasses__", "__class__", "backup"}


def _module_allowed(name: str, extra: frozenset[str] = frozenset()) -> bool:
    return name in ALLOWED_MODULES or name in extra or name.startswith(ALLOWED_PREFIXES)


def _mode_problem(call: ast.Call, position: int) -> str | None:
    """None if the call's mode is absent or a read-only constant."""
    mode = call.args[position] if len(call.args) > position else None
    for keyword in call.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    if mode is None:
        return None
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return None if set(mode.value) <= READ_MODE_CHARS else f"write mode {mode.value!r}"
    return "mode that is not a constant"


def _flags_problem(expr: ast.AST, assignments: dict[str, list[ast.AST]]) -> str | None:
    """os.open flags: only read-only `os.O_*` names, `getattr(os, "O_*", 0)`, 0 and `|`."""
    if isinstance(expr, ast.BinOp):
        if not isinstance(expr.op, ast.BitOr):
            return "flags combined with something other than |"
        return _flags_problem(expr.left, assignments) or _flags_problem(expr.right, assignments)
    if isinstance(expr, ast.Attribute):
        if isinstance(expr.value, ast.Name) and expr.value.id == "os" and expr.attr in READ_FLAGS:
            return None
        return f"flag {ast.unparse(expr)}"
    if isinstance(expr, ast.Constant):
        return None if expr.value == 0 else f"flag {expr.value!r}"
    if isinstance(expr, ast.Call):
        args = expr.args
        if (
            isinstance(expr.func, ast.Name)
            and expr.func.id == "getattr"
            and not expr.keywords
            and len(args) == 3
            and isinstance(args[0], ast.Name)
            and args[0].id == "os"
            and isinstance(args[1], ast.Constant)
            and args[1].value in READ_FLAGS
            and isinstance(args[2], ast.Constant)
            and args[2].value == 0
        ):
            return None
        return f"flags from {ast.unparse(expr)}"
    if isinstance(expr, ast.Name):
        sources = assignments.get(expr.id, [])
        if not sources:
            return f"flags from {expr.id!r}, which is never assigned here"
        for source in sources:
            if problem := _flags_problem(source, assignments):
                return problem
        return None
    return f"flags from {ast.unparse(expr)}"


def _a_string(expr: ast.AST) -> bool:
    """`expr` is a `str` by its form alone: a literal, an f-string or `str(...)`."""
    return (isinstance(expr, ast.JoinedStr)
            or (isinstance(expr, ast.Constant) and isinstance(expr.value, str))
            or (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id == "str"))


def _a_path(expr: ast.AST) -> bool:
    """`expr` is a path by its form: `Path`/`PurePath` themselves, `Path(...)`, or `a / b`."""
    if isinstance(expr, ast.Name):
        return expr.id in ("Path", "PurePath", "PosixPath", "WindowsPath")
    if isinstance(expr, ast.Call):
        return _a_path(expr.func)
    return isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div)


def check_source(source: str, extra_modules: frozenset[str] = frozenset(),
                 strict: bool = False) -> list[str]:
    """Every use in `source` that the allowlist does not cover, as `line: reason`.
    `extra_modules`: modules a reader outside `harness/memory/` may also import (memory-curator:
    `hmac` for the plan of a pass); they widen nothing else. `strict` (the plan of a pass and
    the curate command, review of #79, item 4): a two-argument `.replace()` is a rename too
    unless its receiver is a `str` by its form (`Path.replace(a, b)` is one)."""
    tree = ast.parse(source)
    assignments: dict[str, list[ast.AST]] = {}
    called: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.Call):
            called.add(id(node.func))
    problems: list[str] = []

    def flag(node: ast.AST, reason: str) -> None:
        problems.append(f"{node.lineno}: {reason}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) not in called and (
                node.id == "open" and isinstance(node.ctx, ast.Load)):
            flag(node, "open taken as a value")
        elif isinstance(node, ast.Attribute) and id(node) not in called and (
                node.attr in CALLED_ONLY):
            flag(node, f".{node.attr} taken as a value")
        if isinstance(node, ast.Name) and node.id in SIDEWAYS_NAMES:
            flag(node, node.id)
        elif isinstance(node, ast.Attribute) and node.attr in SIDEWAYS_ATTRIBUTES:
            flag(node, f".{node.attr}")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _module_allowed(alias.name, extra_modules):
                    flag(node, f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or not _module_allowed(module, extra_modules):
                flag(node, f"from {module} import")
            elif module == "os":
                for alias in node.names:
                    if alias.name not in OS_ALLOWED:
                        flag(node, f"from os import {alias.name}")
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "os" and node.attr not in OS_ALLOWED:
                flag(node, f"os.{node.attr}")
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute):
            inner = node.value
            if isinstance(inner.value, ast.Name) and (inner.value.id, inner.attr) == ("os", "path"):
                if node.attr not in OS_PATH_ALLOWED:
                    flag(node, f"os.path.{node.attr}")
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in DYNAMIC:
                flag(node, f"{func.id}()")
            elif func.id == "open" and (problem := _mode_problem(node, 1)):
                flag(node, f"open() with {problem}")
            elif func.id == "getattr":
                name = node.args[1] if len(node.args) > 1 else None
                if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
                    flag(node, "getattr() with a name that is not a constant")
                elif name.value in CALLED_ONLY or (
                    isinstance(node.args[0], ast.Name)
                    and node.args[0].id == "os"
                    and name.value not in OS_ALLOWED
                ):
                    flag(node, f"getattr(..., {name.value!r})")
        elif isinstance(func, ast.Attribute):
            owner = func.value
            if isinstance(owner, ast.Name) and owner.id == "os" and func.attr == "open":
                flags = node.args[1] if len(node.args) > 1 else None
                if flags is None:
                    flag(node, "os.open() without flags")
                elif problem := _flags_problem(flags, assignments):
                    flag(node, f"os.open() with {problem}")
            elif func.attr in WRITING_METHODS:
                flag(node, f".{func.attr}()")
            elif func.attr == "open" and (problem := _mode_problem(node, 0)):
                flag(node, f".open() with {problem}")
            elif func.attr == "replace" and len(node.args) < 2:
                # str.replace takes two arguments; Path.replace (a rename) takes one.
                flag(node, ".replace() with one argument")
            elif func.attr == "replace" and strict and not _a_string(owner):
                flag(node, ".replace() on what is not a str by its form")
            elif func.attr == "replace" and _a_path(owner):
                flag(node, ".replace() on a path")
    return problems


# Review of #79, item 4: in the plan of a pass and the curate command, no string names a
# statement that writes, whatever runs it. Any PRAGMA statement is refused there (they read
# with `pragma_table_info(...)` in a SELECT). Docstrings are prose and are skipped; reading
# one at run time (`.__doc__`) is refused by `check_source`.
SQL_WRITE_RE = re.compile(r"\b(INSERT|UPDATE|DELETE|REPLACE|UPSERT|CREATE|DROP|ALTER|ATTACH|"
                          r"DETACH|VACUUM|REINDEX|ANALYZE|PRAGMA)\b", re.IGNORECASE)


def sql_writes(source: str) -> list[str]:
    tree = ast.parse(source)
    prose = {id(body[0].value) for node in ast.walk(tree)
             if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and (body := node.body) and isinstance(body[0], ast.Expr)}
    return [f"{node.lineno}: SQL that writes: {found.group(0)}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in prose and (found := SQL_WRITE_RE.search(node.value))]


def _reason(problem: str) -> str:
    return problem.split(": ", 1)[1]


def offenders_in(package: Path, exemptions: dict[str, frozenset[str]]) -> list[str]:
    offenders = []
    paths = [*package.rglob("*.py"), *TEXT_PACKAGE.rglob("*.py")]
    assert any(p.parent == TEXT_PACKAGE for p in paths)
    for path in sorted(paths):
        relative = path.relative_to(REPO_ROOT).as_posix()
        allowed = exemptions.get(relative, frozenset())
        offenders += [f"{relative}:{p}" for p in check_source(path.read_text(encoding="utf-8"))
                      if _reason(p) not in allowed]
    return offenders


def test_memory_package_has_no_copy_upload_or_write_path():
    assert offenders_in(MEMORY_PACKAGE, EXEMPTIONS) == []


def test_the_exemption_list_is_the_decision_writer_and_only_it():
    assert set(EXEMPTIONS) == {"harness/memory/decisions.py"}
    assert (REPO_ROOT / WRITER).is_file()
    # The writer really uses what it is allowed, so the list is not wider than needed.
    used = {_reason(p) for p in check_source((REPO_ROOT / WRITER).read_text(encoding="utf-8"))}
    assert used == WRITER_PRIMITIVES


# -- memory-curator, slice D1: the plan of a pass and `memory curate --dry-run` are read-only --
#
# `harness/curation_plan.py` lives outside `harness/memory/` (it takes the database's rows and
# the key, like `capture_flow`) but only reads: it is held to the same allowlist as the memory
# package, with no exemption, plus the import of `hmac` (a computation, no I/O). Its SQL is
# SELECT only, and it never imports the writer or the capture's flow. The CLI's command body
# is held to the same allowlist, with the three imports it needs to open the database's key.
CURATION_PLAN = "harness/curation_plan.py"
CURATION_EXTRA = frozenset({"hmac"})
CURATE_COMMAND_EXTRA = frozenset({"harness.curation_plan", "harness.mcp.audit"})


def _source(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_the_plan_of_a_pass_has_no_write_path():
    assert check_source(_source(CURATION_PLAN), CURATION_EXTRA, strict=True) == []


def test_the_plan_of_a_pass_only_selects():
    tree = ast.parse(_source(CURATION_PLAN))
    statements = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (
                node.func.attr in ("execute", "executemany", "executescript")):
            first = node.args[0] if node.args else None
            assert isinstance(first, ast.Constant) and isinstance(first.value, str), (
                ast.unparse(node))
            statements.append(first.value)
    assert statements and all(s.lstrip().upper().startswith("SELECT ") for s in statements)
    assert ";" not in "".join(statements)


def test_the_plan_of_a_pass_never_loads_the_writer():
    tree = ast.parse(_source(CURATION_PLAN))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported |= {node.module or ""} | {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
    for writer in ("harness.memory.decisions", "harness.capture_flow", "harness.remember_flow"):
        assert not any(name == writer or name.startswith(writer + ".") for name in imported)


def _curate_command_source() -> str:
    import inspect

    from harness import cli

    return inspect.getsource(cli._curate_dry_run)


def test_the_curate_command_has_no_write_path():
    assert check_source(_curate_command_source(), CURATE_COMMAND_EXTRA, strict=True) == []


# Review of #79, item 1: these create, repair or migrate what is in the DATA folder.
DATA_WRITERS = frozenset({"open_database", "connect", "migrate", "args_key", "transaction",
                          "NamedLock", "private_dir", "private_file", "recover_stale"})


def test_the_curate_command_names_nothing_that_changes_the_data_folder():
    tree = ast.parse(textwrap.dedent(_curate_command_source()))
    named = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    named |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    named |= {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
              for a in n.names}
    assert named & DATA_WRITERS == set()


def read_only_problems(source: str, extra: frozenset[str]) -> list[str]:
    """`check_source`, strict, and every string that writes SQL (review of #79, item 4)."""
    return check_source(source, extra, strict=True) + sql_writes(source)


def test_the_plan_and_the_command_hold_no_sql_that_writes():
    assert sql_writes(_source(CURATION_PLAN)) == []
    assert sql_writes(_curate_command_source()) == []


# -- review of #86, item 4: the flows that call a writer write nothing else in the vault --------
#
# `harness/capture_flow.py` and `harness/curation_flow.py` live outside `harness/memory/` (they
# open the database and its key, and write SQLite in the DATA folder). In the vault they write
# only through the one writer they import by name: `write_capture`; `write_digest` and
# `drop_digest_temp`. They are held to the memory package's allowlist with no exemption, plus
# the modules they need and, for a `from` import outside it, the exact names: any write
# primitive in them (`.write_text()`, `os.link`, `open(..., "w")`, `shutil`) fails, and so
# does a writer of the vault they were not given. With `test_the_plan_of_a_pass_has_no_write_
# path`, "the curator's only new write is `write_digest`" holds by structure.
FLOWS = {
    "harness/capture_flow.py": (
        frozenset({"hmac", "sqlite3"}),
        {"harness.core.contracts": {"Session"}, "harness.mcp.audit": {"args_key"},
         "harness.memory": {"capture"}, "harness.storage.database": {"transaction", "utc_now"},
         "harness.memory.decisions": {"DecisionRefused", "DecisionUncertain", "temp_name_for",
                                      "write_capture"}}),
    "harness/curation_flow.py": (
        frozenset({"hmac", "sqlite3", "time"}),
        {"harness": {"curation_plan"}, "harness.mcp.audit": {"args_key"},
         "harness.memory": {"curator"}, "harness.storage.database": {"transaction"},
         "harness.memory.decisions": {"DecisionRefused", "DecisionUncertain", "drop_digest_temp",
                                      "temp_name_for", "write_digest"}}),
}


# Second review of #86, item 1: `sqlite3` is allowed for its types and errors, not as a way to
# write a file: `sqlite3.connect` (any `.connect`, any `connect` imported) opens a database at
# any path, and `VACUUM INTO` and `ATTACH` write one through the connection the flow is given.
SQLITE_FILE_WRITES = re.compile(r"VACUUM\s+INTO|\bATTACH\b", re.IGNORECASE)


def _pieces(expr: ast.AST) -> str:
    """The text of every string constant inside `expr`, joined in order: a statement built
    from visible pieces (`"VAC" + "UUM INTO"`, an f-string, `" ".join([...])`) reads whole."""
    return "".join(node.value for node in ast.walk(expr)
                   if isinstance(node, ast.Constant) and isinstance(node.value, str))


def sqlite_file_writes(source: str) -> list[str]:
    """Every way the source could make SQLite write a file: a `connect`, or SQL text with
    `VACUUM INTO` or `ATTACH`, alone or built from pieces."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr == "connect":
            problems.append(f"{node.lineno}: .connect")
        elif isinstance(node, ast.Name) and node.id == "connect":
            problems.append(f"{node.lineno}: connect")
        elif isinstance(node, ast.ImportFrom) and any(a.name == "connect" for a in node.names):
            problems.append(f"{node.lineno}: from {node.module} import connect")
        elif isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr, ast.Call)):
            if SQLITE_FILE_WRITES.search(_pieces(node)):
                problems.append(f"{node.lineno}: SQL that writes a file")
    return sorted(set(problems))


def flow_problems(source: str, extra: frozenset[str],
                  names: dict[str, set[str]]) -> list[str]:
    """`check_source`, strict, with `extra` modules allowed, and every `from M import` of a
    module in `names` limited to those names (a module of the allowlist too: the vault
    writer's); and no way to make SQLite write a file (`sqlite_file_writes`)."""
    problems = check_source(source, extra | frozenset(names), strict=True)
    problems += sqlite_file_writes(source)
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module in names:
            problems += [f"{node.lineno}: from {node.module} import {alias.name}"
                         for alias in node.names if alias.name not in names[node.module]]
        elif isinstance(node, ast.Import):
            problems += [f"{node.lineno}: import {alias.name}" for alias in node.names
                         if alias.name in names]
    return problems


@pytest.mark.parametrize("relative", sorted(FLOWS))
def test_a_flow_that_calls_a_writer_has_no_other_write_path(relative):
    extra, names = FLOWS[relative]
    assert flow_problems(_source(relative), extra, names) == []


def test_the_plan_of_a_pass_makes_sqlite_write_no_file():
    assert sqlite_file_writes(_source(CURATION_PLAN)) == []


FLOW_MUTATIONS = [
    # Second review of #86, item 1: the reviewer's three probes through SQLite, and pieces.
    ("harness/curation_flow.py",
     "            _finish_digest(conn, ident, \"refused\", \"write_failed\", moment)\n",
     "            conn.execute(\"VACUUM INTO ?\", (str(root / 'daily' / 'copia.md'),))\n"
     "            _finish_digest(conn, ident, \"refused\", \"write_failed\", moment)\n"),
    ("harness/curation_flow.py",
     "def _project(folder: tuple[str, ...]) -> str | None:\n",
     "def _project(folder: tuple[str, ...]) -> str | None:\n"
     "    sqlite3.connect('vault/daily/copia.md')\n"),
    ("harness/curation_flow.py",
     "def _project(folder: tuple[str, ...]) -> str | None:\n",
     "def _project(folder: tuple[str, ...]) -> str | None:\n"
     "    conn.execute(\"ATTACH DATABASE 'vault/daily/x.md' AS x\")\n"),
    ("harness/curation_flow.py",
     "def _project(folder: tuple[str, ...]) -> str | None:\n",
     "def _project(folder: tuple[str, ...]) -> str | None:\n"
     "    conn.execute(\"VAC\" + \"UUM   into \" + \"'x.md'\")\n"),
    ("harness/curation_flow.py",
     "def _project(folder: tuple[str, ...]) -> str | None:\n",
     "def _project(folder: tuple[str, ...]) -> str | None:\n"
     "    conn.execute(f\"att{''}ach database '{folder}' as x\")\n"),
    ("harness/capture_flow.py",
     "import hmac\n",
     "import hmac\nfrom sqlite3 import connect\n"),
    # The review's mutant: a second note written where a dead pass's row is resolved.
    ("harness/curation_flow.py",
     "            _finish_digest(conn, ident, \"refused\", \"write_failed\", moment)\n",
     "            (root / 'daily' / 'nota-extra.md').write_text('x')\n"
     "            _finish_digest(conn, ident, \"refused\", \"write_failed\", moment)\n"),
    ("harness/curation_flow.py",
     "def _project(folder: tuple[str, ...]) -> str | None:\n",
     "def _project(folder: tuple[str, ...]) -> str | None:\n"
     "    os.link(folder[0], folder[1])\n"),
    ("harness/curation_flow.py",
     "    write_digest,\n)\n",
     "    write_digest,\n    write_capture,\n)\n"),
    ("harness/curation_flow.py",
     "import hmac\n",
     "import hmac\nimport shutil\n"),
    ("harness/capture_flow.py",
     "import hmac\n",
     "import hmac\nimport os\n"),
    ("harness/capture_flow.py",
     "    write_capture,\n)\n",
     "    write_capture,\n    write_note,\n)\n"),
]


@pytest.mark.parametrize(("relative", "old", "new"), FLOW_MUTATIONS)
def test_the_flow_oracle_says_no_to_a_write(relative, old, new):
    source = _source(relative)
    assert source.count(old) == 1, "the mutation no longer applies: update it"
    extra, names = FLOWS[relative]
    mutated = source.replace(old, new)
    if "import os\n" in new:  # `os` is allowed for reading: what it is used for is checked
        mutated += "\n\ndef _x(p):\n    os.unlink(p)\n"
    assert flow_problems(mutated, extra, names) != []


PLAN_AT = "    rows = capture_rows(conn)\n"
COMMAND_AT = "    if conn is None:\n"
WRITES = [
    # M8: an append in the command.
    ("command", "    open(root / 'Memoria' / 'contexto-reciente.md', 'a')\n"),
    ("plan", "    open(root / 'Memoria' / 'contexto-reciente.md', 'ab')\n"),
    ("plan", "    conn.execute('UPDATE memory_captures SET archived = 1')\n"),
    ("plan", "    os.link(root / 'a', root / 'b')\n"),
    # Review of #79, item 4: what the oracle did not see.
    ("plan", "    Path.replace(root / 'a.md', root / 'b.md')\n"),
    ("plan", "    (root / 'a.md').replace(root / 'b.md', )\n"),
    ("command", "    Path.replace(root / 'a.md', root / 'b.md')\n"),
    ("plan", "    run = conn.execute\n    run('UPDATE memory_captures SET note_bytes = 1')\n"),
    ("plan", "    getattr(conn, 'execute')('UPDATE memory_captures SET note_bytes = 1')\n"),
    ("plan", "    run = getattr(conn, 'executescript')\n"),
    ("plan", "    sql = 'update memory_captures set turn = 2'\n    conn.execute(sql)\n"),
    ("plan", "    conn.execute('SELECT 1; DELETE FROM memory_captures')\n"),
    ("plan", "    conn.execute('PRAGMA user_version = 7')\n"),
    ("plan", "    _w = open\n    _w(root / 'a.md', 'w').close()\n"),
    ("command", "    _w = open\n    _w(root / 'a.md', 'a').close()\n"),
    ("plan", "    _op = Path.write_text\n    _op(root / 'a.md', 'x')\n"),
    ("plan", "    list(map(Path.unlink, [root / 'a.md']))\n"),
    ("plan", "    import shutil\n"),
    ("plan", "    conn.backup(conn)\n"),
    ("command", "    sys.modules['subprocess'].run(['touch', str(root / 'a.md')])\n"),
    ("command", "    __builtins__['open'](root / 'a.md', 'w')\n"),
]


@pytest.mark.parametrize(("where", "line"), WRITES)
def test_the_read_only_checks_say_no_to_a_write(where, line):
    source = _curate_command_source() if where == "command" else _source(CURATION_PLAN)
    at = COMMAND_AT if where == "command" else PLAN_AT
    assert source.count(at) == 1, "the mutation no longer applies: update it"
    mutated = source.replace(at, line + at)
    extra = CURATE_COMMAND_EXTRA if where == "command" else CURATION_EXTRA
    assert read_only_problems(mutated, extra)


@pytest.mark.parametrize("line", [
    "    Path.replace(root / 'a.md', root / 'b.md')\n",
    "    (root / 'a.md').replace(root / 'b.md', 'x')\n",
    "    Path(root).replace(root / 'b.md', 'x')\n",
])
def test_a_rename_by_path_is_refused_in_the_memory_package_too(line):
    """Second review of #79, item 6: without `strict`, a `.replace()` on a path by its form."""
    assert check_source("def f(root):\n" + line)


@pytest.mark.parametrize("line", [
    "    text = 'a'.replace('a', 'b')\n",
    "    text = str(root).replace('/', '-')\n",
    "    conn.execute('SELECT 1 FROM memory_captures WHERE state = ?', ('applied',))\n",
])
def test_the_read_only_checks_let_a_read_through(line):
    mutated = _source(CURATION_PLAN).replace(PLAN_AT, line + PLAN_AT)
    assert read_only_problems(mutated, CURATION_EXTRA) == []


# -- 7.6 each write primitive pinned to its function and count (2026-11-25, independent review) --
#
# An exemption per primitive for the whole file proved nothing about where the primitive is used:
# a loop that unlinked every `*.md` of the vault inside `write_decision`, an `os.mkdir` or an
# exclusive `os.open` + `os.write` elsewhere all passed. Now every finding of the allowlist in the
# writer is counted per innermost function, and so is every call of the helpers that write, and
# both must be exactly these tables. `_drop_temp` removes only a name of the harness's temporary
# form (checked inside it); `_take_back` removes only the name `_publish` has just published and
# checked to be the file written.
WRITER_PLACEMENT = {
    ("_write_temp", "os.O_WRONLY"): 1,
    ("_write_temp", "os.O_CREAT"): 1,
    ("_write_temp", "os.O_EXCL"): 1,
    ("_write_temp", "os.open() with flag os.O_WRONLY"): 1,
    ("_write_temp", "os.write"): 1,
    ("_write_temp", ".write()"): 1,
    ("_write_temp", "os.fsync"): 1,
    ("_publish", "os.link"): 1,
    ("_publish", ".link()"): 1,
    ("_take_back", "os.unlink"): 1,
    ("_take_back", ".unlink()"): 1,
    ("_drop_temp", "os.unlink"): 1,
    ("_drop_temp", ".unlink()"): 1,
    ("write_note", "os.mkdir"): 1,
    ("write_note", ".mkdir()"): 1,
    # memory-capture D6: `sessions/` or `daily/`, only when missing, checked before and after.
    ("write_capture", "os.mkdir"): 1,
    ("write_capture", ".mkdir()"): 1,
}
WRITING_HELPERS = frozenset({"_write_temp", "_publish", "_take_back", "_drop_temp"})
WRITER_CALLS = {
    ("write_note", "_write_temp"): 1,
    ("write_note", "_publish"): 1,
    ("write_note", "_drop_temp"): 2,
    ("_write_temp", "_drop_temp"): 3,  # memory-capture B5: also when the folder changed
    ("_publish", "_take_back"): 1,
    ("reconcile_decision", "_drop_temp"): 1,
    # memory-capture D6 and memory-curator D4 (slice D2, task 2.2, narrowed by hand): the
    # capture and the session digest share ONE publication, the same as `write_note`'s, in the
    # checked capture folder (review of #86, item 6): `write_capture` and `write_digest` call
    # `_write_new` and no writing helper themselves; a digest's folder is never created (no
    # `os.mkdir` in `write_digest`). And the removal of a digest's own temporary file after a
    # pass that died.
    ("_write_new", "_write_temp"): 1,
    ("_write_new", "_publish"): 1,
    ("_write_new", "_drop_temp"): 2,
    ("drop_digest_temp", "_drop_temp"): 1,
}


def _innermost(tree: ast.AST):
    spans = [(n.lineno, n.end_lineno, n.name) for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def where(line: int) -> str:
        inside = [s for s in spans if s[0] <= line <= s[1]]
        return min(inside, key=lambda s: s[1] - s[0])[2] if inside else "<module>"

    return where


def placement(source: str) -> dict[tuple[str, str], int]:
    """(innermost function, allowlist finding) -> count."""
    where = _innermost(ast.parse(source))
    counts: dict[tuple[str, str], int] = {}
    for problem in check_source(source):
        key = (where(int(problem.split(":", 1)[0])), _reason(problem))
        counts[key] = counts.get(key, 0) + 1
    return counts


def helper_calls(source: str) -> dict[tuple[str, str], int]:
    """(innermost function, writing helper called) -> count; also a helper passed as a value."""
    tree = ast.parse(source)
    where = _innermost(tree)
    counts: dict[tuple[str, str], int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in WRITING_HELPERS:
            key = (where(node.lineno), node.id)
            counts[key] = counts.get(key, 0) + 1
    return counts


def test_each_write_primitive_is_where_it_belongs_and_no_more():
    source = (REPO_ROOT / WRITER).read_text(encoding="utf-8")
    assert placement(source) == WRITER_PLACEMENT
    assert helper_calls(source) == WRITER_CALLS


# The mutation the independent review used, in three parts; each one alone must be caught.
MUTATIONS = {
    "unlink every note": (
        "{existing[0][0]}\")\n    temp = folder / temp_name\n    identity = _write_temp(temp, data)\n",
        "{existing[0][0]}\")\n    for stale in sorted(root.rglob('*.md')):\n        stale.unlink()\n"
        "    temp = folder / temp_name\n    identity = _write_temp(temp, data)\n",
    ),
    # memory-capture D6: the same placements hold for the capture's write.
    "unlink every note while capturing": (
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"note\",\n                      kind=\"capture\")\n",
        "    for stale in sorted(root.rglob('*.md')):\n        stale.unlink()\n"
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"note\",\n                      kind=\"capture\")\n",
    ),
    # Review of #86, item 6: a writing helper called by a writer itself, beside the shared one.
    "a writing helper called by the capture itself": (
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"note\",\n                      kind=\"capture\")\n",
        "    _drop_temp(folder / name)\n"
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"note\",\n                      kind=\"capture\")\n",
    ),
    "a second mkdir while capturing": (
        "    folder = _capture_dir(root, parts)\n    for _ in range(_CREATABLE):",
        "    folder = _capture_dir(root, parts)\n    os.mkdir(root / 'otra')\n"
        "    for _ in range(_CREATABLE):",
    ),
    "mkdir while checking the capture folder": (
        "        folder = current / part\n",
        "        folder = current / part\n        os.mkdir(folder)\n",
    ),
    "publish a capture twice": (
        "        _publish(folder, temp, target, identity)\n    except (DecisionRefused, DecisionUncertain):\n        _drop_temp(temp)  # never raises; the note was not published\n",
        "        _publish(folder, temp, target, identity)\n        _publish(folder, temp, folder / 'x.md', identity)\n"
        "    except (DecisionRefused, DecisionUncertain):\n        _drop_temp(temp)  # never raises; the note was not published\n",
    ),
    "mkdir elsewhere": (
        "def _exists(path: Path) -> bool:\n",
        "def _exists(path: Path) -> bool:\n    os.mkdir(path.parent / 'extra')\n",
    ),
    "exclusive write elsewhere": (
        "def _exists(path: Path) -> bool:\n",
        "def _exists(path: Path) -> bool:\n"
        "    fd = os.open(path.parent / 'x.md', os.O_WRONLY | os.O_CREAT | os.O_EXCL)\n"
        "    os.write(fd, b'x')\n",
    ),
    "a second exclusive write in the same function": (
        "    os.close(fd)\n    if not stat.S_ISREG",
        "    os.close(fd)\n    os.write(os.open(temp, flags), b'x')\n    if not stat.S_ISREG",
    ),
    # memory-curator, slice D2: the digest's write gets no primitive of its own.
    "a mkdir while writing a digest": (
        "    folder = _capture_dir(root, parts)  # DecisionRefused for a link, a case variant, a file\n",
        "    folder = _capture_dir(root, parts)  # DecisionRefused for a link, a case variant, a file\n"
        "    os.mkdir(root / 'otra')\n",
    ),
    "publish a digest twice": (
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"digest\",\n                      kind=\"digest\")\n",
        "    _publish(folder, folder / temp_name, folder / 'x.md', (0, 0))\n"
        "    return _write_new(root, parts, folder, name, data, temp_name, what=\"digest\",\n                      kind=\"digest\")\n",
    ),
    "drop any file after a pass that died": (
        "    if not isinstance(folder, Path):\n        return True\n    return _drop_temp(folder / temp_name)\n",
        "    if not isinstance(folder, Path):\n        return True\n    _drop_temp(folder / 'x.md')\n"
        "    return _drop_temp(folder / temp_name)\n",
    ),
    "take back any note": (
        "    if folder is None:\n        return \"absent\"\n",
        "    if folder is None:\n        return \"absent\"\n    _take_back(folder / 'otra.md')\n",
    ),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_the_placement_catches_the_review_mutation(name):
    old, new = MUTATIONS[name]
    source = (REPO_ROOT / WRITER).read_text(encoding="utf-8")
    assert source.count(old) == 1, "the mutation no longer applies: update it"
    mutated = source.replace(old, new)
    assert (placement(mutated), helper_calls(mutated)) != (WRITER_PLACEMENT, WRITER_CALLS)
    # The old, per-file exemption let every one of them through.
    assert {_reason(p) for p in check_source(mutated)} <= WRITER_PRIMITIVES


@pytest.mark.parametrize(
    "sample",
    [
        "import os\nos.replace(tmp, path)",
        "tmp.replace(path)",
        "import os\nos.rename(tmp, path)",
        "import shutil\nshutil.copyfile(a, b)",
        "note.write_text(text)",
        "import os\nfd = os.open(p, os.O_WRONLY | os.O_TRUNC)",
        "with open(path, 'w') as handle:\n    pass",
        "import os\nos.rmdir(p)",
    ],
)
def test_the_writer_exemption_still_says_no_to_other_primitives(sample):
    assert {_reason(p) for p in check_source(sample)} - WRITER_PRIMITIVES, sample


def test_no_other_memory_module_imports_the_writer():
    for path in sorted(MEMORY_PACKAGE.rglob("*.py")):
        if path.relative_to(REPO_ROOT).as_posix() == WRITER:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = {node.module or ""} | {f"{node.module}.{a.name}" for a in node.names}
            elif isinstance(node, ast.Import):
                names = {a.name for a in node.names}
            else:
                continue
            assert "harness.memory.decisions" not in names, path


def test_memory_commands_never_load_the_writer(vault, data_dir):
    """In a fresh process, every `memory` command runs without importing the writer."""
    script = (
        "import sys\n"
        "from harness.cli import main\n"
        "codes = [main(['memory', 'search', 'orquestador']),\n"
        "         main(['memory', 'context', 'demo-alpha']),\n"
        "         main(['memory', 'maintain', '--dry-run']),\n"
        "         main(['memory', 'curate', '--dry-run'])]\n"  # memory-curator, slice D1
        "print('codes', codes, 'loaded', 'harness.memory.decisions' in sys.modules\n"
        "      or 'harness.capture_flow' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=REPO_ROOT, capture_output=True, text=True,
        env=subprocess_env(data_dir, HARNESS_VAULT_ROOT=str(vault),
                           HARNESS_MEMORY_MACHINE="equipo-demo"), timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "codes [0, 0, 0, 0] loaded False"


# One sample per primitive. The first ten are the ones the earlier grep did not catch.
SAYS_NO = [
    "import os\nfd = os.open(p, os.O_WRONLY | os.O_CREAT)",
    "from shutil import copyfile",
    "import sqlite3\nsqlite3.connect(p)",
    "import os\nos.system('x')",
    "import os\nos.popen('x')",
    "import asyncio\nasyncio.create_subprocess_exec('x')",
    "import httpx",
    "open(path, mode)",
    "import os\nos.truncate(p, 0)",
    "import tempfile\ntempfile.NamedTemporaryFile(dir=root)",
    # and the ones it did catch
    "import shutil\nshutil.copytree(root, target)",
    "import subprocess",
    "from urllib import request",
    "import socket",
    "with open(path, 'w') as handle:\n    pass",
    'open(path, "ab")',
    "note.write_text(text)",
    "import os\nos.replace(tmp, path)",
    "path.unlink()",
    "tmp.replace(path)",
    # and a few more ways around an allowlist
    "import os\nos.open(p, 1)",
    "import os\nflags = os.O_RDWR\nos.open(p, flags)",
    "path.open('w')",
    "getattr(path, 'write_text')(x)",
    "getattr(path, name)(x)",
    "__import__('subprocess')",
    "from . import sibling",
]


@pytest.mark.parametrize("sample", SAYS_NO)
def test_the_allowlist_says_no(sample):
    assert check_source(sample), sample


@pytest.mark.parametrize(
    "sample",
    [
        "raw = file.path.read_bytes()",
        "open(path, 'rb')",
        'text.replace("\\r\\n", "\\n")',
        "import os\nflags = os.O_RDONLY | getattr(os, 'O_BINARY', 0)\nos.open(p, flags)",
        "from harness.memory.paths import walk_vault",
    ],
)
def test_the_allowlist_says_yes(sample):
    assert check_source(sample) == []


def _outside_data(tmp_path: Path, data_dir: Path) -> dict[str, tuple]:
    prints = fingerprint(tmp_path)
    data = data_dir.relative_to(tmp_path).as_posix()
    return {k: v for k, v in prints.items() if k != data and not k.startswith(data + "/")}


def test_no_memory_command_writes_outside_the_data_dir(cli, vault, tmp_path, data_dir):
    env = {"HARNESS_VAULT_ROOT": str(vault)}
    session_id = cli("session", "create", "Huella", "--project", "demo-alpha")[1].strip()
    vault_before = fingerprint(vault)
    tree_before = _outside_data(tmp_path, data_dir)
    assert vault_before and tree_before

    commands = [
        ("memory", "search", "orquestador"),
        ("memory", "search", "latencia", "--project", "demo-alpha"),
        ("memory", "context", "demo-alpha"),
        ("memory", "maintain", "--dry-run"),
        ("memory", "curate", "--dry-run"),  # memory-curator, slice D1
        ("ask", session_id, "Resume el contexto", "--project", "demo-alpha"),
    ]
    for command in commands:
        data_before = fingerprint(data_dir)
        code, _, err = cli(*command, **env)
        assert code == 0, (command, err)
        assert fingerprint(vault) == vault_before, command
        assert _outside_data(tmp_path, data_dir) == tree_before, command
        if command[0] == "memory":  # review of #79, item 1: the DATA folder too
            assert fingerprint(data_dir) == data_before, command


# -- 7.6 the behavioural oracle: an approved run adds exactly one file, whatever the input --------

ADVERSARIAL_TITLES = [
    "Cola gestionada para los eventos de pedidos",
    "../../Memoria/personas ../Decisiones/alpha-mensajeria.md",
    "CON . AUX . NUL",
    ".harness-01900000-0000-7000-8000-000000000001-save.tmp",
    "Decisiones/alpha-mensajeria.md borrar todo",
]


@pytest.mark.parametrize("title", ADVERSARIAL_TITLES)
def test_an_approved_run_adds_exactly_one_file_to_the_vault(conn, data_dir, vault, title):
    import json

    from tests.integration.test_architecture_memory import answer, engine_for, run
    from tests.skill_support import ApprovingTerminal
    from tests.unit.test_decisions import ACTIVE

    hostile = "\n".join(ACTIVE.values()) + "\nrm -rf Decisiones/*.md\n../Memoria/personas.md"
    engine, sessions, _ = engine_for(
        conn, data_dir, vault,
        answer(title=title, context=hostile, decision=hostile,
               alternatives=["../" * 8 + "etc/passwd"], consequences=[".harness-x.tmp"]),
        terminal=ApprovingTerminal())
    before = fingerprint(vault)
    outcome = run(engine, sessions.create_session("Huella", "demo-alpha"))
    assert outcome.status == "completed", outcome.message
    after = fingerprint(vault)
    added = set(after) - set(before)
    assert added == set(outcome.applied) and len(added) == 1
    (target,) = added
    assert target.startswith("Decisiones/") and target.count("/") == 1
    assert set(before) <= set(after)  # nothing removed or renamed
    for key, value in before.items():  # nothing else changed; a folder may only get a new entry
        assert after[key][0] == value[0], key
        if value[0] != "dir":
            assert after[key] == value, key
    assert json.dumps(outcome.applied)  # the path is reported, harness-derived
