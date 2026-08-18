from __future__ import annotations

from typing import Any

import pytest
from tests.support import citation_metrics

pytestmark = pytest.mark.golden


def test_golden_dataset_schema(golden_dataset: dict[str, Any]) -> None:
    assert golden_dataset["schema_version"] == 1
    case_ids = [case["id"] for case in golden_dataset["cases"]]
    assert len(case_ids) == len(set(case_ids))
    for case in golden_dataset["cases"]:
        assert case["query"].strip()
        assert isinstance(case["expected_citations"], list)
        assert isinstance(case["retrieved_citations"], list)


def test_citation_quality_meets_offline_baseline(
    golden_dataset: dict[str, Any],
) -> None:
    nonempty_cases = [case for case in golden_dataset["cases"] if case["expected_citations"]]
    metrics = [
        citation_metrics(
            case["expected_citations"],
            case["retrieved_citations"],
        )
        for case in nonempty_cases
    ]
    mean_precision = sum(item["precision"] for item in metrics) / len(metrics)
    mean_recall = sum(item["recall"] for item in metrics) / len(metrics)

    assert mean_precision >= 0.75
    assert mean_recall >= 0.90


def test_every_claim_is_grounded_in_an_expected_citation(
    golden_dataset: dict[str, Any],
) -> None:
    for case in golden_dataset["cases"]:
        expected = set(case["expected_citations"])
        for claim in case["claims"]:
            citations = set(claim["citation_ids"])
            assert citations
            assert citations <= expected


def test_metric_deduplicates_retried_stream_citations() -> None:
    metrics = citation_metrics(["paper#p1"], ["paper#p1", "paper#p1"])
    assert metrics == {
        "precision": 1.0,
        "recall": 1.0,
        "reciprocal_rank": 1.0,
    }
