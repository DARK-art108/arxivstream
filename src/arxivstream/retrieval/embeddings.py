from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable, Sequence
from typing import Any, cast

from arxivstream.retrieval.models import SparseVector


class OptionalDependencyError(RuntimeError):
    pass


def _as_vectors(value: Any) -> list[list[float]]:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if value and isinstance(value[0], (int, float)):
        value = [value]
    return [[float(component) for component in vector] for vector in value]


class JinaV5MultimodalEmbedder:
    """Local Jina v5 omni adapter.

    Loading is deferred until first use because the model is large and its
    transformers remote-code dependency is optional.
    """

    dimension = 768

    def __init__(
        self,
        model_name: str = "jinaai/jina-embeddings-v5-omni-nano",
        *,
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.model_name = model_name
        self._model_factory = model_factory
        self._model: Any | None = None
        self._load_lock = asyncio.Lock()

    async def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load_model)
        return self._model

    def _load_model(self) -> Any:
        if self._model_factory is not None:
            return self._model_factory()
        try:
            transformers = importlib.import_module("transformers")
        except ImportError as exc:
            raise OptionalDependencyError(
                "Jina v5 local embeddings require the optional 'transformers' dependency"
            ) from exc
        return transformers.AutoModel.from_pretrained(
            self.model_name,
            trust_remote_code=True,
        )

    async def embed_documents(self, inputs: Sequence[object]) -> list[list[float]]:
        model = await self._get_model()
        return await asyncio.to_thread(self._encode, model, list(inputs), "passage")

    async def embed_query(self, query: object) -> list[float]:
        model = await self._get_model()
        return (await asyncio.to_thread(self._encode, model, [query], "query"))[0]

    async def warm(self) -> None:
        """Load the model and validate its advertised output contract."""
        await self.embed_query("runtime contract check")

    @staticmethod
    def _encode(model: Any, inputs: list[object], task: str) -> list[list[float]]:
        if hasattr(model, "encode"):
            try:
                output = model.encode(inputs, task=task, normalize_embeddings=True)
            except TypeError:
                output = model.encode(inputs, task=task)
        else:
            method = model.encode_queries if task == "query" else model.encode_documents
            output = method(inputs)
        vectors = _as_vectors(output)
        if any(len(vector) != JinaV5MultimodalEmbedder.dimension for vector in vectors):
            raise ValueError("Jina v5 returned a vector with an unexpected dimension")
        return vectors


class FastEmbedSpladeEmbedder:
    def __init__(
        self,
        model_name: str = "prithivida/Splade_PP_en_v1",
        *,
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.model_name = model_name
        self._model_factory = model_factory
        self._model: Any | None = None
        self._load_lock = asyncio.Lock()

    async def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is None:
                self._model = await asyncio.to_thread(self._load_model)
        return self._model

    def _load_model(self) -> Any:
        if self._model_factory is not None:
            return self._model_factory()
        try:
            fastembed = importlib.import_module("fastembed")
        except ImportError as exc:
            raise OptionalDependencyError(
                "SPLADE embeddings require the optional 'fastembed' dependency"
            ) from exc
        return fastembed.SparseTextEmbedding(model_name=self.model_name)

    async def embed_documents(self, texts: Sequence[str]) -> list[SparseVector]:
        model = await self._get_model()
        values = await asyncio.to_thread(lambda: list(model.embed(list(texts))))
        return [self._convert(value) for value in values]

    async def embed_query(self, query: str) -> SparseVector:
        return (await self.embed_documents([query]))[0]

    @staticmethod
    def _convert(value: Any) -> SparseVector:
        return SparseVector(
            indices=tuple(int(index) for index in value.indices),
            values=tuple(float(weight) for weight in value.values),
        )


class JinaV3CloudEmbedder:
    dimension = 1024

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = "https://api.jina.ai/v1/embeddings",
        model: str = "jina-embeddings-v3",
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key
        self.endpoint = endpoint
        self.model = model
        self._client = client
        self._owns_client = client is None

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                httpx = importlib.import_module("httpx")
            except ImportError as exc:
                raise OptionalDependencyError(
                    "Jina cloud embeddings require the optional 'httpx' dependency"
                ) from exc
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def _embed(self, texts: Sequence[str], task: str) -> list[list[float]]:
        client = self._get_client()
        response = await client.post(
            self.endpoint,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "task": task,
                "dimensions": self.dimension,
                "input": list(texts),
            },
        )
        response.raise_for_status()
        payload = response.json()
        data = sorted(payload["data"], key=lambda item: item.get("index", 0))
        vectors = _as_vectors([item["embedding"] for item in data])
        if len(vectors) != len(texts) or any(len(vector) != self.dimension for vector in vectors):
            raise ValueError("Jina v3 returned malformed embeddings")
        return vectors

    async def embed_documents(self, inputs: Sequence[object]) -> list[list[float]]:
        texts = [cast(str, item) for item in inputs]
        return await self._embed(texts, "retrieval.passage")

    async def embed_query(self, query: object) -> list[float]:
        return (await self._embed([cast(str, query)], "retrieval.query"))[0]

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None
