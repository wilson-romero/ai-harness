"""Sessions, questions and recovery of interrupted requests."""

from __future__ import annotations

import asyncio
import inspect
import re
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid7

from harness.core.answer_style import with_notice
from harness.core.contracts import (
    HistoryEntry,
    NOT_SENT,
    NOT_SENT_ADVICE,
    LLMRequest,
    LLMResponse,
    RequestStatus,
    Session,
    SessionStatus,
)
from harness.core.errors import (
    InvalidIdentifier,
    InvalidInput,
    InvalidProject,
    ProjectMismatch,
    SessionBusy,
    SessionClosed,
    SessionNotFound,
)
from harness.memory.context import ProjectContext, compose_prompt
from harness.memory.recall import Recall
from harness.memory.paths import validate_project_slug
from harness.core.response_mode import ResponseMode, parse_mode
from harness.text.safe_text import safe_foreign_line
from harness.providers.base import (
    AuthenticationRequired,
    LLMProvider,
    ModeUnavailable,
    PromptNotSent,
    PromptTooLong,
    ProviderUncertain,
    RemoteConversationLost,
    RemoteConversationTaken,
    timeout_on_its_way,
)
from harness.providers.registry import ProviderFactory
from harness.storage import repositories as repo
from harness.storage.database import transaction
from harness.storage.locks import SessionLock


def is_valid_unicode(text: str) -> bool:
    """False when the text holds a lone surrogate (for example, invalid bytes in argv), which
    cannot be encoded as UTF-8, stored in SQLite or sent (skill-engine review 8.6)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


# A remote reference is an identifier the provider read from the remote side: only a plain
# token is stored or ever printed (design D6).
REMOTE_REF = re.compile(r"[A-Za-z0-9_-]{1,128}")


CONCISE_NOTICE_NAME = "the concise-answer notice"
PLAN_NOTICE_NAME = "the plan instructions and catalogue"  # code-mode D8
# What a caller records about a request in the very transaction that records it (code-mode
# A3: the turn of a loop). It gets the connection and the new request's id.
RequestLink = Callable[[sqlite3.Connection, UUID], None]


def _own_share(sent_text: str, prompt: str, context: ProjectContext | None,
               notice: str | None, notice_name: str = CONCISE_NOTICE_NAME,
               recall: Recall | None = None) -> str:
    """How much of an over-long prompt is the person's and how much the harness's own, so the
    size error does not blame the question for the notice and the memory block."""
    own = [name for name, present in (
        (notice_name, notice is not None),
        ("the preferences and the start block (/recall off stops them)",
         recall is not None and bool(recall.blocks)),
        ("the project memory", context is not None)) if present]
    if not own:
        return f"All {len(sent_text)} characters are your text"
    hint = (" (HARNESS_CONCISE_ANSWERS=off removes the notice)"
            if notice is not None and notice_name == CONCISE_NOTICE_NAME else "")
    if notice is not None and notice_name == PLAN_NOTICE_NAME:
        hint = f" ({notice_name}: {len(notice)} characters)"
    return (f"Your text is {len(prompt)} characters; the other {len(sent_text) - len(prompt)} "
            f"are the harness's own: {' and '.join(own)}{hint}")


def _provenance(context: ProjectContext | None,
                recall: Recall | None) -> list[tuple[str, str, str, int, bool]]:
    """(part, path, sha256, bytes, truncated) of every note a request sends (memory-recall
    D13): never their text."""
    rows: list[tuple[str, str, str, int, bool]] = []
    if recall is not None and recall.preferences is not None:
        rows += [("preference", p.relative, p.sha256, p.size, False)
                 for p in recall.preferences.included]
    if recall is not None and recall.start is not None:
        rows += [("start", layer.relative, layer.sha256, layer.size, layer.truncated)
                 for layer in recall.start.layers]
    if context is not None:
        rows += [("project", note.relative, note.sha256, note.size, note.truncated)
                 for note in context.included]
    return rows


def accepts_events(provider: LLMProvider) -> bool:
    """Whether the provider's `ask` takes the optional `events` argument (design D5)."""
    return _accepts(provider, "events")


def _accepts(provider: LLMProvider, keyword: str) -> bool:
    try:
        return keyword in inspect.signature(provider.ask).parameters
    except TypeError, ValueError:
        return False


