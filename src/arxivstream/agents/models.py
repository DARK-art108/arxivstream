"""Provider-neutral contracts for cited agent answers."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class RiskLevel(StrEnum):
    PUBLIC = "public"
    RESTRICTED = "restricted"


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    prompt: str
    system: str | None = None
    model: str | None = None
    max_tokens: int = 1024
    temperature: float = 0.0
    risk: RiskLevel = RiskLevel.PUBLIC
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("prompt must not be blank")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be positive")


@dataclass(frozen=True, slots=True)
class GenerationChunk:
    text: str
    done: bool = False
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class GenerationResult:
    text: str
    model: str
    provider: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None and self.output_tokens is None:
            return None
        return (self.input_tokens or 0) + (self.output_tokens or 0)


@dataclass(frozen=True, slots=True)
class Citation:
    chunk_id: str
    document_id: str
    quote: str
    source_uri: str | None = None
    title: str | None = None
    page: int | None = None


@dataclass(frozen=True, slots=True)
class AgentAnswer:
    answer: str
    citations: tuple[Citation, ...] = ()
    degraded_backends: tuple[str, ...] = ()
    cache_hit: bool = False
    thread_id: str | None = None
    message_id: str | None = None
    provider: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


@dataclass(frozen=True, slots=True)
class ConversationRequest:
    query: str
    user_id: str | None = None
    conversation_id: str | None = None
    limit: int = 8
    filters: dict[str, object] = field(default_factory=dict)
    risk: RiskLevel = RiskLevel.PUBLIC

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query must not be blank")
        if self.limit < 1:
            raise ValueError("limit must be positive")

    @property
    def thread_id(self) -> str:
        if self.conversation_id:
            return self.conversation_id
        identity = self.user_id or "anonymous"
        digest = hashlib.sha256(identity.encode()).hexdigest()
        return uuid.uuid5(uuid.NAMESPACE_URL, f"arxivstream:{digest}").hex
