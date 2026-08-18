"""Focused tests for bounded, grounded agent execution."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from arxivstream.agents.graph import AgentContext, build_graph
from arxivstream.agents.models import GenerationChunk, GenerationRequest, GenerationResult
from arxivstream.retrieval.models import (
    CitationEvidence,
    Modality,
    RetrievalResult,
    SearchRequest,
)


class Retriever:
    def __init__(self, evidence: tuple[CitationEvidence, ...]) -> None:
        self.evidence = evidence
        self.calls = 0

    async def search(self, request: SearchRequest) -> RetrievalResult:
        del request
        self.calls += 1
        return RetrievalResult(hits=(), evidence=self.evidence)


class LLM:
    async def generate(self, request: GenerationRequest) -> GenerationResult:
        if "Is this evidence relevant" in request.prompt:
            text = "YES"
        elif "Rewrite this research query" in request.prompt:
            text = "research paper transformers"
        else:
            text = "Transformers use attention [chunk-1]."
        return GenerationResult(text=text, model="fake", provider="openai")

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        del request
        yield GenerationChunk(text="", done=True)

    async def close(self) -> None:
        return None


def evidence() -> CitationEvidence:
    return CitationEvidence(
        chunk_id="chunk-1",
        document_id="doc-1",
        quote="Transformers use attention.",
        source_uri="https://arxiv.org/abs/1706.03762",
        title="Attention Is All You Need",
        page=1,
        section="Introduction",
        modality=Modality.TEXT,
        score=1.0,
        backends=("qdrant",),
    )


@pytest.mark.asyncio
async def test_graph_returns_only_grounded_cited_evidence() -> None:
    retriever = Retriever((evidence(),))
    result = await build_graph().ainvoke(
        {"query": "What does this research paper use?", "thread_id": "thread-1"},
        context=AgentContext(retriever=retriever, llm=LLM()),
    )
    assert result["grounded"] is True
    assert result["relevant_evidence"] == [evidence()]
    assert "[chunk-1]" in result["answer"]


@pytest.mark.asyncio
async def test_scope_guard_blocks_before_retrieval() -> None:
    retriever = Retriever(())
    result = await build_graph().ainvoke(
        {"query": "What is the best pizza recipe?", "thread_id": "thread-1"},
        context=AgentContext(retriever=retriever, llm=LLM()),
    )
    assert retriever.calls == 0
    assert "outside the supported research scope" in result["answer"]
