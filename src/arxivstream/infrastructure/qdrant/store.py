from __future__ import annotations

import asyncio
import importlib
from collections.abc import Sequence
from typing import Any

from arxivstream.retrieval.embeddings import OptionalDependencyError
from arxivstream.retrieval.models import Modality, RetrievalDocument, SearchHit, SearchRequest
from arxivstream.retrieval.protocols import DenseEmbedder, SparseEmbedder


class QdrantHybridStore:
    name = "qdrant"
    dense_name = "dense"
    sparse_name = "sparse"

    def __init__(
        self,
        dense_embedder: DenseEmbedder,
        sparse_embedder: SparseEmbedder,
        *,
        collection: str = "research_chunks",
        url: str = "http://localhost:6333",
        client: Any | None = None,
    ) -> None:
        self.dense_embedder = dense_embedder
        self.sparse_embedder = sparse_embedder
        self.collection = collection
        self._models: Any | None = None
        self._client = client if client is not None else self._new_client(url)
        self._owns_client = client is None

    @staticmethod
    def _new_client(url: str) -> Any:
        try:
            module = importlib.import_module("qdrant_client")
        except ImportError as exc:
            raise OptionalDependencyError(
                "Qdrant retrieval requires the optional 'qdrant-client' dependency"
            ) from exc
        return module.AsyncQdrantClient(url=url)

    def _qmodels(self) -> Any:
        if self._models is None:
            try:
                self._models = importlib.import_module("qdrant_client.models")
            except ImportError as exc:
                raise OptionalDependencyError(
                    "Qdrant retrieval requires the optional 'qdrant-client' dependency"
                ) from exc
        return self._models

    async def ensure_index(self) -> None:
        models = self._qmodels()
        if await self._client.collection_exists(self.collection):
            details = await self._client.get_collection(self.collection)
            vectors = details.config.params.vectors
            dense = vectors.get(self.dense_name) if isinstance(vectors, dict) else None
            actual_dimension = getattr(dense, "size", None)
            if actual_dimension != self.dense_embedder.dimension:
                raise RuntimeError(
                    f"Qdrant collection {self.collection!r} dimension is {actual_dimension}; "
                    f"embedder requires {self.dense_embedder.dimension}"
                )
            return
        await self._client.create_collection(
            collection_name=self.collection,
            vectors_config={
                self.dense_name: models.VectorParams(
                    size=self.dense_embedder.dimension,
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                self.sparse_name: models.SparseVectorParams(
                    index=models.SparseIndexParams(on_disk=False)
                )
            },
        )

    async def index(self, documents: Sequence[RetrievalDocument]) -> None:
        if not documents:
            return
        models = self._qmodels()
        dense_missing = [document for document in documents if document.dense_vector is None]
        sparse_missing = [document for document in documents if document.sparse_vector is None]
        dense_generated = iter(
            await self.dense_embedder.embed_documents([document.text for document in dense_missing])
        )
        sparse_generated = iter(
            await self.sparse_embedder.embed_documents(
                [document.text for document in sparse_missing]
            )
        )
        points = []
        for document in documents:
            dense = (
                document.dense_vector
                if document.dense_vector is not None
                else next(dense_generated)
            )
            sparse = (
                document.sparse_vector
                if document.sparse_vector is not None
                else next(sparse_generated)
            )
            points.append(
                models.PointStruct(
                    id=document.chunk_id,
                    vector={
                        self.dense_name: list(dense),
                        self.sparse_name: models.SparseVector(
                            indices=list(sparse.indices),
                            values=list(sparse.values),
                        ),
                    },
                    payload=self._payload(document),
                )
            )
        await self._client.upsert(collection_name=self.collection, points=points, wait=True)

    async def delete(self, document_id: str) -> None:
        models = self._qmodels()
        await self._client.delete(
            collection_name=self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def delete_ids(self, external_ids: Sequence[str]) -> None:
        if not external_ids:
            return
        models = self._qmodels()
        await self._client.delete(
            collection_name=self.collection,
            points_selector=models.PointIdsList(points=list(external_ids)),
            wait=True,
        )

    async def flush(self) -> None:
        """Qdrant wait=True writes are already durably acknowledged."""

    async def search(self, request: SearchRequest) -> list[SearchHit]:
        models = self._qmodels()
        dense, sparse = await self._query_vectors(request.query)
        result = await self._client.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(query=dense, using=self.dense_name, limit=request.limit * 3),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=list(sparse.indices),
                        values=list(sparse.values),
                    ),
                    using=self.sparse_name,
                    limit=request.limit * 3,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            query_filter=self._filter(request.filters),
            limit=request.limit,
            with_payload=True,
        )
        return [self._hit(point) for point in result.points]

    async def _query_vectors(self, query: str) -> tuple[list[float], Any]:
        dense, sparse = await asyncio.gather(
            self.dense_embedder.embed_query(query),
            self.sparse_embedder.embed_query(query),
        )
        return dense, sparse

    def _filter(self, filters: Any) -> Any | None:
        if not filters:
            return None
        models = self._qmodels()
        return models.Filter(
            must=[
                models.FieldCondition(key=key, match=models.MatchValue(value=value))
                for key, value in filters.items()
            ]
        )

    @staticmethod
    def _payload(document: RetrievalDocument) -> dict[str, Any]:
        return {
            "chunk_id": document.chunk_id,
            "document_id": document.document_id,
            "text": document.text,
            "modality": document.modality.value,
            "source_uri": document.source_uri,
            "title": document.title,
            "page": document.page,
            "section": document.section,
            "metadata": dict(document.metadata),
        }

    def _hit(self, point: Any) -> SearchHit:
        payload = point.payload or {}
        return SearchHit(
            chunk_id=str(payload.get("chunk_id", point.id)),
            document_id=str(payload["document_id"]),
            text=str(payload["text"]),
            score=float(point.score),
            backend=self.name,
            modality=Modality(payload.get("modality", "text")),
            source_uri=payload.get("source_uri"),
            title=payload.get("title"),
            page=payload.get("page"),
            section=payload.get("section"),
            metadata=payload.get("metadata", {}),
            matched_backends=(self.name,),
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.close()
