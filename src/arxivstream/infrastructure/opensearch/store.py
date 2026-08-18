from __future__ import annotations

import importlib
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from arxivstream.retrieval.embeddings import OptionalDependencyError
from arxivstream.retrieval.models import Modality, RetrievalDocument, SearchHit, SearchRequest
from arxivstream.retrieval.protocols import DenseEmbedder


def strict_index_body(dimension: int = 1024) -> dict[str, Any]:
    return {
        "settings": {
            "index": {
                "knn": True,
                "knn.algo_param.ef_search": 100,
            },
            "analysis": {
                "analyzer": {
                    "research_english": {
                        "type": "standard",
                        "stopwords": "_english_",
                    }
                }
            },
        },
        "mappings": {
            "dynamic": "strict",
            "properties": {
                "chunk_id": {"type": "keyword"},
                "document_id": {"type": "keyword"},
                "text": {"type": "text", "analyzer": "research_english"},
                "embedding": {
                    "type": "knn_vector",
                    "dimension": dimension,
                    "method": {
                        "name": "hnsw",
                        "space_type": "cosinesimil",
                        "engine": "lucene",
                        "parameters": {"ef_construction": 128, "m": 16},
                    },
                },
                "modality": {"type": "keyword"},
                "source_uri": {"type": "keyword", "index": False},
                "title": {"type": "text"},
                "page": {"type": "integer"},
                "section": {"type": "keyword"},
                "metadata": {"type": "object", "enabled": False},
            },
        },
    }


def rrf_pipeline_body(rank_constant: int = 60) -> dict[str, Any]:
    return {
        "description": "RRF fusion for BM25 and HNSW retrieval",
        "phase_results_processors": [
            {
                "score-ranker-processor": {
                    "combination": {
                        "technique": "rrf",
                        "rank_constant": rank_constant,
                    }
                }
            }
        ],
    }


def opensearch_hosts(url: str) -> list[dict[str, Any]]:
    """Parse a URL into the host structure expected by opensearch-py."""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or parsed.hostname is None:
        raise ValueError(f"invalid OpenSearch URL: {url}")
    return [
        {
            "host": parsed.hostname,
            "port": parsed.port or (443 if parsed.scheme == "https" else 80),
            "scheme": parsed.scheme,
            **({"url_prefix": parsed.path.strip("/")} if parsed.path.strip("/") else {}),
        }
    ]


