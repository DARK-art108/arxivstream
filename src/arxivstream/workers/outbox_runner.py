"""Process ingestion projection and cleanup events."""

from __future__ import annotations

import asyncio

from arxivstream.bootstrap.ingestion import create_ingestion_runtime
from arxivstream.infrastructure.database.models import OutboxEvent
from arxivstream.workers.outbox_consumer import OutboxConsumer, event_payload


async def main() -> None:
    runtime = create_ingestion_runtime()

    async def project(event: OutboxEvent) -> None:
        document_id = str(event_payload(event)["document_id"])
        await runtime.projector.project_document(document_id)

    async def cleanup(event: OutboxEvent) -> None:
        payload = event_payload(event)
        backend = str(payload["backend"])
        raw_ids = payload.get("delete_external_ids", [])
        if not isinstance(raw_ids, list):
            raise ValueError("delete_external_ids must be a list")
        external_ids = [str(value) for value in raw_ids]
        await runtime.projector.delete_stale(backend, external_ids)

    consumer = OutboxConsumer(
        runtime.database.session_factory,
        {
            "document.replaced": project,
            "document.reindex": project,
            "projection.activated": cleanup,
        },
    )
    try:
        await runtime.qdrant.ensure_index()
        await runtime.opensearch.ensure_index()
        await consumer.run()
    finally:
        await runtime.close()


if __name__ == "__main__":
    asyncio.run(main())
