from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from arxivstream.retrieval.models import RetrievalDocument, SearchHit, SearchRequest, SparseVector


class DenseEmbedder(Protocol):
    dimension: int

    async def embed_documents(self, inputs: Sequence[object]) -> list[list[float]]: ...

    async def embed_query(self, query: object) -> list[float]: ...


class SparseEmbedder(Protocol):
    async def embed_documents(self, texts: Sequence[str]) -> list[SparseVector]: ...

    async def embed_query(self, query: str) -> SparseVector: ...


class RetrievalBackend(Protocol):
    name: str

    async def ensure_index(self) -> None: ...

    async def index(self, documents: Sequence[RetrievalDocument]) -> None: ...

    async def delete(self, document_id: str) -> None: ...

    async def search(self, request: SearchRequest) -> list[SearchHit]: ...

    async def close(self) -> None: ...
