from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from arxivstream.retrieval.models import (
    CitationEvidence,
    RetrievalDocument,
    RetrievalResult,
    SearchHit,
    SearchRequest,
)
from arxivstream.retrieval.protocols import RetrievalBackend


@dataclass(slots=True)
class _BackendHealth:
    failures: int = 0
    retry_after: float = 0.0


class AllBackendsFailedError(RuntimeError):
    pass


class FederatedRetriever:
    def __init__(
        self,
        backends: Sequence[RetrievalBackend],
        *,
        rrf_constant: int = 60,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> None:
        if not backends:
            raise ValueError("at least one retrieval backend is required")
        self.backends = tuple(backends)
        self.rrf_constant = rrf_constant
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._health = {backend.name: _BackendHealth() for backend in backends}

    async def search(self, request: SearchRequest) -> RetrievalResult:
        now = time.monotonic()
        active = [
            backend for backend in self.backends if self._health[backend.name].retry_after <= now
        ]
        degraded = [backend.name for backend in self.backends if backend not in active]
        if not active:
            active = list(self.backends)
            degraded.clear()
        outcomes = await asyncio.gather(
            *(self._search_one(backend, request) for backend in active),
            return_exceptions=True,
        )
        ranked_lists: list[list[SearchHit]] = []
        for backend, outcome in zip(active, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                self._record_failure(backend.name)
                degraded.append(backend.name)
            else:
                self._record_success(backend.name)
                ranked_lists.append(outcome)
        if not ranked_lists:
            raise AllBackendsFailedError(
                f"all retrieval backends failed: {', '.join(sorted(set(degraded)))}"
            )
        hits = reciprocal_rank_fusion(
            ranked_lists,
            limit=request.limit,
            rank_constant=self.rrf_constant,
        )
        return RetrievalResult(
            hits=tuple(hits),
            evidence=tuple(to_evidence(hit) for hit in hits),
            degraded_backends=tuple(sorted(set(degraded))),
        )

    async def _search_one(
        self,
        backend: RetrievalBackend,
        request: SearchRequest,
    ) -> list[SearchHit]:
        async with asyncio.timeout(request.timeout_seconds):
            return await backend.search(request)

    def _record_failure(self, name: str) -> None:
        health = self._health[name]
        health.failures += 1
        if health.failures >= self.failure_threshold:
            health.retry_after = time.monotonic() + self.cooldown_seconds

    def _record_success(self, name: str) -> None:
        self._health[name] = _BackendHealth()

    async def ensure_indexes(self) -> None:
        await asyncio.gather(*(backend.ensure_index() for backend in self.backends))

    async def index(self, documents: Sequence[RetrievalDocument]) -> None:
        results = await asyncio.gather(
            *(backend.index(documents) for backend in self.backends),
            return_exceptions=True,
        )
        errors = [result for result in results if isinstance(result, Exception)]
        if errors:
            raise ExceptionGroup("one or more retrieval projections failed", errors)

    async def delete(self, document_id: str) -> None:
        results = await asyncio.gather(
            *(backend.delete(document_id) for backend in self.backends),
            return_exceptions=True,
        )
        errors = [result for result in results if isinstance(result, Exception)]
        if errors:
            raise ExceptionGroup("one or more retrieval deletions failed", errors)

    async def close(self) -> None:
        await asyncio.gather(*(backend.close() for backend in self.backends))


def reciprocal_rank_fusion(
    ranked_lists: Iterable[Sequence[SearchHit]],
    *,
    limit: int,
    rank_constant: int = 60,
) -> list[SearchHit]:
    scores: dict[str, float] = {}
    best: dict[str, SearchHit] = {}
    backends: dict[str, list[str]] = {}
    for ranked in ranked_lists:
        seen: set[str] = set()
        for rank, hit in enumerate(ranked, start=1):
            if hit.chunk_id in seen:
                continue
            seen.add(hit.chunk_id)
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rank_constant + rank)
            if hit.chunk_id not in best or hit.score > best[hit.chunk_id].score:
                best[hit.chunk_id] = hit
            names = backends.setdefault(hit.chunk_id, [])
            for name in hit.matched_backends or (hit.backend,):
                if name not in names:
                    names.append(name)
    ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))[:limit]
    return [
        SearchHit(
            chunk_id=best[chunk_id].chunk_id,
            document_id=best[chunk_id].document_id,
            text=best[chunk_id].text,
            score=scores[chunk_id],
            backend="federated",
            modality=best[chunk_id].modality,
            source_uri=best[chunk_id].source_uri,
            title=best[chunk_id].title,
            page=best[chunk_id].page,
            section=best[chunk_id].section,
            metadata=best[chunk_id].metadata,
            matched_backends=tuple(backends[chunk_id]),
        )
        for chunk_id in ordered
    ]


def to_evidence(hit: SearchHit, *, max_quote_chars: int = 800) -> CitationEvidence:
    quote = " ".join(hit.text.split())
    if len(quote) > max_quote_chars:
        quote = f"{quote[: max_quote_chars - 1].rstrip()}…"
    return CitationEvidence(
        chunk_id=hit.chunk_id,
        document_id=hit.document_id,
        quote=quote,
        source_uri=hit.source_uri,
        title=hit.title,
        page=hit.page,
        section=hit.section,
        modality=hit.modality,
        score=hit.score,
        backends=hit.matched_backends or (hit.backend,),
    )
