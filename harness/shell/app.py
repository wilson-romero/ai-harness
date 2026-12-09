"""`main.py chat`: open a conversation (interactive-shell D1, D6; shell-tui D2, D7)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import sys
from collections.abc import Callable, Coroutine, Iterator, Mapping
from pathlib import Path
from typing import Any

from harness.config import Settings
from harness.core.errors import HarnessError, UsageError
from harness.core.service import SessionService, parse_session_id
from harness.memory.config import (
    VAULT_ROOT_ENV,
    ensure_data_dir_outside_vault,
    load_memory_settings,
)
from harness.memory.paths import validate_project_slug
from harness.providers.base import LLMProvider
from harness.providers.registry import ProviderFactory, provider_factory
from harness.shell.conversation import Conversation, ConversationDeps
from harness.shell.terminal import ConsoleTerminal, ConversationTerminal
from harness.skills.config import load_skill_settings
from harness.skills.engine import recover_runs
from harness.storage.database import open_database

PLAIN_VARIABLE = "HARNESS_PLAIN"
# Textual's debugging switches (shell-tui D7): any of them set and the conversation is plain
# text, because they would log the screen, save screenshots of it, press keys, import a
# driver module or let Ctrl+C kill the process. Kept here so that choosing the terminal never
# imports Textual; harness/shell/tui.py checks Textual's own reading of them once imported.
TEXTUAL_DEBUG_VARIABLES = (
    "TEXTUAL", "TEXTUAL_LOG", "TEXTUAL_DEBUG", "TEXTUAL_SCREENSHOT",
    "TEXTUAL_SCREENSHOT_LOCATION", "TEXTUAL_SCREENSHOT_FILENAME", "TEXTUAL_PRESS",
    "TEXTUAL_DRIVER", "TEXTUAL_DEVTOOLS_HOST", "TEXTUAL_DEVTOOLS_PORT", "TEXTUAL_ALLOW_SIGNALS",
    "TEXTUAL_SHOW_RETURN",
)
FULL_SCREEN_FAILED = "the full screen could not start on this console; going on in plain text"
NO_TERMINAL = (
    "chat needs an interactive terminal (its input and output must be a console); "
    "scripts use the single commands: session, ask, history, memory, skill"
)


def stdio_is_terminal() -> bool:
    """Whether the program runs at a console: then `main.py` without arguments opens `chat`."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def launch_folder() -> Path | None:
    """The folder `chat` was started in (workspace-tools B2-10): taken once, before anything
    else, and offered to the conversation as its default work folder, which `check_root`
    accepts or refuses like any `/workspace PATH`. None when the current directory is gone or
    cannot be read: the conversation then says so with its reason (`launch_unavailable`)."""
    try:
        return Path.cwd()
    except OSError:
        return None


def add_chat_parser(commands: argparse._SubParsersAction) -> None:
    chat = commands.add_parser("chat", help="talk with the harness: questions and /commands")
    chat.add_argument("--session", default=None, help="continue this session")
    chat.add_argument("--project", default=None,
                      help="for a new session: send the memory of this project with each question")
    chat.add_argument("--name", default=None, help="the name of the new session")
    chat.add_argument("--plain", action="store_true",
                      help="plain text instead of the full screen "
                           f"(also {PLAIN_VARIABLE}=1, NO_COLOR or TERM=dumb)")


def plain_reason(environ: Mapping[str, str], plain_flag: bool, stdio_tty: bool) -> str | None:
    """Why the conversation uses the plain terminal, or None for the full screen (D7)."""
    if plain_flag:
        return "--plain"
    if environ.get(PLAIN_VARIABLE, "").strip() not in ("", "0"):
        return PLAIN_VARIABLE
    if environ.get("NO_COLOR", ""):  # https://no-color.org: set and not empty
        return "NO_COLOR"
    if environ.get("TERM", "").strip().lower() == "dumb":
        return "TERM=dumb"
    if not stdio_tty:
        return "no terminal"
    debugging = [name for name in TEXTUAL_DEBUG_VARIABLES if environ.get(name, "")]
    if debugging:
        return debugging[0]
    return None


def make_terminal(environ: Mapping[str, str], plain_flag: bool,
                  stdio_tty: bool) -> ConversationTerminal:
    """The full-screen terminal at a console, unless something asks for plain text or Textual
    cannot be loaded quietly; then the plain one, which is always there (shell-tui D7)."""
    if plain_reason(environ, plain_flag, stdio_tty) is not None:
        return ConsoleTerminal()
    try:
        from harness.shell.tui import TuiTerminal, textual_is_quiet  # noqa: PLC0415 - only here

        if not textual_is_quiet():
            return ConsoleTerminal()
        return TuiTerminal()
    except Exception:  # noqa: BLE001 - a console the library cannot drive gets plain text
        return ConsoleTerminal()


def _one_instance_per_name(factory: ProviderFactory) -> ProviderFactory:
    """The conversation, its questions and its skills share one provider object (D5)."""
    built: dict[str, LLMProvider] = {}

    def build(name: str) -> LLMProvider:
        if name not in built:
            built[name] = factory(name)
        return built[name]

    return build


@contextlib.contextmanager
def interrupts_to(conversation: Conversation) -> Iterator[None]:
    """Ctrl+C goes to the conversation while it runs (D6). Installed before `asyncio.run`, so
    the runner keeps it instead of installing its own; the handler never raises."""
    previous = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, lambda _signum, _frame: conversation.interrupt())
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