class OpenSearchHybridStore:
    name = "opensearch"

    def __init__(
        self,
        embedder: DenseEmbedder,
        *,
        index_name: str = "research-chunks",
        pipeline_name: str = "research-rrf",
        hosts: Sequence[dict[str, Any]] | None = None,
        http_auth: tuple[str, str] | None = None,
        client: Any | None = None,
    ) -> None:
        self.embedder = embedder
        self.index_name = index_name
        self.pipeline_name = pipeline_name
        self._client = client if client is not None else self._new_client(hosts, http_auth)
        self._owns_client = client is None

    @staticmethod
    def _new_client(
        hosts: Sequence[dict[str, Any]] | None, http_auth: tuple[str, str] | None
    ) -> Any:
        try:
            module = importlib.import_module("opensearchpy")
        except ImportError as exc:
            raise OptionalDependencyError(
                "OpenSearch retrieval requires the optional 'opensearch-py' dependency"
            ) from exc
        return module.AsyncOpenSearch(
            hosts=list(hosts or [{"host": "localhost", "port": 9200}]),
            http_auth=http_auth,
        )

    async def ensure_index(self, *, minimum_version: str = "2.19.0") -> None:
        info = await self._client.info()
        actual_version = str(info.get("version", {}).get("number", "0"))
        if _version_tuple(actual_version) < _version_tuple(minimum_version):
            raise RuntimeError(
                f"OpenSearch {minimum_version}+ required; server reported {actual_version}"
            )
        if not await self._client.indices.exists(index=self.index_name):
            await self._client.indices.create(
                index=self.index_name,
                body=strict_index_body(self.embedder.dimension),
            )
        else:
            mapping = await self._client.indices.get_mapping(index=self.index_name)
            properties = mapping[self.index_name]["mappings"]["properties"]
            actual_dimension = properties["embedding"].get("dimension")
            if actual_dimension != self.embedder.dimension:
                raise RuntimeError(
                    f"OpenSearch index {self.index_name!r} dimension is {actual_dimension}; "
                    f"embedder requires {self.embedder.dimension}"
                )
        await self._client.transport.perform_request(
            "PUT",
            f"/_search/pipeline/{self.pipeline_name}",
            body=rrf_pipeline_body(),
        )

    async def index(self, documents: Sequence[RetrievalDocument]) -> None:
        if not documents:
            return
        missing = [document for document in documents if document.dense_vector is None]
        generated = iter(
            await self.embedder.embed_documents([document.text for document in missing])
        )
        body: list[dict[str, Any]] = []
        for document in documents:
            vector = document.dense_vector if document.dense_vector is not None else next(generated)
            body.extend(
                [
                    {"index": {"_index": self.index_name, "_id": document.chunk_id}},
                    {
                        "chunk_id": document.chunk_id,
                        "document_id": document.document_id,
                        "text": document.text,
                        "embedding": list(vector),
                        "modality": document.modality.value,
                        "source_uri": document.source_uri,
                        "title": document.title,
                        "page": document.page,
                        "section": document.section,
                        "metadata": dict(document.metadata),
                    },
                ]
            )
        response = await self._client.bulk(body=body, refresh="wait_for")
        if response.get("errors"):
            failures = [
                item["index"].get("error")
                for item in response["items"]
                if item["index"].get("error")
            ]
            raise RuntimeError(f"OpenSearch bulk indexing failed: {failures}")

    async def delete(self, document_id: str) -> None:
        await self._client.delete_by_query(
            index=self.index_name,
            body={"query": {"term": {"document_id": document_id}}},
            refresh=True,
            conflicts="proceed",
        )

    async def delete_ids(self, external_ids: Sequence[str]) -> None:
        if not external_ids:
            return
        body: list[dict[str, Any]] = [
            {"delete": {"_index": self.index_name, "_id": external_id}}
            for external_id in external_ids
        ]
        response = await self._client.bulk(body=body, refresh="wait_for")
        failures = [
            item["delete"]["error"]
            for item in response.get("items", [])
            if item["delete"].get("error") and item["delete"].get("status") != 404
        ]
        if failures:
            raise RuntimeError(f"OpenSearch bulk deletion failed: {failures}")

    async def flush(self) -> None:
        await self._client.indices.flush(index=self.index_name)

    async def search(self, request: SearchRequest) -> list[SearchHit]:
        vector = await self.embedder.embed_query(request.query)
        filters = [{"term": {key: value}} for key, value in request.filters.items()]
        bm25: dict[str, Any] = {"match": {"text": {"query": request.query}}}
        knn: dict[str, Any] = {"knn": {"embedding": {"vector": vector, "k": request.limit * 3}}}
        if filters:
            bm25 = {"bool": {"must": [bm25], "filter": filters}}
            knn["knn"]["embedding"]["filter"] = {"bool": {"must": filters}}
        response = await self._client.search(
            index=self.index_name,
            params={"search_pipeline": self.pipeline_name},
            body={
                "size": request.limit,
                "_source": {"excludes": ["embedding"]},
                "query": {"hybrid": {"queries": [bm25, knn]}},
            },
        )
        return [self._hit(hit) for hit in response["hits"]["hits"]]

    def _hit(self, hit: dict[str, Any]) -> SearchHit:
        source = hit["_source"]
        return SearchHit(
            chunk_id=str(source["chunk_id"]),
            document_id=str(source["document_id"]),
            text=str(source["text"]),
            score=float(hit["_score"]),
            backend=self.name,
            modality=Modality(source.get("modality", "text")),
            source_uri=source.get("source_uri"),
            title=source.get("title"),
            page=source.get("page"),
            section=source.get("section"),
            metadata=source.get("metadata", {}),
            matched_backends=(self.name,),
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.close()


def _version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in value.split("-", 1)[0].split("."))
