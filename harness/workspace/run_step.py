"""A run as a step of the agent loop: the seam between the loop and `run_flow` (code-run D11).

The agent knows three kinds of step: a read (by rule, no box), a write (its diff in a box) and
a run (its exact words in a box). A run step is never `auto_read` and never goes through the
gateway (the policy denies it as a write): the loop hands the plan to the writer it was given
(`PlanSetting.run_writes`), which sends a plan of one run here (`run_plan`). `run_step` asks the
person exactly as `/run` does (the same `run_flow.run_command`, the same box, the same rows,
linked to the loop's plan and step), and returns what goes back to the provider.

What this seam decides, so that the loop does not have to:

- plan mode runs nothing (`plan_mode`, no box): its view has no `run` and it has no writer,
  and this layer refuses too;
- a loop runs at most `MAX_RUNS_PER_LOOP` commands (`run_limit`, no box), one per plan;
- a command the person rejected in this loop (the same real program, words and working
  directory) is never asked again: `already_rejected`, no box, and the loop stops;
- a command that names a file the harness never reads (`.env`, keys, `.git/...`) is refused
  before any box (`denied_name_in_argv`, in `run_flow`; independent review of #63, ALTA-1);
- the result sent back is the harness's line and the redacted, capped output (`run.render`),
  and only while sending is on for the folder: under `/workspace send off` the person still
  sees the output and the provider gets `session.SEND_OFF` instead;
- output that looks like it holds a credential (a known form, an assignment to a name that
  says password, secret, token or key, an `Authorization` header, a long base64 block) is
  withheld whole: the provider gets the exit code and the duration, the person sees the
  output here. Best-effort, as every redaction: a credential of no known shape passes;
- the box says the command is the model's proposal, where its output will go, and that a
  command can read what the harness itself never reads.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from harness.mcp.audit import PlanLink
from harness.text.redaction import secret_kinds
from harness.text.safe_text import terminal_safe
from harness.workspace import run, run_flow
from harness.workspace.paths import Root
from harness.workspace.server import (
    RUN_ARG_MAX_CHARS,
    RUN_ARGV_MAX_ITEMS,
    RUN_ENTRY,
    RUN_TIMEOUT_MAX_S,
    Folder,
)
from harness.workspace.session import SEND_OFF
from harness.workspace.write_flow import MAX_RUNS_PER_LOOP, Asker, RunGuard

ARGV_STEP_MAX_ITEMS = RUN_ARGV_MAX_ITEMS
ARG_STEP_MAX_CHARS = RUN_ARG_MAX_CHARS
assert RUN_TIMEOUT_MAX_S == run.TIMEOUT_MAX_S
__all__ = ["RUN_ENTRY", "MAX_RUNS_PER_LOOP", "RunGuard", "StepContext", "run_step", "run_plan"]


# The name the earlier seam used; one budget per loop either way.
RunBudget = RunGuard


@dataclass(frozen=True)
class StepContext:
    conn: Any
    key: bytes
    data_dir: Path
    session_id: Any
    folder: Folder | None
    environ: Mapping[str, str]  # the conversation's environment at start
    asker: Asker
    provider: str  # its name, as shown
    sending: Callable[[], bool]  # `/workspace send` for this folder and provider, now
    plan_mode: bool = False
    budget: RunGuard = field(default_factory=RunGuard)
    busy: bool = False
    recheck: Callable[[Root], Root] | None = None
    runner: run_flow.Runner = run.run_bounded
    link: PlanLink | None = None


@dataclass(frozen=True)
class StepRun:
    outcome: run_flow.RunOutcome
    result_text: str  # what goes back to the provider as this step's result (one text)
    summary: str  # the harness's line of it
    output: str  # its output as it goes back (foreign text), or the withheld marker
    withheld: int = 0  # lines of it held back as looking like a credential
    withheld_all: bool = False  # all of it held back


def _request(arguments: Mapping[str, Any], *, plan_id: str, position: int,
             sending: bool, provider: str, link: PlanLink | None) -> run_flow.RunRequest:
    argv = arguments.get("argv")
    if not isinstance(argv, (list, tuple)):
        argv = ["\x00"]  # refused as invalid text, with its row: never split a string
    timeout_s = arguments.get("timeout", arguments.get("timeout_s", run.TIMEOUT_DEFAULT_S))
    return run_flow.RunRequest(
        tuple(argv), cwd=arguments.get("cwd"),
        timeout_s=timeout_s if isinstance(timeout_s, int) else -1, source="model",
        source_label=f"the model's plan {plan_id}, step {position} (a proposal: you decide)",
        output_to=(f"its output is sent to {provider} as data in the next turn of this loop"
                   if sending else "its output is shown here only: /workspace send off holds "
                                   f"it back from {provider}")
        + f"; {run_flow.READS_ANYTHING}",  # what a command can read, sent or not (ALTA-1 c)
        link=link)


async def run_step(arguments: Mapping[str, Any], *, plan_id: str, position: int,
                   context: StepContext) -> StepRun:
    """One run step of an approved turn: its box, its run, its rows, its result text."""
    sending = context.sending()
    request = _request(arguments, plan_id=plan_id, position=position, sending=sending,
                       provider=context.provider, link=context.link)
    # Plan mode is refused by `run_command` itself (`plan_mode`, its row, no box); it takes
    # nothing of the budget.
    if not context.plan_mode and not context.budget.take():
        outcome = run_flow.refuse_run(
            context.conn, context.key, request, session_id=context.session_id,
            code="run_limit", detail=f"this loop already ran {context.budget.limit} commands")
        return _step(outcome, sending)
    outcome = await run_flow.run_command(
        context.conn, request, key=context.key, data_dir=context.data_dir,
        session_id=context.session_id, folder=context.folder, environ=context.environ,
        asker=context.asker, busy=context.busy, plan_mode=context.plan_mode,
        recheck=context.recheck, runner=context.runner, guard=context.budget)
    return _step(outcome, sending)


# ALTA-1 b, revised after the third review of #63 (MEDIA-1, MEDIA-2): what makes a line of an
# output look like it holds a credential. A hit needs a secret-looking NAME and a VALUE that
# looks like a secret, or a form that is one by itself (a known credential, a URL with a user
# and password, an `Authorization` value, a `.netrc` line, a lone long hex token). Only the
# lines that match are withheld; the whole output only with a private key in it or more than
# WITHHOLD_ALL_LINES matching lines.

# Inside a name, in any case: `PGPASSWORD`, `MYSQL_ROOT_PASSWORD`, `dbPassword`, `x-api-key`.
_SECRET_PARTS = ("password", "passwd", "passphrase", "secret", "token", "credential", "apikey",
                 "api_key", "api-key", "private_key", "privatekey", "access_key")
# Whole words of a name (split at `_`, `-`, `.` and camel case): `ADMIN_PW`, `DB_PWD`, `PIN`,
# `SENTRY_DSN`, `pass`. Never as parts: `mapping`, `pinned`, `pwd` in `cwd_pwd_test` is a word.
_SECRET_WORDS = frozenset({"pw", "pwd", "pin", "dsn", "pass", "passwd", "auth", "cred", "creds"})
# A word that ends in `pass` is one too (`DBPASS`, `PGPASS`; review of #65, MEDIA-3), but for
# these words, which are not passwords.
_NOT_PASS = frozenset({"bypass", "compass", "encompass", "overpass", "underpass", "surpass",
                       "trespass", "multipass", "onepass", "firstpass", "singlepass"})
# Names whose bare value is a password even with letters only (`password: correcthorse`).
_PASSWORD_PARTS = ("password", "passwd", "passphrase", "secret")
_PASSWORD_WORDS = frozenset({"pw", "pwd", "pass"})
# What a message says of a password, not the password: `Password: incorrect`.
_STATUS_WORDS = frozenset({"invalid", "incorrect", "expired", "missing", "wrong", "denied",
                           "rejected", "accepted", "provided", "changed", "updated", "unset",
                           "empty", "hidden", "masked", "default", "enabled", "disabled",
                           "ignored", "skipped", "unchanged", "removed", "generated", "stored",
                           "configured", "available", "unavailable", "supplied", "prompt"})
_CAMEL = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")
# A name, its separator and its value: `NAME=value`, `name: value`, `"name": "value"`,
# `--name=value`. The name may be quoted; a `::` or `==` after it is not an assignment.
_ASSIGNMENT = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:--?)?[\"']?([A-Za-z_][A-Za-z0-9_.-]*)[\"']?\s*(=|:)(?![=:])\s*"
    r"(\"[^\"]*\"|'[^']*'|<[^>]*>|[^\s,;]*)")
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*=\S")
# Review of #65, ALTA-1: a colour or a link (CSI `ESC [ … m`, OSC `ESC ] … BEL`), raw or as an
# output shows it (`<U+001B>[31m`), sits between a name and its line start or its `=`.
_ESC = r"(?:\x1b|<U\+001B>)"
_ESCAPES = re.compile(
    _ESC + r"(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*?(?:\x07|<U\+0007>|" + _ESC + r"\\))"
    r"|" + _ESC + r"|\x07|<U\+0007>")
# Where `grep -n` says a line comes from: `./.env:3:` before the line itself.
_GREP_PLACE = re.compile(r"^[^\s:]+:\d+:")
_USERINFO = re.compile(r"\b[a-z][a-z0-9+.-]*://([^/\s:@]+)(:[^/\s@]+)?@", re.IGNORECASE)
_AUTHORIZATION = re.compile(r"\b(?:Authorization|Proxy-Authorization)\s*:\s*(\S+(?:\s+\S+)?)",
                            re.IGNORECASE)
# Review of #65, MEDIA-2: the value of `Authorization: <scheme> <token>` is the token.
_SCHEMES = frozenset({"bearer", "basic", "token", "digest", "negotiate", "ntlm", "apikey",
                      "api-key", "key", "hoba", "mutual", "vapid", "dpop", "gsso"})
# Review of #65, MEDIA-3: a cookie (`Set-Cookie: sid=…`, `< set-cookie:` of `curl -v`).
_COOKIE = re.compile(r"\b(?:set-)?cookie2?\s*:\s*(.*)", re.IGNORECASE)
_COOKIE_ATTRIBUTES = frozenset({"path", "domain", "expires", "max-age", "samesite", "secure",
                                "httponly", "priority", "partitioned", "version", "comment"})
# An option and its value after a space: `--password hunter2`; not `--password-file x`.
_OPTION = re.compile(r"(?<![\w-])--([A-Za-z][\w-]*)[ \t]+([^\s-]\S*)")
_OPTION_NOT_VALUE = re.compile(r"[-_](?:file|path|dir|env|cmd|command|stdin|prompt|length|"
                               r"policy|store|helper|manager|url|name|id)$", re.IGNORECASE)
# `mysql -phunter2`: the value glued to `-p`, only after a MySQL client (`gcc -pthread`).
_MYSQL_P = re.compile(r"\b(?:mysql|mysqldump|mysqladmin|mysqlimport|mysqlshow|mariadb)\b"
                      r".*(?<![\w-])-p(\S{3,})")
_BEARER = re.compile(r"\b(?:Bearer|Basic)\s+([A-Za-z0-9._~+/=-]{12,})")
_NETRC = re.compile(r"^\s*(?:machine\s+\S+|default)\b.*\b(?:password|login|account)\s+\S",
                    re.IGNORECASE)
_NETRC_PASSWORD = re.compile(r"^\s*password\s+\S+\s*$", re.IGNORECASE)
_LONE_B64 = re.compile(r"^\s*([A-Za-z0-9+/]{40,}={0,2})\s*$")  # a key's body line, alone
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_-]{32,}={0,2}")
_DIGEST = re.compile(r"^(?:sha1|sha256|sha384|sha512|md5)[-:]", re.IGNORECASE)
_PLACEHOLDERS = frozenset({"", "none", "null", "nil", "true", "false", "undefined", "expected",
                           "required", "optional", "changeme", "example", "xxx", "redacted",
                           "secret", "password", "token", "value", "string", "str", "bytes"})
_CODE = re.compile(r"^[A-Za-z_][\w.]*\s*[\[(]|^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
WITHHOLD_ALL_LINES = 5  # more matching lines than this: the whole output is withheld
WITHHELD_LINE = "[withheld: looked like a credential]"


def _secret_name(name: str) -> bool:
    folded = name.casefold()
    if any(part in folded for part in _SECRET_PARTS):
        return True
    words = [w.casefold() for part in re.split(r"[_.-]+", name) for w in _CAMEL.findall(part)]
    if any(word in _SECRET_WORDS for word in words):
        return True
    if any(word.endswith("pass") and word not in _NOT_PASS for word in words):
        return True
    # `KEY`, `STRIPE_KEY`, `AWS_SECRET_ACCESS_KEY`, `APIKEY`, `apiKey`: a key; `key:` of a
    # dictionary or a sort is filtered by its value.
    return (folded == "key" or folded.endswith(("_key", "-key"))
            or (name.isupper() and name.endswith("KEY"))
            or (len(words) > 1 and words[-1] == "key" and name[-3:] == "Key"))


def _password_name(name: str) -> bool:
    folded = name.casefold()
    words = [w.casefold() for part in re.split(r"[_.-]+", name) for w in _CAMEL.findall(part)]
    return (any(part in folded for part in _PASSWORD_PARTS)
            or any(word in _PASSWORD_WORDS or word.endswith("pass") and word not in _NOT_PASS
                   for word in words))


def _unquoted(value: str) -> tuple[str, bool]:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1], True
    return value, False


def _secret_value(value: str, *, literal: bool, pin: bool = False,
                  password: bool = False) -> bool:
    """Whether a value looks like a secret and not like a placeholder, a constant's name, a
    small number or code. `literal`: a `.env` line or a quoted string, whose value is text
    as it is (`PGPASSWORD=hunter2`); elsewhere a bare value needs a digit or a symbol
    (`token: abc123`, not `token == expected`). `password`: the name is a password's, so a
    bare word of letters is one too (`password: correcthorse`), unless it says what the
    password is (`Password: incorrect`)."""
    text, quoted = _unquoted(value.strip().rstrip(",;"))
    if text.casefold() in _PLACEHOLDERS or len(text) < 3 and not text.isdigit():
        return False
    if re.fullmatch(r"<[^>]*>|\*+|\.{3}|x+|\$\{?\w+\}?|%\w+%|\{\{.*\}\}", text, re.IGNORECASE):
        return False
    if re.fullmatch(r"\d{1,3}", text):  # a count, a port, a flag: `TOKEN_EXPIRED = 3`
        return False
    if re.fullmatch(r"[A-Z][A-Z0-9_]*", text):  # a constant or a help text's `PASSWORD`
        return False
    if _DIGEST.match(text):
        return False
    if text.isdigit() and not (literal or quoted or pin):  # `tokens: 1234`, not `PIN: 1234`
        return False
    if literal or quoted:
        return True
    if _CODE.match(text):  # `os.environ["X"]`, `self.token`, `getpass()`
        return False
    if password and re.fullmatch(r"[A-Za-z]{6,}", text) and \
            text.casefold() not in _STATUS_WORDS:
        return True
    return bool(re.search(r"[0-9]", text) or re.search(r"[^\w]", text)) or len(text) >= 16


def _long_token(line: str) -> bool:
    """A run of at least 32 hex characters with letters and digits, or of base64 with
    capitals, small letters and digits and few slashes; never a digest (`sha512-…`) or a git
    object id (40 hex). A snake_case name has no capitals and is not hex."""
    for match in _LONG_RUN.finditer(line):
        run = match.group(0)
        if _DIGEST.match(run) or re.search(r"(?:sha\d+|md5)[-:]$", line[:match.start()], re.I):
            continue
        hexed = re.fullmatch(r"[0-9a-fA-F]+", run)
        if hexed and len(run) == 40:
            continue
        digits = re.search(r"[0-9]", run)
        if hexed and digits and re.search(r"[a-fA-F]", run):
            return True
        if digits and re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and \
                run.count("/") * 12 <= len(run):
            return True
    return False


def credential_line(line: str) -> bool:
    """Whether one line of an output looks like it holds a credential (best-effort)."""
    line = _ESCAPES.sub("", re.sub(r"^\|\s?", "", line))  # foreign text's prefix, colours
    if "[REDACTED:" in line or secret_kinds(line):
        return True
    for match in _USERINFO.finditer(line):
        if match.group(2) or len(match.group(1)) >= 16:  # `user:pass@`, or `token@`
            return True
    if _NETRC.search(line) or _NETRC_PASSWORD.match(line):
        return True
    for match in _AUTHORIZATION.finditer(line):
        words = match.group(1).split()
        if words[0].casefold() in _SCHEMES:
            if len(words) > 1 and _secret_value(words[1], literal=True):
                return True
        elif _secret_value(words[0], literal=False):
            return True
    for match in _COOKIE.finditer(line):
        for pair in match.group(1).split(";"):
            name, equals, value = pair.strip().partition("=")
            if equals and name.casefold() not in _COOKIE_ATTRIBUTES and \
                    _secret_value(value, literal=True) and \
                    (len(value) >= 8 or re.search(r"\d", value)):
                return True
    for match in _OPTION.finditer(line):
        name, value = match.groups()
        if _secret_name(name) and not _OPTION_NOT_VALUE.search(name) and \
                _secret_value(value, literal=True):
            return True
    mysql = _MYSQL_P.search(line)
    if mysql and _secret_value(mysql.group(1), literal=True):
        return True
    if any(_secret_value(m.group(1), literal=False) and re.search(r"\d", m.group(1))
           for m in _BEARER.finditer(line)):
        return True
    # A token alone on its line: `openssl rand -hex 32`, a key's body line; a git object id
    # (40 hex) is not one (`_long_token`).
    lone = _LONE_B64.match(line)
    if lone and _long_token(lone.group(1)):
        return True
    literal = bool(_ENV_LINE.match(line) or _ENV_LINE.match(_GREP_PLACE.sub("", line)))
    assigned = False
    for match in _ASSIGNMENT.finditer(line):
        name, separator, value = match.groups()
        if separator == ":" and (re.search(r"\.\w{1,5}$", name) or "/" in name):
            continue  # `app/auth.py:3:1:` or `test_auth.py::`: a place, not a name
        assigned = True
        tight = separator == "=" and " " not in match.group(0)  # `NAME=x`, `--name=x`
        pin = "pin" in [w.casefold() for w in _CAMEL.findall(name)]
        if _secret_name(name) and _secret_value(value, literal=literal or tight, pin=pin,
                                                password=_password_name(name)):
            return True
    return assigned and _long_token(line)


def scan_output(text: str) -> tuple[str, int, bool]:
    """What of an output may go to the provider: (the text, how many lines were withheld,
    whether all of it was). Each line that looks like a credential is replaced by
    WITHHELD_LINE; with a private key in it, or more than WITHHOLD_ALL_LINES such lines,
    the whole output is withheld."""
    lines = text.split("\n")
    hits = [n for n, line in enumerate(lines) if credential_line(line)]
    if not hits:
        return text, 0, False
    if "[REDACTED:private-key]" in text or "PRIVATE KEY" in text or \
            len(hits) > WITHHOLD_ALL_LINES:
        return withheld_marker(len(hits)), len(hits), True
    for n in hits:
        lines[n] = WITHHELD_LINE
    return "\n".join(lines), len(hits), False


def credential_lines(text: str) -> int:
    """How many lines of an output look like they hold a credential."""
    return scan_output(text)[1]


def withheld_marker(lines: int) -> str:
    return (f"output withheld: it looked like it contains credentials ({lines} "
            f"line{'' if lines == 1 else 's'}); the person saw it here")


def withheld_notice(lines: int, whole: bool, provider: str) -> str:
    """The person's line (third review of #63, BAJA-4): what was held back and why."""
    what = "its whole output" if whole else f"{lines} line{'' if lines == 1 else 's'} of it"
    return (f"withheld from {provider}: {what}, because it looked like a credential "
            f"({lines} line{'' if lines == 1 else 's'}); you see all of it here")


