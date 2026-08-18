from __future__ import annotations

import json
import os
import urllib.request

import pytest


@pytest.mark.e2e
def test_live_health_contract() -> None:
    base_url = os.environ["ARXIVSTREAM_BASE_URL"].rstrip("/")
    request = urllib.request.Request(
        f"{base_url}/api/v1/health",
        headers={"Accept": "application/json"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        payload = json.load(response)
    assert response.status == 200
    assert payload.get("status") in {"ok", "healthy", "ready"}


@pytest.mark.e2e
def test_live_rag_contract() -> None:
    base_url = os.environ["ARXIVSTREAM_BASE_URL"].rstrip("/")
    request = urllib.request.Request(
        f"{base_url}/api/v1/answers",
        data=json.dumps({"query": "What is retrieval augmented generation?", "limit": 3}).encode(),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    assert response.status == 200
    assert payload["answer"].strip()
    assert payload["citations"]
