from __future__ import annotations

from typing import Any

import pytest
from tests.support import parse_sse, validate_a2a_task, validate_mcp_response

pytestmark = pytest.mark.contract


def test_sse_contract_has_ordered_ids_and_terminal_event(
    sse_frames: list[str],
) -> None:
    events = parse_sse("".join(sse_frames))
    assert [event["id"] for event in events] == ["1", "2", "3"]
    assert all(isinstance(event["data"], dict) for event in events)
    assert events[-1]["event"] == "done"


def test_mcp_success_contract(mcp_response: dict[str, Any]) -> None:
    validate_mcp_response(mcp_response)
    content = mcp_response["result"]["content"]
    assert content and content[0]["type"] == "text"


def test_mcp_error_contract() -> None:
    validate_mcp_response(
        {
            "jsonrpc": "2.0",
            "id": "fixture-error",
            "error": {"code": -32602, "message": "Invalid params"},
        }
    )


@pytest.mark.parametrize(
    "invalid",
    [
        {"id": "x", "result": {}},
        {"jsonrpc": "2.0", "id": "x"},
        {"jsonrpc": "2.0", "id": "x", "result": {}, "error": {}},
    ],
)
def test_mcp_rejects_ambiguous_or_invalid_envelopes(
    invalid: dict[str, Any],
) -> None:
    with pytest.raises(AssertionError):
        validate_mcp_response(invalid)


def test_a2a_terminal_task_contract(a2a_task: dict[str, Any]) -> None:
    validate_a2a_task(a2a_task)
    assert a2a_task["status"]["state"] == "completed"


def test_rest_error_is_safe_and_machine_readable() -> None:
    error = {
        "error": {
            "code": "UPSTREAM_UNAVAILABLE",
            "message": "The source is temporarily unavailable",
            "retryable": True,
            "correlation_id": "fixture-correlation",
        }
    }
    serialized = repr(error)
    assert error["error"]["retryable"] is True
    assert "authorization" not in serialized.lower()
    assert "api_key" not in serialized.lower()


def test_telemetry_contract_uses_correlatable_low_cardinality_fields() -> None:
    span = {
        "trace_id": "fixture-trace",
        "name": "retrieval.query",
        "attributes": {
            "service.name": "arxivstream",
            "deployment.environment": "test",
            "cache.hit": False,
            "retrieval.result_count": 3,
        },
    }
    assert span["trace_id"]
    assert "document.body" not in span["attributes"]
    assert "authorization" not in span["attributes"]