def _step(outcome: run_flow.RunOutcome, sending: bool) -> StepRun:
    summary = _summary(outcome)
    output, withheld, whole = "", 0, False
    if outcome.status == "completed":
        if not sending:
            output = f"{SEND_OFF} (/workspace send on turns it back on)"
        elif outcome.shown is not None:
            output, withheld, whole = scan_output(outcome.shown.text)
    text = f"{summary}\n{output}" if output else summary
    return StepRun(outcome, text, summary, output, withheld, whole)


def _summary(outcome: run_flow.RunOutcome) -> str:
    """The step's harness line for the provider: what ran and how it ended, never the
    person's decision as anything but a word."""
    if outcome.status == "completed":
        return f"run: {outcome.detail}"
    if outcome.status == "not_approved":
        if outcome.code == run_flow.ALREADY_REJECTED:
            return "not run: the person rejected this same command in this loop"
        if outcome.code == "rejected":
            return "not run: the person rejected it in its box"
        return f"not run: the person did not approve it ({outcome.code})"
    if outcome.status == "uncertain":
        return f"uncertain: {outcome.detail}"
    return f"refused: {outcome.code}: {outcome.detail}"


# -- a plan of one run, for the loop (`PlanSetting.run_writes`) ---------------------------------


async def run_plan(plan, request, request_id: UUID, config, conn, view, terminal, setting, *,
                   context: Callable[..., StepContext]):
    """The loop's plan of one command (code-run D11): its row, its box, its run, and its
    report, shaped as a write plan's so that the loop counts rejections the same way
    (`error_code` `rejected`, `already_rejected`, or an unanswered box that stops it).
    `context(asker=, link=, plan_mode=, budget=)` binds the conversation's folder to it."""
    from harness.mcp.plan_flow import PlanOutcome, withdraw_pending_interrupt
    from harness.mcp.plan_run import (
        PlanReport,
        StepResult,
        deadline_s,
        new_plan_id,
        plan_proposal,
        record_plan,
    )
    from harness.mcp.policy import entry_sha256
    from harness.workspace.write_flow import _plan_started, finish_plan

    assert plan.runs and len(plan.steps) == 1  # `mixed_plan` holds every other shape
    step = plan.steps[0]
    plan_id = new_plan_id()
    proposal = plan_proposal(plan, session_id=request.session_id, request_id=request_id,
                             plan_id=plan_id)
    record_plan(conn, plan_id=plan_id, session_id=request.session_id, request_id=request_id,
                plan=plan, approval_hash=proposal.sha256, deadline=deadline_s(plan, config),
                now=setting.clock(), ttl_s=setting.ttl_s)
    _plan_started(conn, plan_id, setting.clock())
    view.say(f"plan: {plan_id}: one command; it is shown with its exact words and asked in "
             "its own box, like /run")
    cut: list[bool] = []

    def interrupted() -> bool:  # a Ctrl+C at the box stops the loop too
        hit = withdraw_pending_interrupt()
        if hit:
            cut.append(True)
        return hit

    asker = Asker(terminal=terminal, show=view.approval, say=view.say, ttl_s=setting.ttl_s,
                  clock=setting.clock, confirm_rejection=setting.confirm_rejection,
                  interrupted=interrupted)
    ctx = context(asker=asker, link=PlanLink(plan_id, 1), plan_mode=setting.plan_mode,
                  budget=setting.run_guard if setting.run_guard is not None else RunGuard())
    if entry_sha256(setting.load_config(), step.server, step.tool) != step.entry_sha256:
        outcome = run_flow.refuse_run(
            conn, ctx.key, run_flow.RunRequest(tuple(step.arguments.get("argv") or ()),
                                               source="model", link=ctx.link),
            session_id=request.session_id, code="workspace_changed",
            detail="the work folder or its tools changed since the plan was read")
        ran = _step(outcome, ctx.sending())
    else:
        ran = await run_step(step.arguments, plan_id=plan_id, position=1, context=ctx)
    outcome = ran.outcome
    view.say(run_flow.outcome_line(outcome))
    if outcome.shown is not None:
        view.result(f"step 1 of 1 ({step.id}): workspace.run output (foreign text)",
                    outcome.shown.text)
    if ran.withheld and setting.loop_to is not None:
        view.say(withheld_notice(ran.withheld, ran.withheld_all, setting.loop_to))
    if outcome.status == "completed":
        status, error = "completed", None
    elif outcome.status == "not_approved":
        status, error = "denied", outcome.code
    else:
        status, error = "failed", outcome.code
    result = StepResult(1, step.id, step.server, step.tool, status, error_code=error,
                        detail=ran.summary, text=ran.output, call_id=outcome.call_id,
                        result_bytes=len(ran.output.encode("utf-8")),
                        redactions=outcome.shown.redactions if outcome.shown else 0)
    plan_status, plan_error = ("completed", None) if status == "completed" else (
        "failed", "rejected" if error == run_flow.ALREADY_REJECTED else (
            error if status == "denied" else "tool_error"))
    if cut or outcome.code == "interrupted":
        plan_status, plan_error = "interrupted", "interrupted"
    finish_plan(conn, plan_id, setting.clock(), plan_status,
                None if plan_status == "completed" else 1, plan_error, say=view.say)
    if plan_status == "interrupted" or setting.loop_to is None:
        sent = "nothing more is sent"
    elif not ctx.sending() and setting.outside:
        # BAJA-1: the loop stops before composing its next turn (B2-12), so nothing goes back.
        sent = (f"nothing of it is sent: /workspace send off holds it back from "
                f"{setting.loop_to}, and the loop stops before its next turn")
    elif ran.withheld_all:
        sent = (f"how it ended goes back to {setting.loop_to} in the next turn; its output "
                "does not (withheld, above)")
    elif ran.withheld:
        sent = (f"how it ended goes back to {setting.loop_to} in the next turn, without the "
                "withheld lines (above)")
    else:
        sent = f"how it ended goes back to {setting.loop_to} in the next turn"
    view.say(f"plan: {plan_id}: {terminal_safe(ran.summary)[:200]}; {sent}")
    return PlanOutcome("ran", PlanReport(plan_id, plan_status, (result,),
                                         None if plan_status == "completed" else 1, plan_error,
                                         "" if status == "completed" else ran.summary))
