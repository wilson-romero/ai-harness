"""A line typed as `!COMMAND`: the person's own shell command, run at once (bang command).

Only a line the person types in the input, starting with `!` at its first column, is one: the
conversation looks at that line alone, never at a reply, a file, the memory or a run's output.
There is no box (the person typed it, as in the coding agents it is modelled on) and no
sandbox. Everything else is `/run`'s (code-run D5-D7): the same bounded run in a worker thread
(`run.run_bounded`, its timeout, Ctrl+C ends the process group, never the program), the same
caps and redaction of the output (`run.render`), the same allow-listed environment
(`run.command_env`) and the same two rows (`run_flow.record_run`, source `person`, approval
`granted` with no means and no hash: typed, not asked). The only difference is the program: the
person's shell with the line as its one argument (POSIX `$SHELL -c`, else `/bin/sh -c`;
Windows `powershell.exe -NoProfile -Command`, else `cmd.exe /c`; told apart by PATHEXT or
COMSPEC in the environment, not by the platform's name), which `/run` refuses by name.
PowerShell is first told to write UTF-8 (`POWERSHELL_UTF8`); any other output in a legacy code
page is decoded by `run.decode_output`. The typed line is cleaned first (`clean_command`).
"""

from __future__ import annotations

import os
import time
import unicodedata
from collections.abc import Mapping
from pathlib import Path

from harness.mcp.audit import call_lock, forget_lock, new_call_id
from harness.outcome import DONE, NOT_DONE, UNCERTAIN, Outcome
from harness.text.safe_text import terminal_safe
from harness.workspace import run, run_flow
from harness.workspace.lookup import find_on_path

PREFIX = "!"
USAGE = ("usage: !COMMAND runs COMMAND at once with your own shell in the work folder (no box, "
         "no sandbox); its output is shown and goes to the provider with your next question")
ONE_LINE = "a ! command is one line; nothing was run"
SHOWN_MAX = 200
# Windows PowerShell 5.1 writes to a pipe in the console's OEM code page (cp850 on a Spanish
# system); this makes it write UTF-8 first. In try/catch: where it cannot be set, nothing is
# printed and the person's command still runs. It does not change the exit code: that is still
# PowerShell's (0, or 1 when the last statement failed), as without it.
POWERSHELL_UTF8 = "try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}; "


def clean_command(text: str) -> tuple[str, int]:
    """The typed command without what a paste can carry and the screen does not show, and how
    many characters were removed or replaced. Format characters (category Cf: BOM, zero-width,
    direction marks, soft hyphen) and control characters are removed, a tab and any other space
    (no-break, narrow, figure; line and paragraph separators) become a plain space; then the
    ends are stripped. Nothing visible, and no quoting, is touched."""
    out, changed = [], 0
    for char in text:
        kind = unicodedata.category(char)
        if char == " ":
            out.append(char)
        elif char == "\t" or kind in ("Zs", "Zl", "Zp"):
            out.append(" ")
            changed += 1
        elif kind in ("Cf", "Cc"):
            changed += 1
        else:
            out.append(char)
    return "".join(out).strip(), changed


def cleaned_notice(changed: int) -> str:
    return (f"shell: removed or replaced {changed} invisible character(s) in the command "
            "(a paste can carry them); it runs as shown")


def shell_argv(text: str, environ: Mapping[str, str]) -> tuple[str, ...] | None:
    """The person's shell with `text` as the one command it runs; None: no shell found.

    Chosen by what the environment holds, never by the platform's name: a Windows-style
    environment (PATHEXT or COMSPEC set, even under a terminal that also sets SHELL) gets
    PowerShell, else cmd (on the PATH, else COMSPEC); any other gets SHELL, else /bin/sh."""
    entries = tuple(entry for entry in run.pinned_path(environ.get("PATH")).split(os.pathsep)
                    if entry)
    pathext = environ.get("PATHEXT", "")
    comspec = environ.get("COMSPEC", "")
    if pathext or comspec:
        for name, flags in (("powershell", ("-NoProfile", "-Command")), ("cmd", ("/c",))):
            hit = find_on_path(name, entries=entries, pathext=pathext)
            if hit is not None:
                return (str(hit), *flags, POWERSHELL_UTF8 + text if name == "powershell" else text)
        if comspec and os.path.isabs(comspec) and os.path.isfile(comspec):
            return (comspec, "/c", text)
        return None
    for shell in (environ.get("SHELL", ""), "/bin/sh"):
        if shell and os.path.isabs(shell) and os.path.isfile(shell) and os.access(shell, os.X_OK):
            return (shell, "-c", text)
    return None


