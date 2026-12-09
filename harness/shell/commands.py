"""The one table of the conversation's commands (command-completion D1).

The parser takes the names and the number of arguments from here, `/help` is written from
here, and completion reads here what each position of a command takes. Adding a command, an
option or a short form means editing this table only: there is no second list to keep in sync.
Pure data and pure functions: no terminal, no disk.
"""

from __future__ import annotations

from dataclasses import dataclass

from harness.core.response_mode import ResponseMode
from harness.memory.remember import NOTE_TYPES as REMEMBER_TYPES

# What an argument position takes, for completion (completion.py) and the short forms
# (shortforms.py). Values that are typed freely complete nothing.
PROJECT = "project"  # a folder under projects/ of the vault
PROJECT_OR_NAME = "project-or-name"  # /new: a project's name, else the session's name
SESSION = "session"  # a session of the database
SKILL = "skill"  # a skill folder
SKILL_INPUT = "skill-input"  # NAME=VALUE, or a path when the skill declares one input
INPUT_PATH = "input-path"  # NAME=PATH of --file
PATH = "path"  # a path on the disk, relative to the working folder
TEXT = "text"  # free text
MODE = "mode"  # a response mode (response-mode): one of MODES
MODES: tuple[str, ...] = tuple(mode.value for mode in ResponseMode)
WORKSPACE = "workspace"  # /workspace: a folder on the disk, or off, or send on|off
WORKSPACE_WORDS: tuple[str, ...] = ("off", "send")
SEND_WORDS: tuple[str, ...] = ("on", "off")
OUTPUT = "output"  # /output: an output style (loop-prompt-economy D6): one of OUTPUT_STYLES
# The same words as `harness.shell.output.STYLES` (a test keeps them equal); this table stays
# pure data with no import of the flows.
OUTPUT_STYLES: tuple[str, ...] = ("concise", "normal", "explain")
RECALL = "recall"  # /recall: on, off, or prefs on|off (memory-recall D8)
RECALL_WORDS: tuple[str, ...] = ("on", "off", "prefs")
BROWSER = "browser"  # /browser: on or off (browser-tool)
BROWSER_WORDS: tuple[str, ...] = ("on", "off")
CAPTURE = "capture"  # /capture: on or off (memory-capture D10)
CAPTURE_WORDS: tuple[str, ...] = ("on", "off")
CURATE = "curate"  # /curate: now (memory-curator D12, slice D2)
CURATE_WORDS: tuple[str, ...] = ("now",)
RULES = "rules"  # /rules: full (rules-once-per-conversation)
RULES_WORDS: tuple[str, ...] = ("full",)
NOTE_TYPE = "note-type"  # /remember --type: one of NOTE_TYPES (memory-remember)
NOTE_TYPES: tuple[str, ...] = REMEMBER_TYPES
PERMISSION = "permission"  # /permissions: one of PERMISSION_MODES (permission-modes)
# The same words as `harness.workspace.permission.MODES`; this table stays pure data.
PERMISSION_MODES: tuple[str, ...] = ("ask", "edits", "auto")
PERMISSION_WORDS: tuple[str, ...] = (*PERMISSION_MODES, "forget")
COPY = "copy"  # /copy: what to copy (shell-tui D7, revised): one of COPY_WORDS
COPY_WORDS: tuple[str, ...] = ("all", "file")


@dataclass(frozen=True)
class Option:
    name: str
    takes: str  # what its value is
    help: str


@dataclass(frozen=True)
class CommandSpec:
    name: str
    least: int
    most: int | None  # None: any number
    usage: str
    summary: str
    positional: tuple[str, ...] = ()  # what each positional takes; the last one repeats
    options: tuple[Option, ...] = ()
    short: str = ""  # the short form, for /help
    # Typed in full only: no start of the name stands for it (code-mode D9: a plan is asked
    # only when the person writes `/plan`). Completion still offers it.
    full_name_only: bool = False
    # The rest of the line after the name is one argument, exactly as typed: no word splitting
    # and no quotes taken out (memory-remember, independent review of fdca5f3, BAJA-2).
    raw_rest: bool = False

    @property
    def takes_arguments(self) -> bool:
        return self.most is None or self.most > 0


# code-mode A2: for this one question, every plan goes to the approval box, even one of reads
# the local list allows by rule (`auto_read`). Only as the first word after the command.
BOX = Option("--box", TEXT, "every plan of this question asks the box, even reads by rule")