DEFAULT_PROJECT_ENV = "HARNESS_PROJECT"
Runner = Callable[[Conversation, Coroutine[Any, Any, int]], int]


def run_chat(args: argparse.Namespace, terminal: ConversationTerminal | None = None) -> int:
    launch = launch_folder()  # first: the folder the person started the program in
    if terminal is None:
        terminal = make_terminal(os.environ, getattr(args, "plain", False), stdio_is_terminal())
    # First, before any configuration, database or session is touched.
    if not terminal.is_interactive():
        raise UsageError(NO_TERMINAL)
    if args.session is not None:
        parse_session_id(args.session)
        if args.project is not None or args.name is not None:
            raise UsageError("--project and --name are for a new session, not with --session")
    if args.session is None and args.project is None and os.environ.get(VAULT_ROOT_ENV):
        # The default project of the settings file (`ai-harness setup`) or the environment,
        # only with a vault: without one there is no project memory to send.
        args.project = (os.environ.get(DEFAULT_PROJECT_ENV) or "").strip() or None
    if args.project is not None:
        validate_project_slug(args.project)
    settings = Settings.from_env(os.environ)
    ensure_copilot_ready(settings)
    if args.project is not None:
        # Before the database is opened: it would be created inside the vault.
        ensure_data_dir_outside_vault(settings.data_dir, load_memory_settings(os.environ).vault_root)
    full_screen = getattr(terminal, "full_screen", None)
    if full_screen is not None:
        # The conversation runs in a thread of its own, with its own database connection and
        # event loop; the screen has the main thread (shell-tui D2).
        def in_thread(conversation: Conversation, run: Coroutine[Any, Any, int]) -> int:
            terminal.attach(conversation)  # type: ignore[union-attr]
            return asyncio.run(run)

        try:
            return full_screen(lambda: converse(args, settings, terminal, in_thread, launch,
                                               launch is None))
        except Exception as error:  # noqa: BLE001 - only FullScreenUnavailable is caught
            if type(error).__name__ != "FullScreenUnavailable":
                raise
            # Before anything was opened or asked: the plain conversation, said once.
            print(f"{FULL_SCREEN_FAILED} ({error})", file=sys.stderr, flush=True)
            terminal = ConsoleTerminal()

    def in_main(conversation: Conversation, run: Coroutine[Any, Any, int]) -> int:
        with interrupts_to(conversation):
            return asyncio.run(run)

    return converse(args, settings, terminal, in_main, launch, launch is None)


FIRST_RUN = ("First time with Copilot on this computer: Edge opens for you to sign in, then "
             "the conversation opens.")
NOT_READY = ("Copilot is not signed in on this computer; nothing was asked. To try again, "
             "run: ai-harness login")


def copilot_ready(settings: Settings) -> bool:
    """Signed in on this computer (`ai-harness login` recorded it), or measured by the probe."""
    from harness.providers.copilot_ui import MEASUREMENT_DIR, measurement_path

    signed_in = settings.data_dir / MEASUREMENT_DIR / "login.json"  # browser.login.login_path,
    # read without loading Playwright
    return measurement_path(settings.data_dir).exists() or signed_in.exists()


def ensure_copilot_ready(settings: Settings) -> None:
    """The real provider on a computer where Copilot was never signed in runs the sign-in
    first, and only the sign-in: no test prompt is sent. If it does not end signed in the
    conversation does not open: never the Mock instead."""
    if settings.provider != "copilot_web" or copilot_ready(settings):
        return
    from harness.probe.first_time import first_time_login  # Playwright loads only here

    if first_time_login(intro=FIRST_RUN) != 0 or not copilot_ready(settings):
        raise HarnessError(NOT_READY)


def _browser_launcher(settings: Settings):
    """browser-tool: the dedicated profile's Edge, for a provider that holds none (the Mock).
    Imported here only: Playwright loads when the browser is first used."""
    from harness.browser.edge import EdgeLauncher

    return EdgeLauncher.from_settings(settings, window=True)


def converse(args: argparse.Namespace, settings: Settings, terminal: ConversationTerminal,
             runner: Runner, launch: Path | None = None, launch_unavailable: bool = False) -> int:
    """Open the database, recover, build the conversation and run it with `runner`, all in
    the thread that calls this: the connection is used in that thread only."""
    factory = _one_instance_per_name(provider_factory(settings))
    provider = factory(settings.provider)
    conn = open_database(settings.data_dir)
    try:
        service = SessionService(conn, settings.data_dir, factory, settings.provider,
                                 settings.request_timeout_s,
                                 answer_notice=settings.answer_notice,
                                 deep_timeout_s=settings.deep_request_timeout_s)
        service.recover()
        recover_runs(conn, settings.data_dir)
        width = getattr(terminal, "pane_columns", None)  # the full screen's conversation pane
        layout = getattr(terminal, "layout_columns", None)  # and the text width of its blocks
        conversation = Conversation(terminal, ConversationDeps(
            conn=conn,
            data_dir=settings.data_dir,
            service=service,
            provider=provider,
            provider_name=settings.provider,
            timeout_s=settings.request_timeout_s,
            memory=lambda: load_memory_settings(os.environ),
            skills=lambda: load_skill_settings(os.environ),
            launch_folder=launch,
            launch_unavailable=launch_unavailable,
            browser_launcher=lambda: _browser_launcher(settings),
            **({"columns": width} if width is not None else {}),
            **({"layout": layout} if layout is not None else {}),
        ))
        return runner(conversation, conversation.run(args.session, args.project, args.name))
    finally:
        conn.close()
