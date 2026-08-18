from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

TERMINAL_A2A_STATES = {"completed", "failed", "canceled", "rejected"}


def canonical_arxiv_id(value: str) -> str:
    normalized = value.removeprefix("arXiv:").strip()
    base, separator, revision = normalized.rpartition("v")
    if separator and revision.isdigit() and base:
        return base
    return normalized


def idempotency_key(arxiv_id: str, content_hash: str) -> str:
    return f"{canonical_arxiv_id(arxiv_id)}:{content_hash}"


def parse_sse(payload: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in payload.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event: dict[str, Any] = {}
        data_lines: list[str] = []
        for line in block.splitlines():
            if not line or line.startswith(":"):
                continue
            field, separator, value = line.partition(":")
            if not separator:
                continue
            value = value.removeprefix(" ")
            if field == "data":
                data_lines.append(value)
            else:
                event[field] = value
        if data_lines:
            raw_data = "\n".join(data_lines)
            try:
                event["data"] = json.loads(raw_data)
            except json.JSONDecodeError:
                event["data"] = raw_data
        events.append(event)
    return events


def citation_metrics(expected: Iterable[str], returned: Iterable[str]) -> dict[str, float]:
    expected_list = list(dict.fromkeys(expected))
    returned_list = list(dict.fromkeys(returned))
    expected_set = set(expected_list)
    returned_set = set(returned_list)
    overlap = expected_set & returned_set
    precision = len(overlap) / len(returned_set) if returned_set else 0.0
    recall = len(overlap) / len(expected_set) if expected_set else 1.0
    reciprocal_rank = 0.0
    for rank, citation in enumerate(returned_list, start=1):
        if citation in expected_set:
            reciprocal_rank = 1.0 / rank
            break
    return {
        "precision": precision,
        "recall": recall,
        "reciprocal_rank": reciprocal_rank,
    }


def validate_mcp_response(response: dict[str, Any]) -> None:
    assert response.get("jsonrpc") == "2.0"
    assert "id" in response
    assert ("result" in response) != ("error" in response)
    if "error" in response:
        assert isinstance(response["error"].get("code"), int)
        assert isinstance(response["error"].get("message"), str)


def validate_a2a_task(task: dict[str, Any]) -> None:
    assert isinstance(task.get("id"), str) and task["id"]
    status = task.get("status")
    assert isinstance(status, dict)
    assert status.get("state") in {
        "submitted",
        "working",
        "input-required",
        "auth-required",
        *TERMINAL_A2A_STATES,
    }


@dataclass
class IdempotentStore:
    records: dict[str, dict[str, Any]]

    def put(self, key: str, value: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        if key in self.records:
            return self.records[key], False
        self.records[key] = value
        return value, True
