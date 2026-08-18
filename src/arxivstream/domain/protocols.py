"""Domain-facing ports implemented by infrastructure adapters."""

from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from arxivstream.domain.models import Chunk, ChunkId, Document, DocumentId


class DocumentRepository(Protocol):
    """Persistence contract for documents and chunks."""

    async def get(self, document_id: DocumentId) -> Document | None:
        """Return a document by ID."""

    async def save(self, document: Document) -> None:
        """Persist a document idempotently."""

    async def replace_chunks(self, document_id: DocumentId, chunks: Sequence[Chunk]) -> None:
        """Atomically replace all retrieval chunks for a document."""


class ObjectStore(Protocol):
    """Streaming source-of-truth object storage."""

    def read(self, uri: str) -> AsyncIterator[bytes]:
        """Stream an object without loading it fully into memory."""

    async def put(self, uri: str, body: AsyncIterator[bytes], content_type: str) -> None:
        """Store a streamed object."""


class IndexProjection(Protocol):
    """A replaceable retrieval projection."""

    async def upsert(self, chunks: Sequence[Chunk]) -> None:
        """Create or update chunk projections."""

    async def delete(self, chunk_ids: Sequence[ChunkId]) -> None:
        """Delete stale chunk projections."""


class AsyncCloseable(Protocol):
    """Resource requiring explicit asynchronous shutdown."""

    async def close(self) -> None:
        """Release the resource."""
