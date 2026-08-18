from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from arxivstream.retrieval.federated import FederatedRetriever, reciprocal_rank_fusion
from arxivstream.retrieval.models import RetrievalDocument, SearchHit, SearchRequest


def hit(chunk_id: str, backend: str, score: float = 1.0) -> SearchHit:
    return SearchHit(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        text=f"evidence for {chunk_id}",
        score=score,
        backend=backend,
        matched_backends=(backend,),
    )


class FakeBackend:
    def __init__(
        self,
        name: str,
        hits: Sequence[SearchHit] = (),
        *,
        delay: float = 0,
        error: Exception | None = None,
    ) -> None:
        self.name = name
        self.hits = list(hits)
        self.delay = delay
        self.error = error
        self.indexed: list[RetrievalDocument] = []
        self.deleted: list[str] = []

    async def ensure_index(self) -> None:
        return None

    async def index(self, documents: Sequence[RetrievalDocument]) -> None:
        self.indexed.extend(documents)

    async def delete(self, document_id: str) -> None:
        self.deleted.append(document_id)

    async def search(self, request: SearchRequest) -> list[SearchHit]:
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.hits[: request.limit]

    async def close(self) -> None:
        return None


def test_rrf_deduplicates_stable_chunk_ids() -> None:
    results = reciprocal_rank_fusion(
        [
            [hit("a", "qdrant"), hit("b", "qdrant")],
            [hit("b", "opensearch"), hit("a", "opensearch")],
        ],
        limit=10,
    )

    assert {item.chunk_id for item in results} == {"a", "b"}
    assert results[0].matched_backends == ("qdrant", "opensearch")


@pytest.mark.asyncio
async def test_federated_search_falls_back_on_backend_error() -> None:
    good = FakeBackend("qdrant", [hit("a", "qdrant")])
    failed = FakeBackend("opensearch", error=RuntimeError("down"))

    result = await FederatedRetriever([good, failed]).search(SearchRequest(query="query"))

    assert [item.chunk_id for item in result.hits] == ["a"]
    assert result.degraded_backends == ("opensearch",)
    assert result.evidence[0].quote == "evidence for a"


@pytest.mark.asyncio
async def test_federated_search_enforces_per_backend_timeout() -> None:
    slow = FakeBackend("slow", [hit("late", "slow")], delay=0.05)
    fast = FakeBackend("fast", [hit("now", "fast")])

    result = await FederatedRetriever([slow, fast]).search(
        SearchRequest(query="query", timeout_seconds=0.01)
    )

    assert [item.chunk_id for item in result.hits] == ["now"]
    assert result.degraded_backends == ("slow",)


@pytest.mark.asyncio
async def test_index_and_delete_fan_out() -> None:
    first = FakeBackend("first")
    second = FakeBackend("second")
    retriever = FederatedRetriever([first, second])
    document = RetrievalDocument(chunk_id="c", document_id="d", text="text")

    await retriever.index([document])
    await retriever.delete("d")

    assert first.indexed == second.indexed == [document]
    assert first.deleted == second.deleted == ["d"]