TABLE: tuple[CommandSpec, ...] = (
    CommandSpec("help", 0, 0, "/help", "this list"),
    CommandSpec("status", 0, 0, "/status", "session, project, provider and last request"),
    # setup-assistant: typed in full only, so `/se` still means `/sessions`.
    CommandSpec("setup", 0, 0, "/setup", "how to set up the second memory",
                full_name_only=True),
    CommandSpec("new", 0, None, "/new [--project SLUG] [NAME]", "switch to a new session",
                positional=(PROJECT_OR_NAME, TEXT),
                options=(Option("--project", PROJECT, "the project whose memory is sent"),),
                short="/new SLUG: a project's name stands for --project SLUG"),
    CommandSpec("sessions", 0, 0, "/sessions", "numbered list of sessions"),
    CommandSpec("resume", 1, 1, "/resume N|ID",
                "switch to session N of the last /sessions list, or to session ID",
                positional=(SESSION,)),
    CommandSpec("history", 0, 0, "/history", "the history of this session"),
    CommandSpec("memory", 1, None, "/memory TERMS",
                "search the memory (of the session's project, if it has one)",
                positional=(TEXT,)),
    CommandSpec("context", 0, 0, "/context",
                "the memory block sent with each question of this session"),
    # memory-remember: a note the person dictates, shown whole in the box of the writes and
    # written as a new file of the vault's Memoria-CC/ only once approved; nothing is sent.
    CommandSpec("remember", 1, None,
                "/remember [--type TYPE] [--project SLUG|--global] TEXT",
                "save TEXT as a new note of the memory once you approve it whole; only "
                "/remember writes a note (a message that says remember goes to the agent)",
                positional=(TEXT,),
                options=(Option("--type", NOTE_TYPE, "feedback (the default), user, reference "
                                "or project"),
                         Option("--project", PROJECT, "the project the note is tagged with "
                                "(default: the session's)")),
                raw_rest=True),
    # memory-recall D8: what of the vault goes to the provider in this session; nothing is sent.
    CommandSpec("recall", 0, 2, "/recall [on|off|prefs on|off]",
                "what of the memory goes to the provider in this session: everything (on|off) "
                "or the preferences you dictated (prefs on|off); nothing is sent",
                positional=(RECALL,)),
    # browser-tool: whether the model is offered the harness's own browser tab.
    CommandSpec("browser", 0, 1, "/browser [on|off]",
                "whether the model may read and act in its own tab of the harness's Edge "
                "(each action asks you first); off by default; nothing is sent",
                positional=(BROWSER,)),
    # memory-capture D10: whether each completed turn of this session is written to the vault.
    CommandSpec("capture", 0, 1, "/capture [on|off]",
                "whether each completed turn of this session is written to the vault, without "
                "asking, as a new note (on by default); nothing is sent",
                positional=(CAPTURE,)),
    # memory-curator D12 (slice D2): closed sessions summarised into the vault without asking.
    CommandSpec("curate", 0, 1, "/curate [now]",
                "the summaries of closed sessions the harness writes into the vault without "
                "asking; now: summarise the closed ones now; nothing is sent",
                positional=(CURATE,)),
    CommandSpec("skill", 1, None, "/skill NAME [NAME=VALUE ...] [--file NAME=PATH ...]",
                "run a skill in this session",
                positional=(SKILL, SKILL_INPUT),
                options=(Option("--file", INPUT_PATH, "an input read from a text file"),),
                short="/skill NAME PATH: for a skill with one input, --file INPUT=PATH"),
    CommandSpec("file", 1, 1, "/file PATH",
                "attach a text file to the next question (it is never stored)",
                positional=(PATH,)),
    # agent-by-default D2: plan mode, the loop of reads with no write tool; typed in full.
    CommandSpec("plan", 1, None, "/plan [--box] QUESTION",
                "plan mode: the model reads (what it reads goes to the provider, as for a "
                "message) and replies with what it would do; nothing is written",
                positional=(TEXT,), options=(BOX,), full_name_only=True),
    # agent-by-default D8: a plain message is the agent; /agent is its alias (with --box, and
    # refused, nothing sent, where the agent cannot run). Typed in full like /plan.
    CommandSpec("agent", 1, None, "/agent [--box] QUESTION",
                "the same as typing the question (an alias); --box asks every plan",
                positional=(TEXT,), options=(BOX,), full_name_only=True),
    # workspace-tools B2: the work folder of this session; by default the folder chat was
    # started in, when check_root accepts it (B2-10; no variable). Its tools appear in the
    # catalogue of the agent and /plan only while one is set.
    CommandSpec("workspace", 0, 2, "/workspace [PATH|off|send on|off]",
                "the work folder the agent may read and change; send on|off: what it reads goes",
                positional=(WORKSPACE,)),
    # workspace-undo: the last edit the agent applied in this session, back to its copy,
    # after its own box with the exact diff; one level, no redo; a file it created is named,
    # never deleted (agent-by-default R3). Typed in full only (D7).
    CommandSpec("undo", 0, 0, "/undo",
                "put back the last file the agent edited in this session (files it created "
                "are named, never deleted); you approve its diff",
                full_name_only=True),
    # code-run: one command in the work folder, its exact words approved in a box first; no
    # shell, no sandbox. Typed in full only, like /plan and /undo (D8).
    CommandSpec("run", 1, None, "/run [--cwd DIR] [--timeout S] PROGRAM [ARG ...]",
                "run one command in the work folder; you approve its exact words first",
                positional=(TEXT,),
                options=(Option("--cwd", PATH, "a folder inside the work folder to run in"),
                         Option("--timeout", TEXT, "seconds before its process tree is ended "
                                "(1 to 600, 120 by default)")),
                full_name_only=True),
    # loop-prompt-economy D3: a text shown folded (what a loop turn sent, a plan's reply),
    # shown again whole; nothing is sent.
    CommandSpec("detail", 0, 1, "/detail [N]",
                "show whole the folded text N (the newest without N); nothing is sent"),
    # loop-prompt-economy D6: how much of its own work the conversation shows; display only.
    CommandSpec("output", 0, 1, f"/output [{'|'.join(OUTPUT_STYLES)}]",
                "what this session shows of its work (nothing is sent)", positional=(OUTPUT,)),
    # rules-once-per-conversation: the agent's rules go whole once per chat thread; this
    # makes the next question send them whole again. Nothing is sent now.
    CommandSpec("rules", 1, 1, "/rules full",
                "the next question sends the agent's rules and tool list whole (nothing is "
                "sent now)", positional=(RULES,)),
    CommandSpec("mode", 0, 1, f"/mode [{'|'.join(MODES)}]",
                "the response mode of this session (nothing is sent)", positional=(MODE,)),
    # permission-modes: how much of the agent's work asks a box; for this process only.
    CommandSpec("permissions", 0, None,
                f"/permissions [{'|'.join(PERMISSION_MODES)}|forget PATTERN|all]",
                "ask: every change and command asks; edits: changes in the work folder "
                "without a box; auto: also read-only commands and those you allowed "
                "(no sandbox)",
                positional=(PERMISSION,)),
    # shell-tui D7 (revised 2026-11-30): what the screen shows, as shown (redacted), to the
    # clipboard, else to a file under the data directory; nothing is sent.
    CommandSpec("copy", 0, 1, "/copy [all|file]",
                "copy the model's last answer shown to the clipboard (all: this session's whole "
                "conversation; file: save it under the data folder instead); nothing is sent",
                positional=(COPY,)),
    # usage-stats: how much went to each provider; counts and sizes only, nothing is sent.
    # Typed in full only, so `/st` still means `/status`.
    CommandSpec("stats", 0, 0, "/stats", "messages sent today and in the last 7 days",
                full_name_only=True),
    CommandSpec("exit", 0, 0, "/exit", "leave (end of input leaves too)"),
)

