"""Cited retrieval-augmented answer service."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict
from typing import cast

from arxivstream.retrieval.models import SearchRequest

from .graph import AgentContext, AgentState, build_graph
from .models import AgentAnswer, Citation, GenerationRequest, RiskLevel
from .protocols import LLM, Cache, ConversationRepository, Retriever


def _prompt(query: str, evidence: list[str]) -> str:
    context = "\n\n".join(evidence)
    return (
        "Answer only from the evidence. Cite claims using [chunk_id]. "
        "If evidence is insufficient, say so.\n\n"
        f"Question: {query}\n\nEvidence:\n{context}"
    )


def _cache_key(
    version: str,
    query: str,
    limit: int,
    filters: dict[str, object],
    risk: RiskLevel,
) -> str:
    payload = json.dumps(
        {
            "version": version,
            "query": query.strip(),
            "limit": limit,
            "filters": filters,
            "risk": risk.value,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return f"agent-answer:{version}:{hashlib.sha256(payload.encode()).hexdigest()}"


class AgentService:
    def __init__(
        self,
        retriever: Retriever,
        llm: LLM,
        *,
        cache: Cache | None = None,
        conversations: ConversationRepository | None = None,
        checkpointer: object | None = None,
        cache_version: str = "v1",
        cache_ttl_seconds: int = 21600,
    ) -> None:
        self.retriever = retriever
        self.llm = llm
        self.cache = cache
        self.conversations = conversations
        self.cache_version = cache_version
        self.cache_ttl_seconds = cache_ttl_seconds
        self.graph = build_graph(checkpointer=checkpointer)

    async def ask(
        self,
        query: str,
        *,
        limit: int = 8,
        filters: dict[str, object] | None = None,
        risk: RiskLevel = RiskLevel.PUBLIC,
        thread_id: str | None = None,
        user_id: str | None = None,
    ) -> AgentAnswer:
        resolved_thread_id = (
            thread_id or uuid.uuid5(uuid.NAMESPACE_URL, f"arxivstream:{user_id or 'anonymous'}").hex
        )
        message_id = uuid.uuid4().hex
        resolved_filters = filters or {}
        key = _cache_key(self.cache_version, query, limit, resolved_filters, risk)
        if self.cache is not None and (cached := await self.cache.get(key)) is not None:
            payload = json.loads(cached)
            return AgentAnswer(
                answer=payload["answer"],
                citations=tuple(Citation(**item) for item in payload["citations"]),
                degraded_backends=tuple(payload["degraded_backends"]),
                cache_hit=True,
                thread_id=resolved_thread_id,
                message_id=message_id,
                provider=payload.get("provider"),
                model=payload.get("model"),
                input_tokens=payload.get("input_tokens"),
                output_tokens=payload.get("output_tokens"),
                cost_usd=payload.get("cost_usd"),
            )
        state = await self.graph.ainvoke(
            {
                "query": query,
                "original_query": query,
                "limit": limit,
                "filters": resolved_filters,
                "risk": risk,
                "thread_id": resolved_thread_id,
            },
            {"configurable": {"thread_id": resolved_thread_id}},
            context=AgentContext(
                retriever=self.retriever,
                llm=self.llm,
                conversations=self.conversations,
            ),
        )
        typed_state = cast(AgentState, state)
        citations = tuple(
            Citation(
                chunk_id=item.chunk_id,
                document_id=item.document_id,
                quote=item.quote,
                source_uri=item.source_uri,
                title=item.title,
                page=item.page,
            )
            for item in typed_state.get("relevant_evidence", [])
            if f"[{item.chunk_id}]" in typed_state["answer"]
        )
        answer = AgentAnswer(
            answer=typed_state["answer"],
            citations=citations,
            degraded_backends=tuple(typed_state.get("degraded_backends", [])),
            thread_id=resolved_thread_id,
            message_id=message_id,
            provider=typed_state.get("provider"),
            model=typed_state.get("model"),
            input_tokens=typed_state.get("input_tokens"),
            output_tokens=typed_state.get("output_tokens"),
        )
        if self.conversations is not None:
            await self.conversations.start(resolved_thread_id, user_id=user_id, risk=risk)
            await self.conversations.record_turn(
                thread_id=resolved_thread_id,
                message_id=message_id,
                query=query,
                answer=answer.answer,
                evidence=citations,
                provider=answer.provider or "none",
                model=answer.model or "none",
                input_tokens=answer.input_tokens,
                output_tokens=answer.output_tokens,
                cost_usd=answer.cost_usd,
                metadata={
                    "degraded_backends": list(answer.degraded_backends),
                    "summary": typed_state.get("summary", ""),
                },
            )
        if self.cache is not None:
            await self.cache.set(
                key,
                json.dumps(asdict(answer), separators=(",", ":"), default=str).encode(),
                ttl_seconds=self.cache_ttl_seconds,
            )
        return answer

    async def stream(self, query: str, *, limit: int = 8) -> AsyncIterator[str]:
        result = await self.retriever.search(SearchRequest(query=query, limit=limit))
        evidence = [f"[{item.chunk_id}] {item.quote}" for item in result.evidence]
        stream = self.llm.stream(GenerationRequest(prompt=_prompt(query, evidence)))
        completed_text = ""
        try:
            async for chunk in stream:
                completed_text += chunk.text
                if chunk.text:
                    yield json.dumps({"event": "token", "text": chunk.text})
                if chunk.done:
                    citations = [
                        {
                            "chunk_id": item.chunk_id,
                            "document_id": item.document_id,
                            "quote": item.quote,
                            "source_uri": item.source_uri,
                            "title": item.title,
                            "page": item.page,
                        }
                        for item in result.evidence
                        if f"[{item.chunk_id}]" in completed_text
                    ]
                    yield json.dumps({"event": "done", "citations": citations})
        finally:
            close_stream = getattr(stream, "aclose", None)
            if close_stream is not None:
                await close_stream()

    async def close(self) -> None:
        close_retriever = getattr(self.retriever, "close", None)
        if close_retriever is not None:
            await close_retriever()
        if self.cache is not None:
            await self.cache.close()
        await self.llm.close()
