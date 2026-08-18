from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Modality(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    TABLE = "table"
    FORMULA = "formula"


@dataclass(frozen=True, slots=True)
class SparseVector:
    indices: tuple[int, ...]
    values: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.indices) != len(self.values):
            raise ValueError("sparse indices and values must have equal length")


@dataclass(frozen=True, slots=True)
class RetrievalDocument:
    chunk_id: str
    document_id: str
    text: str
    dense_vector: Sequence[float] | None = None
    sparse_vector: SparseVector | None = None
    modality: Modality = Modality.TEXT
    source_uri: str | None = None
    title: str | None = None
    page: int | None = None
    section: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchRequest:
    query: str
    limit: int = 10
    filters: Mapping[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 3.0

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query must not be blank")
        if self.limit < 1:
            raise ValueError("limit must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")


@dataclass(frozen=True, slots=True)
class SearchHit:
    chunk_id: str
    document_id: str
    text: str
    score: float
    backend: str
    modality: Modality = Modality.TEXT
    source_uri: str | None = None
    title: str | None = None
    page: int | None = None
    section: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    matched_backends: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CitationEvidence:
    chunk_id: str
    document_id: str
    quote: str
    source_uri: str | None
    title: str | None
    page: int | None
    section: str | None
    modality: Modality
    score: float
    backends: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    hits: tuple[SearchHit, ...]
    evidence: tuple[CitationEvidence, ...]
    degraded_backends: tuple[str, ...] = ()
