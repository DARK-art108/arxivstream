"""Transactional, idempotent ingestion orchestration."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from arxivstream.infrastructure.database.models import JsonValue
from arxivstream.infrastructure.database.repositories import IngestionRepository, stable_id
from arxivstream.infrastructure.storage.s3 import S3Storage
from arxivstream.ingestion.arxiv import ArxivClient, ArxivPaper
from arxivstream.ingestion.docling import DoclingAdapter, bounded_base64_png
from arxivstream.ingestion.redaction import GLiNEREnricher


class Projector(Protocol):
    async def project_document(self, document_id: str) -> None: ...


@dataclass(frozen=True, slots=True)
class IngestionResult:
    run_id: str
    document_id: str
    stable_id: str
    version: str
    chunks: int
    skipped: bool = False


class IngestionService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        storage: S3Storage,
        extractor: DoclingAdapter,
        enricher: GLiNEREnricher,
        *,
        arxiv: ArxivClient | None = None,
        projector: Projector | None = None,
        max_image_bytes: int = 512 * 1024,
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._extractor = extractor
        self._enricher = enricher
        self._arxiv = arxiv
        self._projector = projector
        self._max_image_bytes = max_image_bytes

    async def ingest_arxiv(self, arxiv_id: str) -> IngestionResult:
        if self._arxiv is None:
            raise RuntimeError("arXiv client is not configured")
        papers = await self._arxiv.by_ids([arxiv_id])
        if not papers:
            raise LookupError(f"arXiv paper not found: {arxiv_id}")
        paper = papers[0]
        return await self.ingest_bytes(
            await self._arxiv.download_pdf(paper),
            source_uri=f"arxiv:{paper.arxiv_id}",
            version=_paper_version(paper),
            media_type="application/pdf",
            metadata={
                "arxiv_id": paper.arxiv_id,
                "authors": list(paper.authors),
                "categories": list(paper.categories),
                "abstract": paper.abstract,
            },
        )

    async def ingest_s3(
        self,
        key: str,
        *,
        version: str | None = None,
        media_type: str = "application/pdf",
    ) -> IngestionResult:
        content = await self._storage.download(key)
        return await self.ingest_bytes(
            content,
            source_uri=f"s3://{self._storage.bucket}/{key}",
            version=version,
            media_type=media_type,
            source_key=key,
        )

    async def ingest_upload(
        self,
        filename: str,
        content: bytes,
        media_type: str,
        *,
        version: str | None = None,
    ) -> IngestionResult:
        digest = hashlib.sha256(content).hexdigest()
        key = f"uploads/{digest}/{filename.rsplit('/', 1)[-1]}"
        await self._storage.upload_if_changed(key, content, media_type)
        return await self.ingest_bytes(
            content,
            source_uri=f"upload:{filename}",
            version=version,
            media_type=media_type,
            source_key=key,
        )

    async def ingest_bytes(
        self,
        content: bytes,
        *,
        source_uri: str,
        media_type: str,
        version: str | None = None,
        source_key: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> IngestionResult:
        digest = hashlib.sha256(content).hexdigest()
        resolved_version = version or digest
        idempotency_key = stable_id("ingestion", source_uri, resolved_version, digest)
        document_stable_id = stable_id("document", source_uri)
        async with self._sessions() as session, session.begin():
            repository = IngestionRepository(session)
            existing = await repository.get_run(idempotency_key)
            if existing is not None and existing.status == "completed":
                return IngestionResult(
                    str(existing.id),
                    str(existing.summary["document_id"]),
                    document_stable_id,
                    resolved_version,
                    cast(int, existing.summary.get("chunks", 0)),
                    skipped=True,
                )
            run = await repository.start_run(idempotency_key, source_uri)
            key = source_key or f"sources/{document_stable_id}/{resolved_version}"
            await self._storage.upload_if_changed(key, content, media_type)
            source = await repository.upsert_source(
                source_uri=source_uri,
                version=resolved_version,
                hash_=digest,
                media_type=media_type,
                size_bytes=len(content),
                storage_key=key,
                metadata=metadata,
            )
            extracted = await self._extractor.extract_bytes(content, suffix=_suffix(media_type))
            chunk_rows: list[dict[str, JsonValue]] = []
            finding_rows: list[list[dict[str, JsonValue]]] = []
            images: list[bytes | None] = []
            for chunk in extracted.chunks:
                entities, redacted = await self._enricher.enrich(chunk.text)
                chunk_metadata: dict[str, JsonValue] = {
                    **(chunk.metadata or {}),
                    "entities": cast(JsonValue, entities),
                }
                encoded = bounded_base64_png(chunk.image_png, max_bytes=self._max_image_bytes)
                if encoded is not None:
                    chunk_metadata["image_base64"] = encoded
                chunk_rows.append(
                    {
                        "text": redacted.text,
                        "modality": chunk.modality,
                        "page_number": chunk.page_number,
                        "section": chunk.section,
                        "metadata": chunk_metadata,
                    }
                )
                finding_rows.append(
                    [
                        {
                            "label": item.label,
                            "start": item.start,
                            "end": item.end,
                            "score": item.score,
                            "value_hash": item.value_hash,
                        }
                        for item in redacted.findings
                    ]
                )
                images.append(chunk.image_png)
            document = await repository.replace_document(
                source_object_id=source.id,
                document_stable_id=document_stable_id,
                version=resolved_version,
                hash_=digest,
                title=extracted.title,
                chunks=chunk_rows,
                metadata={**(metadata or {}), **extracted.metadata},
            )
            for persisted_chunk, findings, image in zip(
                document.chunks, finding_rows, images, strict=True
            ):
                await repository.add_findings(persisted_chunk, findings)
                if image:
                    asset_key = f"assets/{document_stable_id}/{persisted_chunk.stable_id}.png"
                    stored = await self._storage.upload_if_changed(asset_key, image, "image/png")
                    await repository.add_visual(
                        persisted_chunk,
                        kind="page_or_picture",
                        storage_key=asset_key,
                        hash_=stored.content_hash,
                    )
            summary: dict[str, JsonValue] = {
                "document_id": str(document.id),
                "stable_id": document_stable_id,
                "chunks": len(document.chunks),
            }
            await repository.finish_run(run, status="completed", summary=summary)
        if self._projector is not None:
            await self._projector.project_document(str(document.id))
        return IngestionResult(
            str(run.id),
            str(document.id),
            document_stable_id,
            resolved_version,
            len(document.chunks),
        )


def _suffix(media_type: str) -> str:
    return {
        "application/pdf": ".pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
        "image/png": ".png",
        "image/jpeg": ".jpg",
    }.get(media_type, "")


def _paper_version(paper: ArxivPaper) -> str:
    return paper.updated_at.isoformat() if paper.updated_at is not None else paper.arxiv_id
