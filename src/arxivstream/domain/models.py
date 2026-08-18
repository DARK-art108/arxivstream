"""Core immutable domain values and entities."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import NewType

from arxivstream.domain.errors import DomainValidationError

DocumentId = NewType("DocumentId", str)
ChunkId = NewType("ChunkId", str)
IngestionRunId = NewType("IngestionRunId", str)


class Modality(StrEnum):
    """A retrievable chunk's source modality."""

    TEXT = "text"
    FIGURE = "figure"
    TABLE = "table"
    FORMULA = "formula"


class IngestionStatus(StrEnum):
    """Lifecycle state of an ingestion run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Stable source identity and version."""

    uri: str
    version: str
    content_hash: str

    def __post_init__(self) -> None:
        if not self.uri or not self.version or not self.content_hash:
            msg = "source URI, version, and content hash must be non-empty"
            raise DomainValidationError(msg)


@dataclass(frozen=True, slots=True)
class Document:
    """A source document registered for processing."""

    id: DocumentId
    source: SourceRef
    title: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class Chunk:
    """A redacted, provenance-preserving retrieval unit."""

    id: ChunkId
    document_id: DocumentId
    text: str
    modality: Modality
    page_number: int | None = None
    section: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            msg = "chunk text must be non-empty"
            raise DomainValidationError(msg)
        if self.page_number is not None and self.page_number < 1:
            msg = "page number must be positive"
            raise DomainValidationError(msg)


@dataclass(frozen=True, slots=True)
class Citation:
    """Evidence span supporting an answer."""

    chunk_id: ChunkId
    document_id: DocumentId
    quote: str
    score: float

    def __post_init__(self) -> None:
        if not self.quote.strip():
            msg = "citation quote must be non-empty"
            raise DomainValidationError(msg)


@dataclass(frozen=True, slots=True)
class IngestionRun:
    """Observable state of one idempotent ingestion attempt."""

    id: IngestionRunId
    document_id: DocumentId
    status: IngestionStatus = IngestionStatus.PENDING
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
