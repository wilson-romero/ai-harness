"""`workspace check|read|list|write|edit --root <folder>` (workspace-tools B1, workspace-write).

Like `mcp call`, the file's own text goes to stdout, every line after `| `; the harness's lines
(summary, refusal, warning) go to stderr and never hold file text. `write` and `edit` show
their box (the exact diff) on stderr and ask the typed code on the terminal: without an
interactive terminal nothing is written. Exit codes: 0 done, 1 refused or not approved,
2 misuse of the command line.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Mapping
from pathlib import Path

from harness.config import Settings
from harness.mcp.audit import args_key
from harness.mcp.policy import canonical_json
from harness.storage.database import open_database
from harness.text.safe_text import terminal_safe
from harness.workspace.audit import record_call
from harness.workspace.codes import OK, WorkspaceRefused
from harness.workspace.render import prefixed
from harness.workspace.root import check_root
from harness.workspace.rules import FILE_MAX_BYTES
from harness.workspace.tools import (
    LIST_DEFAULT_DEPTH,
    LIST_MAX_DEPTH,
    READ_DEFAULT_LINES,
    READ_MAX_LINES,
    READ_MAX_OUTPUT_BYTES,
    list_folder,
    read_file,
)

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2


def add_workspace_parser(commands: argparse._SubParsersAction) -> None:
    workspace = commands.add_parser(
        "workspace", help="read files inside a work folder you choose (read-only in this build)"
    )
    sub = workspace.add_subparsers(dest="workspace_command", required=True)
    check = sub.add_parser("check", help="say whether a folder is accepted as the work folder")
    check.add_argument("--root", required=True, help="the work folder (an absolute path)")
    read = sub.add_parser("read", help="print lines of one file of the work folder")
    read.add_argument("path", help="relative to the work folder, with / as the separator")
    read.add_argument("--root", required=True, help="the work folder (an absolute path)")
    read.add_argument("--offset", type=int, default=1, help="first line, from 1")
    read.add_argument("--limit", type=int, default=READ_DEFAULT_LINES,
                      help=f"lines to print, at most {READ_MAX_LINES}")
    listing = sub.add_parser("list", help="list a folder of the work folder (no link followed)")
    listing.add_argument("path", nargs="?", default=None, help="relative folder (default: root)")
    listing.add_argument("--root", required=True, help="the work folder (an absolute path)")
    listing.add_argument("--depth", type=int, default=LIST_DEFAULT_DEPTH,
                         help=f"levels to list, at most {LIST_MAX_DEPTH}")
    write = sub.add_parser("write", help="create one NEW file, after you approve its content")
    write.add_argument("path", help="relative to the work folder; its folder must exist")
    write.add_argument("--root", required=True, help="the work folder (an absolute path)")
    write.add_argument("--from", dest="source", required=True,
                       help="a UTF-8 text file with the new content (LF lines, no tabs)")
    edit = sub.add_parser("edit", help="replace one exact block of a file, after you approve "
                                       "its diff")
    edit.add_argument("path", help="relative to the work folder")
    edit.add_argument("--root", required=True, help="the work folder (an absolute path)")
    edit.add_argument("--old", required=True, help="a text file with the lines to replace "
                                                   "(they must appear exactly once)")
    edit.add_argument("--new", required=True, help="a text file with the new lines")
    edit.add_argument("--read-sha256", dest="read_sha256", required=True,
                      help="at least 12 characters of the sha256 that `workspace read` printed")


def _refused(refusal: WorkspaceRefused) -> int:
    detail = f": {refusal.detail}" if refusal.detail else ""
    print(f"error: refused: {refusal.code}{detail}", file=sys.stderr)
    return EXIT_REFUSED


def _shown_path(text: str | None) -> str:
    return terminal_safe(text or ".")[:200]


def run_workspace_command(args: argparse.Namespace,
                          environ: Mapping[str, str] | None = None) -> int:
    environ = os.environ if environ is None else environ
    if args.workspace_command in ("write", "edit"):
        return run_write_command(args, environ)
    if args.workspace_command == "read" and (
        args.offset < 1 or not 1 <= args.limit <= READ_MAX_LINES
    ):
        print(f"error: --offset starts at 1 and --limit is between 1 and {READ_MAX_LINES}",
              file=sys.stderr)
        return EXIT_USAGE
    if args.workspace_command == "list" and not 1 <= args.depth <= LIST_MAX_DEPTH:
        print(f"error: --depth is between 1 and {LIST_MAX_DEPTH}", file=sys.stderr)
        return EXIT_USAGE
    settings = Settings.from_env(environ)
    if args.workspace_command == "check":
        try:
            root = check_root(args.root, data_dir=settings.data_dir, environ=environ)
        except WorkspaceRefused as refusal:
            return _refused(refusal)
        print(f"workspace: accepted {terminal_safe(str(root.path))}", file=sys.stderr)
        return EXIT_OK

    conn = open_database(settings.data_dir)
    try:
        key = args_key(settings.data_dir)
        tool = args.workspace_command
        if tool == "read":
            arguments = {"path": args.path, "offset": args.offset, "limit": args.limit}
        else:
            arguments = {"path": args.path or ".", "depth": args.depth}
        try:
            canonical = canonical_json(arguments)
        except UnicodeEncodeError:  # undecodable command-line bytes: refused below anyway
            canonical = json.dumps(arguments, sort_keys=True).encode("ascii")
        started = time.monotonic()

        def audit(code: str, result_bytes: int | None = None, root_refused: bool = False) -> None:
            record_call(conn, key, tool=tool, canonical_args=canonical, code=code,
                        relative=args.path, result_bytes=result_bytes,
                        duration_ms=int((time.monotonic() - started) * 1000),
                        root_refused=root_refused)

        try:
            root = check_root(args.root, data_dir=settings.data_dir, environ=environ)
        except WorkspaceRefused as refusal:
            audit(refusal.code, root_refused=True)
            return _refused(refusal)
        try:
            if tool == "read":
                result = read_file(root, args.path, args.offset, args.limit)
            else:
                listed = list_folder(root, args.path, args.depth)
        except WorkspaceRefused as refusal:
            audit(refusal.code)
            return _refused(refusal)
        if tool == "read":
            text = "\n".join(prefixed(row) for row in result.rows)
            if text:
                print(text)
            audit(OK, result_bytes=len(text.encode("utf-8")))
            span = f"lines {result.first}-{result.last} of {result.total}" if result.rows \
                else f"no lines of {result.total}"
            print(
                f"read: {_shown_path(result.relative)} {span}, sha256 {result.sha256[:12]}, "
                f"newline {result.newline}, bom {'yes' if result.bom else 'no'}",
                file=sys.stderr,
            )
            if result.output_cut:
                print(f"warning: output cut at {READ_MAX_OUTPUT_BYTES} bytes; continue with "
                      f"--offset {result.last + 1}", file=sys.stderr)
            if result.redactions:
                print(f"warning: {result.redactions} credential(s) masked", file=sys.stderr)
            return EXIT_OK
        text = "\n".join(prefixed(row) for row in listed.rows)
        if text:
            print(text)
        audit(OK, result_bytes=len(text.encode("utf-8")))
        marks = ", ".join(f"{count} {name}" for name, count in sorted(listed.marks.items()))
        print(f"list: {_shown_path(listed.relative)}, {len(listed.rows)} entries"
              f"{', ' + marks if marks else ''}", file=sys.stderr)
        if listed.stopped:
            more = f"more than {listed.missing}" if listed.missing_capped else listed.missing
            print(f"warning: listing stopped at 500 entries; {more} more not listed",
                  file=sys.stderr)
        return EXIT_OK
    finally:
        conn.close()


# -- write and edit (workspace-write D10) --------------------------------------------------------


READ_SHA_PATTERN = r"[0-9a-fA-F]{12,64}"


class _StderrTerminal:
    """The typed code on the terminal, the box on stderr (stdout never holds the diff)."""

    def is_interactive(self) -> bool:
        return sys.stdin.isatty() and sys.stderr.isatty()

    def show(self, text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    def ask(self, question: str) -> str | None:
        print(question, end="", file=sys.stderr, flush=True)
        try:
            return sys.stdin.readline().rstrip("\n") or None
        except KeyboardInterrupt:  # Ctrl+C at the prompt: undecided, nothing is written
            print("", file=sys.stderr)
            return None

    def identity(self) -> str:
        import getpass
        return getpass.getuser()


def _lines_of(path: str) -> list[str]:
    """The lines of a text file the person names (outside the work folder: their own input)."""
    return _read_source(path)[0]


def _read_source(path: str) -> tuple[list[str], bytes]:
    """`_lines_of`, with the file's bytes (what a refusal of its line ends says)."""
    from harness.workspace.write import view_lines
    try:
        raw = Path(path).read_bytes()
    except OSError:
        raise _Usage(f"the file {terminal_safe(path)[:200]} cannot be read") from None
    if len(raw) > FILE_MAX_BYTES:
        raise _Usage(f"the file {terminal_safe(path)[:200]} is over {FILE_MAX_BYTES} bytes")
    try:
        return view_lines(raw.decode("utf-8")), raw
    except UnicodeDecodeError:
        raise _Usage(f"the file {terminal_safe(path)[:200]} is not UTF-8") from None


