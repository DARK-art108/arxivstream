from __future__ import annotations

from types import SimpleNamespace

import pytest

from arxivstream.retrieval.embeddings import (
    FastEmbedSpladeEmbedder,
    JinaV3CloudEmbedder,
    JinaV5MultimodalEmbedder,
)


class FakeDenseModel:
    def encode(self, inputs: list[object], **_: object) -> list[list[float]]:
        return [[0.0] * 768 for _ in inputs]


class FakeSparseModel:
    def embed(self, texts: list[str]) -> list[SimpleNamespace]:
        return [SimpleNamespace(indices=[1, 9], values=[0.25, 0.75]) for _ in texts]


class FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return {"data": [{"index": 0, "embedding": [0.0] * 1024}]}


class FakeHttpClient:
    def __init__(self) -> None:
        self.request: dict[str, object] | None = None

    async def post(self, endpoint: str, **kwargs: object) -> FakeResponse:
        self.request = {"endpoint": endpoint, **kwargs}
        return FakeResponse()


@pytest.mark.asyncio
async def test_jina_v5_loading_is_lazy_and_typed() -> None:
    loads = 0

    def factory() -> FakeDenseModel:
        nonlocal loads
        loads += 1
        return FakeDenseModel()

    embedder = JinaV5MultimodalEmbedder(model_factory=factory)
    assert loads == 0

    assert len(await embedder.embed_query("query")) == 768
    assert loads == 1


@pytest.mark.asyncio
async def test_splade_converts_fastembed_output() -> None:
    embedder = FastEmbedSpladeEmbedder(model_factory=FakeSparseModel)

    vector = await embedder.embed_query("query")

    assert vector.indices == (1, 9)
    assert vector.values == (0.25, 0.75)


@pytest.mark.asyncio
async def test_jina_v3_uses_query_task() -> None:
    client = FakeHttpClient()
    embedder = JinaV3CloudEmbedder("secret", client=client)

    vector = await embedder.embed_query("query")

    assert len(vector) == 1024
    assert client.request is not None
    body = client.request["json"]
    assert isinstance(body, dict)
    assert body["task"] == "retrieval.query"
