"""Public API schemas."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=8, ge=1, le=50)
    filters: dict[str, object] = Field(default_factory=dict)
    restricted: bool = False


class CitationResponse(BaseModel):
    chunk_id: str
    document_id: str
    quote: str
    source_uri: str | None = None
    title: str | None = None
    page: int | None = None


class AskResponse(BaseModel):
    answer: str
    citations: list[CitationResponse]
    degraded_backends: list[str] = Field(default_factory=list)
    cache_hit: bool = False


class HealthResponse(BaseModel):
    status: str


class ReadinessResponse(HealthResponse):
    checks: dict[str, bool] = Field(default_factory=dict)


class PaperIngestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arxiv_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    test_run_id: str | None = Field(default=None, min_length=1, max_length=128)


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=10, ge=1, le=50)
    filters: dict[str, object] = Field(default_factory=dict)


class SearchHitResponse(BaseModel):
    chunk_id: str
    document_id: str
    text: str
    score: float
    backend: str
    source_uri: str | None = None
    title: str | None = None
    page: int | None = None


class SearchResponse(BaseModel):
    hits: list[SearchHitResponse]
    degraded_backends: list[str] = Field(default_factory=list)


class AgenticRequest(AskRequest):
    mode: Literal["research", "supervisor"] = "research"


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace_id: str = Field(min_length=1, max_length=200)
    score: float = Field(ge=0, le=1)
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    accepted: bool = True


class SSEEventType(StrEnum):
    START = "start"
    DELTA = "token"
    CITATIONS = "citations"
    HEARTBEAT = "heartbeat"
    DONE = "done"
    ERROR = "error"


class SSEPayload(BaseModel):
    event: SSEEventType
    request_id: str
    sequence: int = Field(ge=0)
    data: dict[str, object] = Field(default_factory=dict)
