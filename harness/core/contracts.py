"""Typed contracts shared by storage, providers and the CLI."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from harness.core.response_mode import ResponseMode


class SessionStatus(StrEnum):
    CREATED = "created"
    ACTIVE = "active"
    AUTHENTICATION_REQUIRED = "authentication_required"
    UNCERTAIN = "uncertain"
    CLOSED = "closed"


class RequestStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    AUTHENTICATION_REQUIRED = "authentication_required"
    UNCERTAIN = "uncertain"


IN_FLIGHT = (RequestStatus.PENDING, RequestStatus.RUNNING)


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Session(_Contract):
    session_id: UUID
    name: str
    project_id: str | None = None
    provider: str
    remote_ref: str | None = None
    status: SessionStatus
    created_at: AwareDatetime
    updated_at: AwareDatetime
    # Remembered for the session (response-mode D5); a session from before it is `auto`.
    response_mode: ResponseMode = ResponseMode.AUTO
    # loop-prompt-economy D6: what the conversation shows of its own work; display only.
    # None: the default (HARNESS_OUTPUT, else concise).
    output_style: Literal["concise", "normal", "explain"] | None = None
    # memory-recall D8: `/recall off|on` (everything of the vault towards the provider) and
    # `/recall prefs off|on` (the owner's preferences only), kept with the session.
    recall: Literal["on", "off"] = "on"
    prefs: Literal["on", "off"] = "on"
    # memory-capture D10: `/capture off|on`, whether its completed turns are written to the vault.
    capture: Literal["on", "off"] = "on"

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the session name must not be empty")
        return value


class LLMRequest(_Contract):
    request_id: UUID
    session_id: UUID
    prompt: str = Field(min_length=1)
    timeout_s: float = Field(gt=0)
    # The session's remote conversation, if a provider bound one, and how many of the
    # session's requests completed (design D5).
    remote_ref: str | None = None
    completed_turns: int = Field(default=0, ge=0)
    # The response mode the provider sets before sending (response-mode D1).
    mode: ResponseMode = ResponseMode.AUTO


class LLMResponse(_Contract):
    request_id: UUID
    session_id: UUID
    status: RequestStatus
    text: str | None = None
    duration_ms: int = Field(ge=0)
    detail: str | None = None
    warnings: tuple[str, ...] = ()
    # The provider read only part of the answer (a size or structure bound): a person gets it
    # with a warning; a Skill never takes it as a step's output.
    truncated: bool = False
    # The request row's error code, when it did not complete (`not_sent`, `timeout_after_send`,
    # an exception's name...): fixed words, for a caller that tells the person what to do.
    error_code: str | None = None


# The error code of a request whose prompt, by everything the page showed, never left
# (copilot-turn-speed D13): the request failed and the session is unchanged. A page can still
# hide a prompt it took (D13, limit 3), so the person is told where to look before repeating.
NOT_SENT = "not_sent"
NOT_SENT_ADVICE = ("Look at the Edge window: if your message is not there, repeat it; if it is "
                   "there, do not repeat it (its answer stays in Edge)")


class HistoryEntry(_Contract):
    request_id: UUID
    request_status: RequestStatus
    role: str
    content: str | None
    created_at: AwareDatetime
    # The mode the request asked for and the one the provider confirmed (response-mode D5);
    # None for requests from before migration 008.
    requested_mode: ResponseMode | None = None
    confirmed_mode: ResponseMode | None = None
