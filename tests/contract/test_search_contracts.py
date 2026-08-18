from __future__ import annotations

from arxivstream.infrastructure.opensearch import rrf_pipeline_body, strict_index_body
from arxivstream.retrieval.models import SearchRequest, SparseVector


def test_opensearch_mapping_is_strict_bm25_hnsw_1024() -> None:
    body = strict_index_body()
    mappings = body["mappings"]
    properties = mappings["properties"]

    assert mappings["dynamic"] == "strict"
    assert properties["text"]["type"] == "text"
    assert properties["embedding"]["type"] == "knn_vector"
    assert properties["embedding"]["dimension"] == 1024
    assert properties["embedding"]["method"]["name"] == "hnsw"


def test_opensearch_pipeline_uses_score_ranker_rrf() -> None:
    processor = rrf_pipeline_body()["phase_results_processors"][0]

    assert processor["score-ranker-processor"]["combination"]["technique"] == "rrf"


def test_search_request_rejects_invalid_budget() -> None:
    try:
        SearchRequest(query="query", timeout_seconds=0)
    except ValueError as exc:
        assert "timeout_seconds" in str(exc)
    else:
        raise AssertionError("invalid timeout was accepted")


def test_sparse_vector_lengths_match() -> None:
    try:
        SparseVector(indices=(1,), values=(0.1, 0.2))
    except ValueError as exc:
        assert "equal length" in str(exc)
    else:
        raise AssertionError("malformed sparse vector was accepted")
