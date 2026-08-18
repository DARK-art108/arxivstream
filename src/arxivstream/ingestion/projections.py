"""Independent Qdrant and OpenSearch ingestion projections."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from arxivstream.infrastructure.database.models import (
    Document,
    IndexProjection,
    ProjectionBackend,
)
from arxivstream.infrastructure.database.repositories import ProjectionRepository
from arxivstream.retrieval.models import Modality, RetrievalDocument


class ProjectionStore(Protocol):
    async def index(self, documents: Sequence[RetrievalDocument]) -> None: ...

    async def delete_ids(self, external_ids: Sequence[str]) -> None: ...

    async def flush(self) -> None: ...


class ProjectionWriter:
    """Batch each backend independently so one mapping can never zip-truncate another."""

    def __init__(
        self,
        qdrant: ProjectionStore,
        opensearch: ProjectionStore,
        *,
        batch_size: int = 64,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.qdrant = qdrant
        self.opensearch = opensearch
        self.batch_size = batch_size

    async def write_qdrant(self, documents: Sequence[RetrievalDocument]) -> None:
        await self._write(self.qdrant, documents)

    async def write_opensearch(self, documents: Sequence[RetrievalDocument]) -> None:
        await self._write(self.opensearch, documents)

    async def write_all(self, documents: Sequence[RetrievalDocument]) -> None:
        await self.write_qdrant(documents)
        await self.write_opensearch(documents)

    async def delete_stale(self, backend: str, external_ids: Sequence[str]) -> None:
        target = self.qdrant if backend == "qdrant" else self.opensearch
        for offset in range(0, len(external_ids), self.batch_size):
            await target.delete_ids(external_ids[offset : offset + self.batch_size])

    async def flush(self) -> None:
        for target in (self.qdrant, self.opensearch):
            await target.flush()

    async def _write(self, target: ProjectionStore, documents: Sequence[RetrievalDocument]) -> None:
        for offset in range(0, len(documents), self.batch_size):
            await target.index(documents[offset : offset + self.batch_size])


class DatabaseProjector:
    """Persist and activate dual-index generations around backend writes."""

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        writer: ProjectionWriter,
    ) -> None:
        self._sessions = sessions
        self._writer = writer

    async def project_document(self, document_id: str) -> None:
        document = await self._load_document(document_id)
        for backend in (ProjectionBackend.QDRANT, ProjectionBackend.OPENSEARCH):
            generation, rows = await self._stage(document, backend)
            documents = [
                RetrievalDocument(
                    chunk_id=row.external_id,
                    document_id=document.stable_id,
                    text=chunk.text,
                    modality=Modality(chunk.modality),
                    title=document.title,
                    page=chunk.page_number,
                    section=chunk.section,
                    metadata=chunk.metadata_,
                )
                for row, chunk in zip(rows, document.chunks, strict=True)
            ]
            if backend is ProjectionBackend.QDRANT:
                await self._writer.write_qdrant(documents)
            else:
                await self._writer.write_opensearch(documents)
            stale = await self._activate(document.stable_id, backend, generation)
            await self._writer.delete_stale(backend.value, stale)
        await self._writer.flush()

    async def delete_stale(self, backend: str, external_ids: Sequence[str]) -> None:
        await self._writer.delete_stale(backend, external_ids)

    async def _load_document(self, document_id: str) -> Document:
        async with self._sessions() as session:
            document = await session.scalar(
                select(Document)
                .where(Document.id == document_id)
                .options(selectinload(Document.chunks))
            )
            if document is None:
                raise LookupError(f"document not found: {document_id}")
            return document

    async def _stage(
        self,
        document: Document,
        backend: ProjectionBackend,
    ) -> tuple[int, list[IndexProjection]]:
        async with self._sessions() as session, session.begin():
            generation = (
                await session.scalar(
                    select(func.coalesce(func.max(IndexProjection.generation), 0)).where(
                        IndexProjection.document_stable_id == document.stable_id,
                        IndexProjection.backend == backend,
                    )
                )
                or 0
            ) + 1
            rows = await ProjectionRepository(session).stage_generation(
                document, backend, generation
            )
            return generation, rows

    async def _activate(
        self,
        document_stable_id: str,
        backend: ProjectionBackend,
        generation: int,
    ) -> list[str]:
        async with self._sessions() as session, session.begin():
            return await ProjectionRepository(session).activate_generation(
                document_stable_id, backend, generation
            )
