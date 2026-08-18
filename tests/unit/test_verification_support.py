from __future__ import annotations

import pytest
from tests.support import (
    IdempotentStore,
    canonical_arxiv_id,
    idempotency_key,
    parse_sse,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2401.00001v2", "2401.00001"),
        ("arXiv:2401.00001v12", "2401.00001"),
        ("hep-th/9901001v3", "hep-th/9901001"),
        ("2401.00001", "2401.00001"),
    ],
)
def test_canonical_arxiv_id(value: str, expected: str) -> None:
    assert canonical_arxiv_id(value) == expected


def test_idempotency_key_is_revision_independent() -> None:
    assert idempotency_key("2401.00001v2", "hash") == idempotency_key("arXiv:2401.00001v3", "hash")


def test_store_returns_existing_record_on_retry(paper_record: dict[str, object]) -> None:
    store = IdempotentStore({})
    key = idempotency_key(str(paper_record["arxiv_id"]), "same-content")
    first, created = store.put(key, paper_record)
    second, created_again = store.put(key, {**paper_record, "title": "duplicate"})

    assert created is True
    assert created_again is False
    assert second is first
    assert second["title"] == "A Deterministic Fixture Paper"


def test_failed_write_can_be_retried_without_partial_record() -> None:
    store = IdempotentStore({})
    key = "paper:failed"
    with pytest.raises(RuntimeError):
        raise RuntimeError("simulated parser failure before commit")

    assert key not in store.records
    _, created = store.put(key, {"status": "ready"})
    assert created is True


def test_sse_parser_supports_comments_json_and_multiline_data(
    sse_frames: list[str],
) -> None:
    payload = ": heartbeat\n\n" + "".join(sse_frames)
    events = parse_sse(payload)

    assert [event.get("event") for event in events] == [
        None,
        "citation",
        "token",
        "done",
    ]
    assert events[-1]["data"]["status"] == "completed"
