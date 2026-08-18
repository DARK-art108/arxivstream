from __future__ import annotations

import base64
from collections.abc import Sequence

import pytest

from arxivstream.ingestion.docling import bounded_base64_png
from arxivstream.ingestion.projections import ProjectionWriter
from arxivstream.retrieval.models import RetrievalDocument

PNG = b"\x89PNG\r\n\x1a\npayload"


class RecordingStore:
    def __init__(self) -> None:
        self.batches: list[list[str]] = []
        self.deleted: list[list[str]] = []
        self.flushed = False

    async def index(self, documents: Sequence[RetrievalDocument]) -> None:
        self.batches.append([document.chunk_id for document in documents])

    async def delete_ids(self, external_ids: Sequence[str]) -> None:
        self.deleted.append(list(external_ids))

    async def flush(self) -> None:
        self.flushed = True


def test_bounded_base64_accepts_only_bounded_png() -> None:
    assert bounded_base64_png(PNG) == base64.b64encode(PNG).decode()
    assert bounded_base64_png(b"not-png") is None
    assert bounded_base64_png(PNG, max_bytes=4) is None


@pytest.mark.asyncio
async def test_projection_batches_are_independent_and_complete() -> None:
    qdrant = RecordingStore()
    opensearch = RecordingStore()
    writer = ProjectionWriter(qdrant, opensearch, batch_size=2)
    documents = [
        RetrievalDocument(chunk_id=str(index), document_id="doc", text=f"text {index}")
        for index in range(5)
    ]

    await writer.write_all(documents)
    await writer.delete_stale("qdrant", ["old-1", "old-2", "old-3"])
    await writer.flush()

    assert qdrant.batches == [["0", "1"], ["2", "3"], ["4"]]
    assert opensearch.batches == qdrant.batches
    assert qdrant.deleted == [["old-1", "old-2"], ["old-3"]]
    assert qdrant.flushed and opensearch.flushed