class _Usage(Exception):
    pass


def run_write_command(args: argparse.Namespace, environ: Mapping[str, str],
                      terminal=None) -> int:
    from harness.skills.config import load_skill_settings
    from harness.workspace.audit import WriteCall
    from harness.workspace.server import folder_hmac
    from harness.workspace.write import LINE_ENDS_LEAD, CitedRead, Reads, line_end_detail
    from harness.workspace.write_flow import Asker, outcome_line, run_change

    tool = args.workspace_command
    try:
        if tool == "write":
            lines, raw = _read_source(args.source)
            arguments = {"path": args.path, "lines": lines}
        else:
            if not re.fullmatch(READ_SHA_PATTERN, args.read_sha256):
                raise _Usage("--read-sha256 takes 12 to 64 hexadecimal characters, from what "
                             "`workspace read` printed")
            lines, raw = _read_source(args.new)
            arguments = {"path": args.path, "old_lines": _lines_of(args.old),
                         "new_lines": lines}
    except _Usage as usage:
        print(f"error: {usage}; nothing was written", file=sys.stderr)
        return EXIT_USAGE
    terminal = terminal if terminal is not None else _StderrTerminal()
    settings = Settings.from_env(environ)
    ttl_s = load_skill_settings(environ).approval_ttl_s
    conn = open_database(settings.data_dir)
    try:
        key = args_key(settings.data_dir)
        digest = hashlib.sha256(json.dumps(arguments, sort_keys=True, ensure_ascii=True)
                                .encode("ascii")).hexdigest()
        try:
            canonical = canonical_json({"path": args.path, "content_sha256": digest})
        except UnicodeEncodeError:
            canonical = json.dumps({"path": "?", "content_sha256": digest}).encode("ascii")
        call = WriteCall(tool, canonical, args.path)
        try:
            root = check_root(args.root, data_dir=settings.data_dir, environ=environ)
        except WorkspaceRefused as refusal:
            return _refused(refusal)
        reads: Reads = (CitedRead(args.path, args.read_sha256) if tool == "edit" else Reads())
        if not terminal.is_interactive():
            print("warning: no interactive terminal to type the code; the box is shown and "
                  "nothing is written", file=sys.stderr)
        asker = Asker(terminal=terminal, show=lambda header, rows, details: "\n".join(
            [*header, "-" * 60, *(f"| {row}" for row in rows), "-" * 60, *details]),
            say=lambda line: print(line, file=sys.stderr), ttl_s=ttl_s)
        outcome = run_change(tool, arguments, call, conn=conn, key=key,
                             data_dir=settings.data_dir, root=root,
                             folder=folder_hmac(key, root), reads=reads,
                             session=f"cli:{uuid.uuid4()}", source="the command line",
                             asker=asker)
        ends = line_end_detail(lines, raw) if outcome.detail.startswith(LINE_ENDS_LEAD) else None
        if outcome.code == "invisible_in_content" and ends is not None:
            # The file's bytes say what the lines alone cannot (CRLF, a lone CR, mixed): only
            # the words change, never the verdict or its code.
            outcome = dataclasses.replace(outcome, detail=LINE_ENDS_LEAD + ends)
        print(outcome_line(f"workspace.{tool} {_shown_path(args.path)}", outcome),
              file=sys.stderr)
        return EXIT_OK if outcome.status == "applied" else EXIT_REFUSED
    finally:
        conn.close()
