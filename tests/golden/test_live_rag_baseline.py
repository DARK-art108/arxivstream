from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from typing import Any

import pytest

pytestmark = [pytest.mark.golden, pytest.mark.live]


def test_live_rag_meets_golden_baseline(golden_dataset: dict[str, Any]) -> None:
    base_url = os.environ["ARXIVSTREAM_BASE_URL"].rstrip("/")
    assert urllib.parse.urlparse(base_url).scheme in {"http", "https"}
    evaluated = 0
    for case in golden_dataset["cases"]:
        if not case["expected_citations"]:
            continue
        request = urllib.request.Request(  # noqa: S310 - scheme validated above
            f"{base_url}/api/v1/answers",
            data=json.dumps({"query": case["query"], "limit": 5}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310
            payload = json.load(response)
        answer = payload["answer"].lower()
        citation_ids = {
            citation.get("citation_id") or citation.get("id") for citation in payload["citations"]
        }
        assert any(term.lower() in answer for term in case["expected_answer_terms"])
        assert citation_ids & set(case["expected_citations"])
        evaluated += 1
    assert evaluated > 0


def test_langfuse_live_evaluation_is_configured() -> None:
    assert os.environ.get("ARXIVSTREAM_TELEMETRY__LANGFUSE_PUBLIC_KEY")
    assert os.environ.get("ARXIVSTREAM_TELEMETRY__LANGFUSE_SECRET_KEY")
