from __future__ import annotations

from types import SimpleNamespace

import pytest

from arxivstream.infrastructure.opensearch.store import OpenSearchHybridStore, opensearch_hosts
from arxivstream.infrastructure.qdrant.store import QdrantHybridStore


class FakeDenseEmbedder:
    dimension = 1024

    async def embed_documents(self, inputs: object) -> list[list[float]]:
        del inputs
        return []

    async def embed_query(self, query: object) -> list[float]:
        del query
        return [0.0] * self.dimension


class FakeSparseEmbedder:
    pass


class FakeIndices:
    async def exists(self, *, index: str) -> bool:
        del index
        return True

    async def get_mapping(self, *, index: str) -> dict[str, object]:
        return {
            index: {
                "mappings": {"properties": {"embedding": {"type": "knn_vector", "dimension": 768}}}
            }
        }


class FakeOpenSearchClient:
    indices = FakeIndices()

    async def info(self) -> dict[str, object]:
        return {"version": {"number": "2.19.1"}}


class FakeQdrantClient:
    async def collection_exists(self, collection: str) -> bool:
        del collection
        return True

    async def get_collection(self, collection: str) -> SimpleNamespace:
        del collection
        vectors = {"dense": SimpleNamespace(size=768)}
        return SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(vectors=vectors)))


def test_opensearch_url_parses_transport_fields_and_path() -> None:
    assert opensearch_hosts("https://search.example.test:9443/team") == [
        {
            "host": "search.example.test",
            "port": 9443,
            "scheme": "https",
            "url_prefix": "team",
        }
    ]


@pytest.mark.asyncio
async def test_opensearch_rejects_existing_wrong_dimension() -> None:
    store = OpenSearchHybridStore(FakeDenseEmbedder(), client=FakeOpenSearchClient())

    with pytest.raises(RuntimeError, match="dimension is 768"):
        await store.ensure_index()


@pytest.mark.asyncio
async def test_qdrant_rejects_existing_wrong_dimension() -> None:
    store = QdrantHybridStore(
        FakeDenseEmbedder(),
        FakeSparseEmbedder(),  # type: ignore[arg-type]
        client=FakeQdrantClient(),
    )

    with pytest.raises(RuntimeError, match="dimension is 768"):
        await store.ensure_index()
