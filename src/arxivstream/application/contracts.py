"""Typed application contracts for interchangeable adapters."""

from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from arxivstream.domain.models import Citation, DocumentId
from arxivstream.domain.protocols import DocumentRepository


class Clock(Protocol):
    """Provide timezone-aware current time."""

    def now(self) -> datetime:
        """Return the current instant."""


class IdGenerator(Protocol):
    """Generate opaque stable identifiers."""

    def new(self) -> str:
        """Return a new identifier."""


class UnitOfWork(Protocol):
    """Transactional application boundary."""

    documents: DocumentRepository

    async def commit(self) -> None:
        """Commit the transaction."""

    async def rollback(self) -> None:
        """Roll back the transaction."""


class UnitOfWorkFactory(Protocol):
    """Construct isolated units of work."""

    def __call__(self) -> AbstractAsyncContextManager[UnitOfWork]:
        """Open a transactional unit of work."""


class RetrievalQuery(Protocol):
    """Minimal retrieval request surface."""

    @property
    def text(self) -> str:
        """Normalized query text."""

    @property
    def limit(self) -> int:
        """Maximum evidence count."""


class Retriever(Protocol):
    """Citation-ready federated retrieval contract."""

    async def retrieve(self, query: RetrievalQuery) -> Sequence[Citation]:
        """Return ranked, deduplicated evidence."""


class AnswerGenerator(Protocol):
    """Provider-neutral cited answer generation."""

    async def generate(self, prompt: str, evidence: Sequence[Citation]) -> str:
        """Generate a complete answer."""

    def stream(self, prompt: str, evidence: Sequence[Citation]) -> AsyncIterator[str]:
        """Stream answer text chunks."""


class IngestionDispatcher(Protocol):
    """Submit idempotent document ingestion."""

    async def submit(self, document_id: DocumentId) -> str:
        """Submit work and return its run identifier."""
