"""Prefect 3 execution flows for bounded, idempotent ingestion."""

from __future__ import annotations

import asyncio
import importlib
import os
from collections.abc import Awaitable, Callable
from typing import Any, cast

from prefect import flow, task

from arxivstream.orchestration.models import Operation, SourceReference

DocumentHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def _load_handler() -> DocumentHandler:
    path = os.environ.get(
        "ARXIVSTREAM_INGESTION_HANDLER",
        "arxivstream.bootstrap.ingestion:ingest_source",
    )
    module_name, attribute = path.split(":", 1)
    return cast(DocumentHandler, getattr(importlib.import_module(module_name), attribute))


@task(retries=3, retry_delay_seconds=[5, 30, 120], persist_result=True)
async def ingest_document_task(source: dict[str, Any]) -> dict[str, Any]:
    reference = SourceReference.model_validate(source)
    payload = reference.model_dump(mode="json")
    payload["idempotency_key"] = reference.idempotency_key()
    return await _load_handler()(payload)


@flow(name="ingest-document", log_prints=False)
async def ingest_document(source: dict[str, Any]) -> dict[str, Any]:
    return await ingest_document_task(source)


@flow(name="ingest-batch", log_prints=False)
async def ingest_batch(
    sources: list[dict[str, Any]], *, concurrency: int = 4
) -> list[dict[str, Any]]:
    if concurrency < 1:
        raise ValueError("concurrency must be positive")
    semaphore = asyncio.Semaphore(concurrency)

    async def bounded(source: dict[str, Any]) -> dict[str, Any]:
        async with semaphore:
            return await ingest_document_task(source)

    return list(await asyncio.gather(*(bounded(source) for source in sources)))


@flow(name="reindex-document")
async def reindex_document(
    source: dict[str, Any], *, backends: tuple[str, ...] = ("qdrant", "opensearch")
) -> dict[str, Any]:
    reference = SourceReference.model_validate(source)
    return await _load_handler()(
        {
            **reference.model_dump(mode="json"),
            "idempotency_key": reference.idempotency_key(Operation.REINDEX),
            "force_reindex": True,
            "backends": list(backends),
        }
    )


@flow(name="backfill-sources")
async def backfill_sources(
    sources: list[dict[str, Any]], *, concurrency: int = 2
) -> list[dict[str, Any]]:
    return await ingest_batch(sources, concurrency=concurrency)


@flow(name="replay-dead-letter")
async def replay_dead_letter(
    failed_sources: list[dict[str, Any]], *, concurrency: int = 2
) -> list[dict[str, Any]]:
    references = [SourceReference.model_validate(source) for source in failed_sources]
    return await ingest_batch(
        [reference.model_dump(mode="json") for reference in references],
        concurrency=concurrency,
    )
