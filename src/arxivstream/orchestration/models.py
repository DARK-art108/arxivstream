"""Serializable orchestration contracts shared by API, Airflow, and Prefect."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class Operation(StrEnum):
    INGEST = "ingest"
    REINDEX = "reindex"
    BACKFILL = "backfill"
    REPLAY_DLQ = "replay_dlq"


class SourceReference(BaseModel):
    """A small durable reference; document bytes must never cross XCom."""

    model_config = ConfigDict(extra="forbid")

    source_uri: HttpUrl
    version: str = Field(min_length=1, max_length=128)
    arxiv_id: str | None = Field(default=None, min_length=1, max_length=64)
    correlation_id: str | None = Field(default=None, min_length=1, max_length=128)

    def idempotency_key(self, operation: Operation = Operation.INGEST) -> str:
        canonical = json.dumps(
            [operation.value, str(self.source_uri), self.version],
            ensure_ascii=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode()).hexdigest()


class SubmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Operation = Operation.INGEST
    sources: list[SourceReference] = Field(min_length=1, max_length=1000)
    backends: list[str] = Field(default_factory=lambda: ["qdrant", "opensearch"])
    concurrency: int = Field(default=4, ge=1, le=64)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_operation_shape(self) -> SubmissionRequest:
        if self.operation is Operation.REINDEX and len(self.sources) != 1:
            raise ValueError("reindex accepts exactly one source")
        return self


class RunSubmission(BaseModel):
    run_id: str
    status: str
    duplicate: bool = False


class RunStatus(BaseModel):
    run_id: str
    status: str
    operation: Operation
    idempotency_key: str
    error: str | None = None
    result: dict[str, object] = Field(default_factory=dict)