def command(argv: tuple[str, ...], where: Path, environ: Mapping[str, str]) -> run.Command:
    """`/run`'s command for this shell, in `where`, with its environment and timeout. The
    program is not looked up by `run.resolve_program` (which refuses a shell by name)."""
    found = Path(argv[0])
    info = os.stat(found)
    program = run.Program(found, found.resolve(strict=True), run._identity(info), None)
    here = os.stat(where)
    return run.Command(argv, program, where, ".", (here.st_dev, here.st_ino),
                       run.command_env(environ), run.TIMEOUT_DEFAULT_S)


async def run_bang(conn, text: str, *, key: bytes, data_dir: Path, session_id, where: Path,
                   environ: Mapping[str, str], runner: run_flow.Runner = run.run_bounded
                   ) -> run_flow.RunOutcome:
    """Run the line now and record it as a person's run. Raises nothing it can say."""
    session = str(session_id)
    argv = shell_argv(text, environ)
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    def refuse(code: str, detail: str, words: tuple[str, ...]) -> run_flow.RunOutcome:
        call_id = run_flow.record_run(conn, key, session_id=session, source="person", code=code,
                                      state="refused", argv=run_flow._bounded(words),
                                      duration_ms=took())
        return run_flow.RunOutcome("refused", code, detail, call_id, words)

    if argv is None:
        return refuse("command_not_found", "no shell was found ($SHELL, /bin/sh, powershell, "
                      "cmd)", (text,))
    run_flow.recover_runs(conn, data_dir)
    with run.one_at_a_time() as free:
        if not free:
            return refuse("workspace_busy", "another command is running", argv)
        try:
            prepared = command(argv, where, environ)
        except OSError:
            return refuse("cwd_not_found", "the shell or the folder cannot be read", argv)
        call_id = new_call_id()
        lock = call_lock(data_dir, call_id)
        lock.acquire()
        try:
            run_flow.record_run(conn, key, session_id=session, source="person",
                                code="uncertain", state="running", argv=argv, command=prepared,
                                approval="granted", call_id=call_id, duration_ms=took())
            return await run_flow._execute(conn, call_id, prepared, argv, runner, took)
        finally:
            lock.release()
            forget_lock(data_dir, call_id)


def shown_command(text: str) -> str:
    return terminal_safe(text)[:SHOWN_MAX]


def outcome_line(outcome: run_flow.RunOutcome, text: str, *, shared: bool) -> Outcome:
    """The one line after the output: the command, its exit code and duration, and where the
    output goes."""
    words = shown_command(text)
    goes = ("its output above goes to the provider with your next question" if shared else
            "its output above is shown here only (/workspace send off holds)")
    result = outcome.result
    if outcome.status == "completed" and result is not None:
        took = f"{result.duration_ms / 1000:.1f} s"
        if result.stop == "exit":
            state = DONE if result.tree_ended else UNCERTAIN
            return Outcome(f"ran !{words}: exit {result.exit_code} in {took}; {goes}", state)
        return Outcome(f"ran !{words}: {outcome.detail}; it may have done only part of its "
                       f"work; {goes}", UNCERTAIN)
    if outcome.status == "uncertain":
        return Outcome(f"uncertain: !{words}: {outcome.detail}", UNCERTAIN)
    return Outcome(f"refused: !{words}: {outcome.code}: {outcome.detail}; nothing was run",
                   NOT_DONE)


def note(outcome: run_flow.RunOutcome, text: str) -> tuple[str, int] | None:
    """What goes with the next question, and how many of its lines were withheld: the
    command, how it ended and its output as shown (capped and redacted by `run.render`), then
    through the scan a model's run output passes before it goes back (`run_step.scan_output`:
    a line that looks like a credential is withheld, a private key withholds it all). None
    when nothing ran."""
    from harness.workspace.run_step import WITHHELD_LINE, credential_line, scan_output

    result, shown = outcome.result, outcome.shown
    if result is None or shown is None:
        return None
    end = (f"exit {result.exit_code}" if result.stop == "exit" else result.stop)
    # The command line is scanned word by word too: a token typed after `echo` is one.
    held = credential_line(f"| {text}") or any(credential_line(w) for w in text.split())
    typed = WITHHELD_LINE if held else f"| $ {text}"
    whole = "\n".join([typed, f"({end}, {result.duration_ms / 1000:.1f} s)", shown.text])
    sent, withheld, _ = scan_output(whole)
    return sent, withheld + int(held)
