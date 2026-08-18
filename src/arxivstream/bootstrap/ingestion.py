"""Composition root for ingestion processes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from arxivstream.application.ingestion_service import IngestionService
from arxivstream.config import Settings, get_settings
from arxivstream.infrastructure.database.session import Database
from arxivstream.infrastructure.opensearch.store import OpenSearchHybridStore, opensearch_hosts
from arxivstream.infrastructure.qdrant.store import QdrantHybridStore
from arxivstream.infrastructure.storage.s3 import S3Storage
from arxivstream.ingestion.arxiv import ArxivClient
from arxivstream.ingestion.docling import DoclingAdapter
from arxivstream.ingestion.projections import DatabaseProjector, ProjectionWriter
from arxivstream.ingestion.redaction import GLiNEREnricher
from arxivstream.retrieval.embeddings import (
    FastEmbedSpladeEmbedder,
    JinaV3CloudEmbedder,
    JinaV5MultimodalEmbedder,
)


@dataclass(slots=True)
class IngestionRuntime:
    service: IngestionService
    database: Database
    arxiv: ArxivClient
    http_client: httpx.AsyncClient
    qdrant: QdrantHybridStore
    opensearch: OpenSearchHybridStore
    projector: DatabaseProjector

    async def close(self) -> None:
        await self.arxiv.close()
        await self.qdrant.close()
        await self.opensearch.close()
        await self.http_client.aclose()
        await self.database.close()


def create_ingestion_runtime(
    settings: Settings | None = None,
    *,
    project_inline: bool = False,
) -> IngestionRuntime:
    """Create model-backed ingestion; heavyweight imports occur only in this call."""
    resolved = settings or get_settings()
    database = Database(
        resolved.database.url,
        pool_size=resolved.database.pool_size,
    )
    storage = S3Storage(
        resolved.storage.bucket,
        endpoint_url=(
            str(resolved.storage.endpoint_url)
            if resolved.storage.endpoint_url is not None
            else None
        ),
        region_name=resolved.storage.region,
    )
    arxiv = ArxivClient()
    http_client = httpx.AsyncClient(timeout=30)
    jina_key = (
        resolved.models.jina_api_key.get_secret_value()
        if resolved.models.jina_api_key is not None
        else None
    )
    if not jina_key:
        raise RuntimeError("ARXIVSTREAM_MODELS__JINA_API_KEY is required for ingestion")
    qdrant = QdrantHybridStore(
        JinaV5MultimodalEmbedder(resolved.models.jina_v5_model),
        FastEmbedSpladeEmbedder(),
        url=str(resolved.qdrant.url),
    )
    opensearch = OpenSearchHybridStore(
        JinaV3CloudEmbedder(
            jina_key,
            model=resolved.models.jina_v3_model,
            client=http_client,
        ),
        index_name=resolved.opensearch.index_name,
        pipeline_name=resolved.opensearch.pipeline_name,
        hosts=opensearch_hosts(str(resolved.opensearch.url)),
    )
    projector = DatabaseProjector(
        database.session_factory,
        ProjectionWriter(qdrant, opensearch),
    )
    service = IngestionService(
        database.session_factory,
        storage,
        DoclingAdapter.load(),
        GLiNEREnricher.load(),
        arxiv=arxiv,
        projector=projector if project_inline else None,
    )
    return IngestionRuntime(
        service=service,
        database=database,
        arxiv=arxiv,
        http_client=http_client,
        qdrant=qdrant,
        opensearch=opensearch,
        projector=projector,
    )


async def ingest_source(source: dict[str, Any]) -> dict[str, Any]:
    """Prefect entry point that executes a durable source reference."""
    runtime = create_ingestion_runtime()
    try:
        await runtime.qdrant.ensure_index()
        await runtime.opensearch.ensure_index()
        arxiv_id = source.get("arxiv_id")
        if isinstance(arxiv_id, str) and arxiv_id:
            result = await runtime.service.ingest_arxiv(arxiv_id)
        else:
            source_uri = str(source["source_uri"])
            if not source_uri.startswith("s3://"):
                raise ValueError("source reference must provide arxiv_id or an s3:// URI")
            key = source_uri.split("/", 3)[-1]
            result = await runtime.service.ingest_s3(
                key,
                version=str(source.get("version") or "") or None,
            )
        return {
            "run_id": result.run_id,
            "document_id": result.document_id,
            "stable_id": result.stable_id,
            "version": result.version,
            "chunks": result.chunks,
            "skipped": result.skipped,
        }
    finally:
        await runtime.close()