BY_NAME: dict[str, CommandSpec] = {spec.name: spec for spec in TABLE}

_USAGE_COLUMN = 22
HELP_HEAD = ("Type what you want and press Enter: the model may read the work folder and propose "
             "changes,\neach one shown as its exact diff in its own box and written only if "
             "you approve it.\nCommands (a line that starts with / is never sent to the "
             "provider; start it with // to ask\na question that begins with /):")
HELP_TAIL = """\
Short forms: the start of a command's name is enough when only one command starts so (/sk is
/skill); the full command is shown (running: ...) before it runs. /plan, /agent, /undo
and /run have no short form.
!COMMAND runs COMMAND at once with your own shell in the work folder: no box, no sandbox;
its output is shown and goes to the provider with your next question (not while /workspace
send off holds). Ctrl+C stops the command, never the conversation.
In the full screen, / opens a list of the commands and their arguments: tab or the arrows and
enter complete, esc closes it; nothing is sent until enter is pressed with the list closed.
There, text selected with the mouse is copied when the button is released, as /copy copies.
Ctrl+C interrupts a question in progress; it is never resent. Ctrl+C at the approval prompt
leaves the approval undecided. At that prompt, n asks for the word reject to confirm; any other
answer leaves the approval pending."""


def help_text() -> str:
    """`/help`, written from the table."""
    lines = [HELP_HEAD]
    for spec in TABLE:
        usage = spec.usage
        gap = " " * max(1, _USAGE_COLUMN - len(usage)) if len(usage) < _USAGE_COLUMN else "   "
        lines.append(f"  {usage}{gap}{spec.summary}")
        if spec.short:
            lines.append(f"  {'':{_USAGE_COLUMN}}short: {spec.short}")
    lines.append(HELP_TAIL)
    return "\n".join(lines)


def names_starting(start: str) -> list[str]:
    """The command names that start with `start`, in the table's order."""
    return [spec.name for spec in TABLE if spec.name.startswith(start)]


def resolve_name(word: str) -> str | None:
    """The command `word` names: itself, or the only command whose name starts with it,
    unless that command is typed in full only (`full_name_only`)."""
    if word in BY_NAME:
        return word
    found = names_starting(word) if word else []
    if len(found) == 1 and not BY_NAME[found[0]].full_name_only:
        return found[0]
    # usage-stats: `/stats` is typed in full, so `/st` still means `/status`; only for those
    # two, so no other start changes what it names.
    if word.startswith("st") and found == ["status", "stats"]:
        return "status"
    return None
