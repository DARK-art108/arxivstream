"""Injectable protocols used by agents and interfaces."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any, Protocol

from arxivstream.retrieval.models import RetrievalResult, SearchRequest

from .models import Citation, GenerationChunk, GenerationRequest, GenerationResult, RiskLevel


class LLM(Protocol):
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...

    def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]: ...

    async def close(self) -> None: ...


class Retriever(Protocol):
    async def search(self, request: SearchRequest) -> RetrievalResult: ...


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, *, ttl_seconds: int) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def close(self) -> None: ...


class ConversationRepository(Protocol):
    async def start(self, thread_id: str, *, user_id: str | None, risk: RiskLevel) -> None: ...

    async def record_turn(
        self,
        *,
        thread_id: str,
        message_id: str,
        query: str,
        answer: str,
        evidence: Sequence[Citation],
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        cost_usd: float | None,
        metadata: Mapping[str, Any],
    ) -> None: ...

    async def record_feedback(
        self,
        *,
        thread_id: str,
        message_id: str,
        user_id: str,
        score: int,
        comment: str | None = None,
    ) -> None: ...

    async def recent_messages(self, thread_id: str, *, limit: int) -> Sequence[str]: ...


class CheckpointerFactory(Protocol):
    def create(self) -> Any: ...


class Tracer(Protocol):
    def span(self, name: str, **attributes: Any) -> Any: ...
