"""Compatibility entrypoint for Prefect file-based deployments."""

from arxivstream.orchestration.prefect_flows import (
    backfill_sources,
    ingest_batch,
    ingest_document,
    ingest_document_task,
    reindex_document,
    replay_dead_letter,
)

__all__ = [
    "backfill_sources",
    "ingest_batch",
    "ingest_document",
    "ingest_document_task",
    "reindex_document",
    "replay_dead_letter",
]
