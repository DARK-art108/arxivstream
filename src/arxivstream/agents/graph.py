"""Typed LangGraph workflow with bounded rewriting and exhaustive routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Never, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from arxivstream.retrieval.models import CitationEvidence, SearchRequest

from .models import GenerationRequest, RiskLevel
from .protocols import LLM, ConversationRepository, Retriever


class AgentState(TypedDict, total=False):
    query: str
    original_query: str
    evidence: list[CitationEvidence]
    relevant_evidence: list[CitationEvidence]
    answer: str
    summary: str
    attempts: int
    max_rewrites: int
    in_scope: bool
    grounded: bool
    risk: RiskLevel
    limit: int
    filters: dict[str, object]
    thread_id: str
    provider: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    degraded_backends: list[str]
    error: str


@dataclass(frozen=True, slots=True)
class AgentContext:
    retriever: Retriever
    llm: LLM
    conversations: ConversationRepository | None = None
    max_rewrites: int = 2
    max_input_chars: int = 4000
    summary_message_limit: int = 12


Route = Literal["retrieve", "fallback", "rewrite", "answer", "finish"]
_RESEARCH_TERMS = frozenset(
    {
        "paper",
        "research",
        "study",
        "model",
        "algorithm",
        "dataset",
        "method",
        "result",
        "arxiv",
        "science",
        "learning",
        "neural",
        "evaluation",
        "experiment",
    }
)


def _assert_never(value: Never) -> Never:
    raise AssertionError(f"unhandled route: {value}")


async def scope_guard(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    query = state["query"].strip()
    if not query or len(query) > runtime.context.max_input_chars:
        return {"in_scope": False, "error": "invalid_input", "attempts": 0}
    normalized = set(query.lower().replace("?", " ").split())
    in_scope = bool(normalized & _RESEARCH_TERMS)
    return {
        "query": query,
        "original_query": state.get("original_query", query),
        "in_scope": in_scope,
        "attempts": state.get("attempts", 0),
    }


def route_scope(state: AgentState) -> Literal["retrieve", "fallback"]:
    return "retrieve" if state.get("in_scope", False) else "fallback"


async def retrieve(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    result = await runtime.context.retriever.search(
        SearchRequest(
            query=state["query"],
            limit=state.get("limit", 8),
            filters=state.get("filters", {}),
        )
    )
    return {
        "evidence": list(result.evidence),
        "degraded_backends": list(result.degraded_backends),
    }


async def grade_documents(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    relevant: list[CitationEvidence] = []
    for item in state.get("evidence", []):
        grade = await runtime.context.llm.generate(
            GenerationRequest(
                system="Return only YES or NO.",
                prompt=(
                    f"Is this evidence relevant to the question?\nQuestion: {state['query']}\n"
                    f"Evidence: {item.quote}"
                ),
                max_tokens=3,
                risk=state.get("risk", RiskLevel.PUBLIC),
            )
        )
        if grade.text.strip().upper().startswith("YES"):
            relevant.append(item)
    return {"relevant_evidence": relevant}


def route_evidence(state: AgentState) -> Literal["answer", "rewrite", "fallback"]:
    if state.get("relevant_evidence"):
        return "answer"
    if state.get("attempts", 0) < state.get("max_rewrites", 2):
        return "rewrite"
    return "fallback"


async def rewrite(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    result = await runtime.context.llm.generate(
        GenerationRequest(
            prompt=f"Rewrite this research query for retrieval only: {state['query']}",
            max_tokens=128,
            risk=state.get("risk", RiskLevel.PUBLIC),
        )
    )
    rewritten = result.text.strip()
    return {
        "query": rewritten or state["query"],
        "attempts": state.get("attempts", 0) + 1,
        "evidence": [],
        "relevant_evidence": [],
    }


async def answer(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    evidence = state.get("relevant_evidence", [])
    context = "\n".join(f"[{item.chunk_id}] {item.quote}" for item in evidence)
    result = await runtime.context.llm.generate(
        GenerationRequest(
            system=(
                "Answer only from supplied evidence. Cite every factual claim with exact "
                "[chunk_id] markers. State when evidence is insufficient."
            ),
            prompt=f"Question: {state['original_query']}\nEvidence:\n{context}",
            risk=state.get("risk", RiskLevel.PUBLIC),
        )
    )
    cited = {item.chunk_id for item in evidence if f"[{item.chunk_id}]" in result.text}
    grounded = bool(cited) and all(
        marker.split("]", 1)[0] in cited for marker in result.text.split("[")[1:] if "]" in marker
    )
    return {
        "answer": result.text,
        "grounded": grounded,
        "provider": result.provider,
        "model": result.model,
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
    }


async def fallback(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    del runtime
    reason = "outside the supported research scope" if not state.get("in_scope") else "insufficient"
    return {
        "answer": f"I cannot answer that: {reason} evidence.",
        "grounded": True,
        "relevant_evidence": [],
    }


def route_grounding(state: AgentState) -> Literal["finish", "fallback"]:
    return "finish" if state.get("grounded", False) else "fallback"


async def summarize(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    repository = runtime.context.conversations
    thread_id = state.get("thread_id")
    if repository is None or not thread_id:
        return {}
    messages = await repository.recent_messages(
        thread_id, limit=runtime.context.summary_message_limit
    )
    if not messages:
        return {}
    result = await runtime.context.llm.generate(
        GenerationRequest(
            system="Summarize the conversation faithfully and concisely.",
            prompt="\n".join(messages),
            max_tokens=256,
            risk=state.get("risk", RiskLevel.PUBLIC),
        )
    )
    return {"summary": result.text}


async def supervisor(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    return {"max_rewrites": runtime.context.max_rewrites}


def build_graph(*, checkpointer: Any | None = None) -> Any:
    builder = StateGraph(state_schema=AgentState, context_schema=AgentContext)
    builder.add_node("supervisor", supervisor)
    builder.add_node("scope_guard", scope_guard)
    builder.add_node("retrieve", retrieve)
    builder.add_node("grade_documents", grade_documents)
    builder.add_node("rewrite", rewrite)
    builder.add_node("answer", answer)
    builder.add_node("summarize", summarize)
    builder.add_node("fallback", fallback)
    builder.add_edge(START, "supervisor")
    builder.add_edge("supervisor", "scope_guard")
    builder.add_conditional_edges("scope_guard", route_scope)
    builder.add_edge("retrieve", "grade_documents")
    builder.add_conditional_edges("grade_documents", route_evidence)
    builder.add_edge("rewrite", "retrieve")
    builder.add_conditional_edges(
        "answer", route_grounding, {"finish": "summarize", "fallback": "fallback"}
    )
    builder.add_edge("summarize", END)
    builder.add_edge("fallback", END)
    return builder.compile(checkpointer=checkpointer)
