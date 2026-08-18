from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]


MARKERS = {
    "unit": "pure offline unit test",
    "contract": "protocol or schema contract test",
    "integration": "container or live dependency integration test",
    "e2e": "deployed-system end-to-end test",
    "golden": "deterministic quality regression test",
    "load": "bounded load or performance test",
}


def pytest_configure(config: pytest.Config) -> None:
    for name, description in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {description}")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    del config
    gates = {
        "integration": "ARXIVSTREAM_RUN_INTEGRATION",
        "e2e": "ARXIVSTREAM_RUN_E2E",
        "live": "ARXIVSTREAM_RUN_LIVE_EVALS",
        "load": "ARXIVSTREAM_RUN_LOAD",
    }
    for item in items:
        for marker, environment_variable in gates.items():
            if item.get_closest_marker(marker) and os.getenv(environment_variable) != "1":
                item.add_marker(
                    pytest.mark.skip(
                        reason=f"set {environment_variable}=1 to enable {marker} tests"
                    )
                )


@pytest.fixture(scope="session")
def project_root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def golden_dataset(project_root: Path) -> dict[str, Any]:
    path = project_root / "data" / "golden_dataset.json"
    with path.open(encoding="utf-8") as stream:
        return cast(dict[str, Any], json.load(stream))


@pytest.fixture
def paper_record() -> dict[str, Any]:
    return {
        "arxiv_id": "2401.00001v2",
        "canonical_id": "2401.00001",
        "revision": 2,
        "title": "A Deterministic Fixture Paper",
        "abstract": "A synthetic public-domain fixture for offline verification.",
        "authors": ["Ada Example", "Lin Test"],
        "license": "CC0-1.0",
        "source_url": "https://arxiv.org/abs/2401.00001",
        "content_hash": "sha256:fixture-v2",
    }


@pytest.fixture
def sse_frames() -> list[str]:
    return [
        'id: 1\nevent: citation\ndata: {"citation_id":"2401.00001#p1"}\n\n',
        'id: 2\nevent: token\ndata: {"text":"Synthetic"}\n\n',
        'id: 3\nevent: done\ndata: {"status":"completed"}\n\n',
    ]


@pytest.fixture
def mcp_response() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": "fixture-1",
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": "Synthetic answer [2401.00001#p1].",
                }
            ],
            "isError": False,
        },
    }


@pytest.fixture
def a2a_task() -> dict[str, Any]:
    return {
        "id": "task-fixture-1",
        "status": {"state": "completed"},
        "artifacts": [
            {
                "name": "answer",
                "parts": [{"kind": "text", "text": "Synthetic answer"}],
            }
        ],
    }