def check_mode(provider: LLMProvider, mode: ResponseMode) -> None:
    """Whether the provider can set `mode`, without effects (response-mode D1): `auto` always;
    the others only through the provider's own `check_mode`."""
    if mode is ResponseMode.AUTO:
        return
    check = getattr(provider, "check_mode", None)
    if check is None:
        raise ModeUnavailable(
            f"provider {provider.name!r} has only the automatic mode; it cannot set {mode}"
        )
    check(mode)


def parse_session_id(raw: str) -> UUID:
    """Accept only a full, canonical UUID: no prefixes, braces or URN forms."""
    try:
        value = UUID(raw)
    except ValueError, AttributeError, TypeError:
        raise InvalidIdentifier(f"{raw!r} is not a valid session identifier") from None
    if str(value) != raw.lower():
        raise InvalidIdentifier(f"{raw!r} is not a valid session identifier")
    return value


class SessionService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        data_dir: Path,
        provider_factory: ProviderFactory,
        default_provider: str,
        timeout_s: float,
        *,
        answer_notice: str | None = None,
        deep_timeout_s: float | None = None,
    ) -> None:
        self._conn = conn
        # The deadline of a question in `deep` mode without one of its own (response-mode D6).
        self._deep_timeout_s = timeout_s if deep_timeout_s is None else max(deep_timeout_s,
                                                                            timeout_s)
        # Sent first with every plain question (`ask`, `ask_taken`), never with a Skill step
        # (prompt-economy D3). None: no notice.
        self._answer_notice = answer_notice
        self._data_dir = data_dir
        self._provider_factory = provider_factory
        self._default_provider = default_provider
        self._timeout_s = timeout_s

    @property
    def answer_notice(self) -> str | None:
        """The notice plain questions carry, to show it where the memory block is shown."""
        return self._answer_notice

    # -- recovery ---------------------------------------------------------------------------

    def recover(self) -> list[UUID]:
        """Mark as uncertain the requests whose owner process is gone. Never resends."""
        recovered: list[UUID] = []
        for session_id, request_ids in repo.in_flight_requests(self._conn).items():
            lock = SessionLock(self._data_dir, session_id)
            if not lock.acquire():
                continue  # a live process still owns this session
            try:
                with transaction(self._conn):
                    for request_id in request_ids:
                        repo.set_request_status(
                            self._conn,
                            request_id,
                            RequestStatus.UNCERTAIN,
                            error_code="interrupted",
                        )
                        repo.insert_audit(
                            self._conn,
                            event_type="request.status",
                            outcome=RequestStatus.UNCERTAIN.value,
                            actor="recovery",
                            session_id=session_id,
                            request_id=request_id,
                        )
                    repo.set_session_status(self._conn, session_id, SessionStatus.UNCERTAIN)
                recovered.extend(request_ids)
            finally:
                lock.release()
        return recovered

    # -- sessions ---------------------------------------------------------------------------

    def create_session(self, name: str, project_id: str | None = None) -> Session:
        if not name.strip():
            raise InvalidInput("the session name must not be empty")
        if not is_valid_unicode(name):
            raise InvalidInput("the session name is not valid Unicode text")
        self._provider_factory(self._default_provider)  # must exist before anything is stored
        now = datetime.now(UTC)
        session = Session(
            session_id=uuid7(),
            name=name.strip(),
            project_id=project_id or None,
            provider=self._default_provider,
            status=SessionStatus.CREATED,
            created_at=now,
            updated_at=now,
        )
        with transaction(self._conn):
            repo.insert_session(self._conn, session)
            repo.insert_audit(
                self._conn,
                event_type="session.created",
                outcome="ok",
                actor="cli",
                session_id=session.session_id,
            )
        return session

    def list_sessions(self) -> list[Session]:
        return repo.list_sessions(self._conn)

    def recent_sessions(self, limit: int) -> list[Session]:
        return repo.recent_sessions(self._conn, limit)

    def history(self, raw_session_id: str) -> list[HistoryEntry]:
        session = self._require_session(raw_session_id)
        return repo.history(self._conn, session.session_id)

    def _require_session(self, raw_session_id: str) -> Session:
        session_id = parse_session_id(raw_session_id)
        session = repo.get_session(self._conn, session_id)
        if session is None:
            raise SessionNotFound(f"session {session_id} does not exist")
        return session

    # -- asking -----------------------------------------------------------------------------

    def check_project_question(self, raw_session_id: str, prompt: str, project: str) -> None:
        """Refuse a question with project memory before the vault is read (D7).

        The session and the prompt are checked first, as for any question (nothing is
        recorded if they fail). Then the project: a valid identifier, and exactly the one the
        session was created with, because a remote conversation remembers what it was sent and
        two projects must never meet in one session. A refused project leaves a
        `memory.context denied` audit event, without paths or text.
        """
        session = self._require_session(raw_session_id)
        if not prompt.strip():
            raise InvalidInput("the prompt must not be empty")
        try:
            validate_project_slug(project)
        except InvalidProject:
            self._deny(session.session_id)
            raise
        self._check_project(session, project)

    def deny_project_question(self, raw_session_id: str) -> None:
        """Record the refusal of a question with project memory refused after the checks."""
        self._deny(self._require_session(raw_session_id).session_id)

    def _deny(self, session_id: UUID) -> None:
        with transaction(self._conn):
            repo.insert_audit(
                self._conn,
                event_type="memory.context",
                outcome="denied",
                actor="cli",
                session_id=session_id,
            )

    def _check_project(self, session: Session, project: str) -> None:
        if session.project_id == project:
            return
        self._deny(session.session_id)
        if session.project_id is None:
            raise ProjectMismatch(
                f"session {session.session_id} has no project; "
                "create a session with --project to ask with project memory"
            )
        raise ProjectMismatch(
            f"session {session.session_id} belongs to another project; "
            "use the project it was created with, or another session"
        )

    async def ask(
        self,
        raw_session_id: str,
        prompt: str,
        context: ProjectContext | None = None,
        *,
        mode: str | None = None,
    ) -> LLMResponse:
        """Ask a question. With `context`, the memory block goes before it but is never stored.
        With `mode`, the session's response mode is set first and kept (response-mode D10)."""
        session = self._require_session(raw_session_id)
        chosen = parse_mode(mode) if mode is not None else None
        if not prompt.strip():
            raise InvalidInput("the prompt must not be empty")
        if not is_valid_unicode(prompt):
            raise InvalidInput("the prompt is not valid Unicode text (it has a lone surrogate)")
        if context is not None:
            self._check_project(session, context.project)
        self._provider_factory(self._default_provider)  # a misconfigured provider stops here
        provider = self._provider_factory(session.provider)
        lock = SessionLock(self._data_dir, session.session_id)
        if not lock.acquire():
            raise SessionBusy(f"session {session.session_id} already has a question in progress")
        try:
            return await self._ask_locked(session.session_id, provider, prompt, context,
                                          notice=self._answer_notice, set_mode=chosen)
        finally:
            lock.release()

    @property
    def timeout_s(self) -> float:
        return self._timeout_s

    @property
    def longest_timeout_s(self) -> float:
        """The longest deadline a question may get: the one of `deep` (response-mode D6)."""
        return max(self._timeout_s, self._deep_timeout_s)

    def set_mode(
        self, session_id: UUID, provider: LLMProvider, raw_mode: str | ResponseMode
    ) -> ResponseMode:
        """Set the session's response mode, for a caller that holds the session or is about to
        ask in it (response-mode D1, D5). It only writes the session row and an audit event:
        nothing is sent and the provider opens nothing. A mode the provider cannot set is
        refused and nothing changes."""
        mode = raw_mode if isinstance(raw_mode, ResponseMode) else parse_mode(raw_mode)
        session = self._require_session(str(session_id))
        check_mode(provider, mode)
        with transaction(self._conn):
            repo.set_session_mode(self._conn, session.session_id, mode)
            repo.insert_audit(
                self._conn,
                event_type="session.mode",
                outcome=mode.value,
                actor="cli",
                session_id=session.session_id,
            )
        return mode

    def last_request_modes(
        self, session_id: UUID
    ) -> tuple[ResponseMode | None, ResponseMode | None] | None:
        """(requested, confirmed) mode of the session's last request, or None without one."""
        requests = repo.session_requests(self._conn, session_id)
        if not requests:
            return None
        return repo.request_modes(self._conn, session_id).get(requests[-1][0])

    def request_modes(
        self, session: Session
    ) -> dict[str, tuple[ResponseMode | None, ResponseMode | None]]:
        return repo.request_modes(self._conn, session.session_id)

    def requests(self, session: Session) -> list[tuple[str, str, str]]:
        return repo.session_requests(self._conn, session.session_id)

    def take_session(self, raw_session_id: str) -> tuple[Session, SessionLock]:
        """Hold a session for a caller that asks several questions (interactive-shell D4).

        The caller keeps the returned lock until it is done and releases it; while it is held,
        `ask`, a skill run and another conversation on this session are refused as busy. The
        lock is the operating system's: it is released if the process dies.
        """
        session = self._require_session(raw_session_id)
        lock = SessionLock(self._data_dir, session.session_id)
        if not lock.acquire():
            raise SessionBusy(f"session {session.session_id} is in use by another process")
        return session, lock

    async def ask_taken(
        self,
        session_id: UUID,
        provider: LLMProvider,
        prompt: str,
        context: ProjectContext | None = None,
        *,
        attachment: str | None = None,
        recall: Recall | None = None,
    ) -> LLMResponse:
        """`ask` for a caller that holds the session (`take_session`), with the same checks,
        states, deadline and no-resend rules. `attachment` goes to the provider between the
        memory block and the question and, like the memory block, is never stored. `recall`
        (memory-recall): the memory line, the preferences and the start block of the
        conversation, before the project block."""
        session = self._require_session(str(session_id))
        if not prompt.strip():
            raise InvalidInput("the prompt must not be empty")
        if not is_valid_unicode(prompt) or (
            attachment is not None and not is_valid_unicode(attachment)
        ):
            raise InvalidInput("the prompt is not valid Unicode text (it has a lone surrogate)")
        if context is not None:
            self._check_project(session, context.project)
        sent = prompt if attachment is None else f"{attachment}\n\n{prompt}"
        return await self._ask_locked(session.session_id, provider, sent, context,
                                      stored_text=prompt, notice=self._answer_notice,
                                      recall=recall)

    async def ask_plan(
        self,
        session_id: UUID,
        provider: LLMProvider,
        question: str,
        instructions: str,
        context: ProjectContext | None = None,
        *,
        attachment: str | None = None,
        stored_text: str,
        link: RequestLink | None = None,
        recall: Recall | None = None,
    ) -> LLMResponse:
        """A `/plan` question (code-mode D8) from a caller that holds the session: `ask_taken`
        with the harness's plan instructions in the place of the answer notice (the answer
        style never applies to a plan). Same checks, states, deadline, size check of the whole
        text before anything is recorded, and no resend. Only `stored_text` is ever stored,
        and only when the provider's content is synthetic."""
        session = self._require_session(str(session_id))
        if not question.strip():
            raise InvalidInput("the question of /plan must not be empty")
        if not is_valid_unicode(question) or (
            attachment is not None and not is_valid_unicode(attachment)
        ):
            raise InvalidInput("the prompt is not valid Unicode text (it has a lone surrogate)")
        if context is not None:
            self._check_project(session, context.project)
        sent = question if attachment is None else f"{attachment}\n\n{question}"
        return await self._ask_locked(session.session_id, provider, sent, context,
                                      stored_text=stored_text, notice=instructions,
                                      notice_name=PLAN_NOTICE_NAME, link=link, recall=recall)

    async def ask_loop_turn(
        self,
        session_id: UUID,
        provider: LLMProvider,
        text: str,
        *,
        stored_text: str,
        link: RequestLink,
    ) -> LLMResponse:
        """A turn after the first of an `/agent` loop (code-mode A3), from a caller that holds
        the session: `text` is the whole of what is sent, composed and shown by the loop (the
        harness's notice, the data block, the grammar), with no answer notice and no memory
        block. Same states, deadline (the session's mode), size check before anything is
        recorded, and no resend. `stored_text` is a short label, never the results; `link`
        records the turn in the transaction that records the request."""
        self._require_session(str(session_id))
        if not text.strip() or not is_valid_unicode(text):
            raise InvalidInput("a loop turn must be non-empty, valid Unicode text")
        return await self._ask_locked(session_id, provider, text, None,
                                      stored_text=stored_text, link=link)

    def require_session(self, raw_session_id: str) -> Session:
        return self._require_session(raw_session_id)

    def limit_hint(self, session_id: UUID) -> str:
        """usage-stats: the line said after a request that may have met the daily limit."""
        from harness import usage

        session = repo.get_session(self._conn, session_id)
        return usage.limit_hint(self._conn, session.provider if session else "the provider")

    def provider_for(self, session: Session) -> LLMProvider:
        """The provider of a session, after checking the configured one exists."""
        self._provider_factory(self._default_provider)
        return self._provider_factory(session.provider)

    async def ask_with_lock_held(
        self,
        session_id: UUID,
        provider: LLMProvider,
        prompt: str,
        context: ProjectContext | None = None,
        *,
        stored_text: str,
        timeout_s: float,
    ) -> LLMResponse:
        """A question from a caller that already holds the session lock (skill-engine D7).

        Same states, deadline and no-resend rules as `ask`. `stored_text` is what the history
        keeps as the question (when the provider is synthetic) instead of `prompt`.
        """
        return await self._ask_locked(
            session_id, provider, prompt, context, stored_text=stored_text, timeout_s=timeout_s
        )

    async def _ask_locked(
        self,
        session_id: UUID,
        provider: LLMProvider,
        prompt: str,
        context: ProjectContext | None = None,
        *,
        stored_text: str | None = None,
        timeout_s: float | None = None,
        notice: str | None = None,
        notice_name: str = CONCISE_NOTICE_NAME,
        set_mode: ResponseMode | None = None,
        link: RequestLink | None = None,
        recall: Recall | None = None,
    ) -> LLMResponse:
        # Read under the session lock: nobody else can change the session until it is released.
        session = repo.get_session(self._conn, session_id)
        assert session is not None
        if session.status is SessionStatus.CLOSED:
            raise SessionClosed(
                f"session {session_id} is closed: its remote conversation could not be found "
                "again. Create a new session"
            )
        # `ask --mode`: kept only once nothing below refuses the question before recording it
        # (review 2026-11-27, finding 7).
        mode = set_mode if set_mode is not None else session.response_mode
        if timeout_s is not None:
            deadline_s = timeout_s  # a skill step keeps its own (response-mode D6)
        else:
            deadline_s = self._deep_timeout_s if mode is ResponseMode.DEEP else self._timeout_s
        # The provider receives the answer notice, the memory block and the question; only the
        # question is ever stored, and only when the provider's content is synthetic (D7). The
        # notice is inside the request's prompt, so the provider's size check counts it.
        sent_text = compose_prompt(context, prompt) if context is not None else prompt
        # memory-recall D2, D6, D7: the memory line closes the harness's instructions, then the
        # preferences and the start block go, before the project block and the question.
        if recall is not None and recall.blocks:
            sent_text = "\n\n".join([*recall.blocks, sent_text])
        if recall is not None and recall.rule:
            notice = recall.rule if notice is None else f"{notice}\n{recall.rule}"
        # memory-recall D14: the line that takes back, or replaces, the section the
        # conversation received.
        for line in (recall.retraction, recall.replacement) if recall is not None else ():
            if line:
                notice = line if notice is None else f"{notice}\n{line}"
        sent_text = with_notice(notice, sent_text)
        check = getattr(provider, "check", None)
        if check is not None:
            try:
                check(sent_text)  # configuration, measurement, size: before anything is recorded
            except PromptTooLong as exc:
                raise PromptTooLong(f"{exc}. "
                                    f"{_own_share(sent_text, prompt, context, notice, notice_name, recall)}"
                                    ) from None
        check_mode(provider, mode)  # a mode the provider cannot set: refused, nothing recorded
        if set_mode is not None:
            self.set_mode(session_id, provider, set_mode)
        with_events = accepts_events(provider)
        with_modes = _accepts(provider, "on_mode")
        warnings: list[str] = []
        cut: list[bool] = []
        if session.status is SessionStatus.UNCERTAIN:
            warnings.append(
                "this session has an earlier uncertain request; it was not resent "
                "and stays in the history"
            )
            if with_events and session.remote_ref is None:
                warnings.append(
                    "that request never got a remote conversation reference, so this question "
                    "opens a new remote conversation; the earlier one may be left orphaned at "
                    "the provider"
                )
        request = LLMRequest(
            request_id=uuid7(),
            session_id=session_id,
            prompt=sent_text,
            timeout_s=deadline_s,
            remote_ref=session.remote_ref,
            mode=mode,
            # Turns the remote conversation must show: those completed in it (none without one).
            completed_turns=(repo.completed_in_remote(self._conn, session_id)
                             if session.remote_ref is not None
                             else repo.completed_requests(self._conn, session_id)),
        )
        store_content = provider.synthetic_content
        question = prompt if stored_text is None else stored_text
        with transaction(self._conn):
            repo.insert_request(self._conn, request.request_id, session_id, mode)
            repo.insert_message(
                self._conn,
                session_id=session_id,
                request_id=request.request_id,
                role="user",
                content=question if store_content else None,
            )
            parts = _provenance(context, recall)
            for part, path, sha256, size, truncated in parts:
                repo.insert_request_context(
                    self._conn,
                    request_id=request.request_id,
                    note_path=path,
                    sha256=sha256,
                    size_bytes=size,
                    truncated=truncated,
                    part=part,
                )
            if context is not None or parts:
                repo.insert_audit(
                    self._conn,
                    event_type="memory.context",
                    outcome="ok",
                    actor="cli",
                    session_id=session_id,
                    request_id=request.request_id,
                )
            if link is not None:
                link(self._conn, request.request_id)  # in this transaction: both or neither
            self._audit(request, RequestStatus.PENDING)

        sent = False

        def on_sent() -> None:
            nonlocal sent
            if sent:
                return
            sent = True
            with transaction(self._conn):
                repo.set_request_status(self._conn, request.request_id, RequestStatus.RUNNING)
                self._audit(request, RequestStatus.RUNNING)

        provider_name = provider.name
        confirmed: list[ResponseMode] = []

        def on_mode(reported: object) -> None:
            """The mode the provider confirmed, stored at once (response-mode D5). A later
            report is the page changing mode during the answer (D4)."""
            try:
                value = ResponseMode(reported)
            except ValueError:
                warnings.append(
                    "the provider reported a response mode of an unexpected shape; it was not stored"
                )
                return
            if confirmed and value is not confirmed[-1]:
                warnings.append(
                    f"the page switched the response mode to {value} during the answer (this "
                    f"session asked for {mode}); the record says {value}"
                )
            confirmed.append(value)
            with transaction(self._conn):
                repo.set_confirmed_mode(self._conn, request.request_id, value)

        class Events:
            """What the provider reports while it works, stored at once in its own transaction."""

            @staticmethod
            def bound(remote_ref: str) -> None:
                if not REMOTE_REF.fullmatch(remote_ref):
                    warnings.append(
                        "the provider reported a remote reference of an unexpected shape; "
                        "it was not stored"
                    )
                    return
                try:
                    with transaction(self._conn):
                        if repo.bind_remote_ref(self._conn, session_id, remote_ref):
                            repo.insert_audit(
                                self._conn,
                                event_type="session.bound",
                                outcome="ok",
                                actor=provider_name,
                                session_id=session_id,
                                request_id=request.request_id,
                            )
                except repo.RemoteRefTaken:
                    # The prompt went into a conversation another session owns (SEC-02): its
                    # answer mixes both contexts, so it is neither bound nor shown.
                    with transaction(self._conn):
                        repo.insert_audit(
                            self._conn,
                            event_type="session.bound",
                            outcome="refused_taken",
                            actor=provider_name,
                            session_id=session_id,
                            request_id=request.request_id,
                        )
                    warnings.append(
                        "the provider reported a remote conversation that belongs to another "
                        "session; this session was not bound to it and its answer is not shown"
                    )
                    raise RemoteConversationTaken(
                        "the remote conversation belongs to another session"
                    ) from None

            @staticmethod
            def warn(text: str) -> None:
                warnings.append(safe_foreign_line(text).text)

            @staticmethod
            def truncated() -> None:
                cut.append(True)

        started = time.monotonic()

        def finish(
            status: RequestStatus,
            *,
            text: str | None = None,
            error_code: str | None = None,
            detail: str | None = None,
            closes_session: bool = False,
        ) -> LLMResponse:
            duration_ms = int((time.monotonic() - started) * 1000)
            with transaction(self._conn):
                if text is not None:
                    repo.insert_message(
                        self._conn,
                        session_id=session_id,
                        request_id=request.request_id,
                        role="assistant",
                        content=text if store_content else None,
                    )
                repo.set_request_status(
                    self._conn,
                    request.request_id,
                    status,
                    error_code=error_code,
                    duration_ms=duration_ms,
                )
                session_status = {
                    RequestStatus.COMPLETED: SessionStatus.ACTIVE,
                    RequestStatus.UNCERTAIN: SessionStatus.UNCERTAIN,
                    RequestStatus.AUTHENTICATION_REQUIRED: SessionStatus.AUTHENTICATION_REQUIRED,
                }.get(status)
                if closes_session:
                    session_status = SessionStatus.CLOSED
                if session_status is not None:
                    repo.set_session_status(self._conn, session_id, session_status)
                self._audit(request, status)
            return LLMResponse(
                request_id=request.request_id,
                session_id=session_id,
                status=status,
                text=text,
                duration_ms=duration_ms,
                detail=detail,
                warnings=tuple(warnings),
                truncated=bool(cut) and text is not None,
                error_code=error_code,
            )

        try:
            async with asyncio.timeout(deadline_s):
                extra: dict[str, object] = {}
                if with_events:
                    extra["events"] = Events()
                if with_modes:
                    extra["on_mode"] = on_mode
                text = await provider.ask(request, on_sent, **extra)  # type: ignore[call-arg]
        except TimeoutError as exc:
            if sent:
                return finish(
                    RequestStatus.UNCERTAIN,
                    error_code="timeout_after_send",
                    detail="the deadline expired after the prompt was sent; "
                    "it may have reached the provider and was not resent",
                )
            return finish(
                RequestStatus.TIMEOUT,
                error_code="timeout_before_send",
                detail=str(reason)
                if (reason := timeout_on_its_way(exc)) is not None
                else "the deadline expired before the prompt was sent",
            )
        except asyncio.CancelledError:
            # Ctrl+C or cancellation: record what is known, then let the interruption continue.
            if sent:
                finish(RequestStatus.UNCERTAIN, error_code="interrupted")
            else:
                finish(RequestStatus.FAILED, error_code="interrupted_before_send")
            raise
        except PromptNotSent as exc:
            # Everything the page shows says the prompt never left (copilot-turn-speed D13):
            # failed, not uncertain, so the session stays as it was. Never a certainty on the
            # screen (owner's decision of 2026-11-30, D13 limit 3): where to look first.
            return finish(
                RequestStatus.FAILED,
                error_code=NOT_SENT,
                detail=f"probably not sent: {exc}. {NOT_SENT_ADVICE}",
            )
        except (ProviderUncertain, AuthenticationRequired, RemoteConversationLost) as exc:
            # After `on_sent` the prompt may have arrived: whatever the reason, it is uncertain
            # and never resent (D5). Before it, each has its own state.
            if sent or isinstance(exc, ProviderUncertain):
                return finish(
                    RequestStatus.UNCERTAIN,
                    error_code=type(exc).__name__,
                    detail=f"{exc}; the prompt may have reached the provider and was not resent",
                )
            if isinstance(exc, AuthenticationRequired):
                return finish(
                    RequestStatus.AUTHENTICATION_REQUIRED,
                    error_code=type(exc).__name__,
                    detail=str(exc),
                )
            return finish(
                RequestStatus.FAILED,
                error_code=type(exc).__name__,
                detail=str(exc),
                closes_session=True,
            )
        except Exception as exc:
            return finish(
                RequestStatus.FAILED,
                error_code=type(exc).__name__,
                detail=f"the provider reported an error: {exc}",
            )
        if not is_valid_unicode(text):
            # The answer arrived but cannot be stored or shown: a controlled failure (8.6).
            return finish(
                RequestStatus.FAILED,
                error_code="invalid_text",
                detail="the provider's answer is not valid Unicode text; it was not kept",
            )
        if with_modes and mode is not ResponseMode.AUTO and not confirmed:
            warnings.append(f"the provider did not confirm the response mode {mode}")
        return finish(RequestStatus.COMPLETED, text=text)

    def _audit(self, request: LLMRequest, status: RequestStatus) -> None:
        repo.insert_audit(
            self._conn,
            event_type="request.status",
            outcome=status.value,
            actor="cli",
            session_id=request.session_id,
            request_id=request.request_id,
        )
