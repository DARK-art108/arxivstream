"""FastMCP tools and resources backed by injectable services."""

from __future__ import annotations

import json

from fastmcp import FastMCP

from arxivstream.agents.service import AgentService
from arxivstream.retrieval.models import SearchRequest


def create_mcp_server(service: AgentService) -> FastMCP:
    mcp = FastMCP(
        "arxivstream",
        instructions="Search research and return grounded answers with source citations.",
    )

    @mcp.tool(annotations={"readOnlyHint": True})
    async def ask_research(query: str, limit: int = 8) -> dict[str, object]:
        """Answer a research question from indexed evidence."""
        answer = await service.ask(query, limit=limit)
        return {
            "answer": answer.answer,
            "citations": [
                {
                    "chunk_id": item.chunk_id,
                    "document_id": item.document_id,
                    "quote": item.quote,
                    "source_uri": item.source_uri,
                    "title": item.title,
                    "page": item.page,
                }
                for item in answer.citations
            ],
            "degraded_backends": list(answer.degraded_backends),
        }

    @mcp.tool(annotations={"readOnlyHint": True})
    async def search_papers(query: str, limit: int = 10) -> dict[str, object]:
        """Search indexed papers and return ranked evidence."""
        result = await service.retriever.search(SearchRequest(query=query, limit=limit))
        return {
            "hits": [
                {
                    "chunk_id": item.chunk_id,
                    "document_id": item.document_id,
                    "text": item.text,
                    "score": item.score,
                    "source_uri": item.source_uri,
                }
                for item in result.hits
            ],
            "degraded_backends": list(result.degraded_backends),
        }

    @mcp.resource("arxivstream://health", mime_type="application/json")
    def health() -> str:
        """Return server readiness."""
        return json.dumps({"status": "ok"})

    @mcp.resource("arxivstream://capabilities", mime_type="application/json")
    def capabilities() -> str:
        """Describe the research interfaces exposed by this server."""
        return json.dumps(
            {
                "tools": ["ask_research", "search_papers"],
                "citation_required": True,
            }
        )

    return mcp
