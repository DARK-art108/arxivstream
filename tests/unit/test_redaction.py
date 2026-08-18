from arxivstream.ingestion.redaction import redact_spans


def test_redacts_descending_without_offset_drift() -> None:
    text = "Email Ada at ada@example.com or call 555-0100."
    result = redact_spans(
        text,
        [
            {"start": 13, "end": 28, "label": "email", "score": 0.99},
            {"start": 37, "end": 45, "label": "phone number", "score": 0.95},
        ],
    )

    assert result.text == ("Email Ada at [REDACTED_EMAIL] or call [REDACTED_PHONE_NUMBER].")
    assert [finding.start for finding in result.findings] == [13, 37]
    assert all(finding.value_hash for finding in result.findings)


def test_overlaps_prefer_confidence_then_length() -> None:
    result = redact_spans(
        "Jane Smith",
        [
            {"start": 0, "end": 4, "label": "person", "score": 0.8},
            {"start": 0, "end": 10, "label": "person", "score": 0.9},
        ],
    )

    assert result.text == "[REDACTED_PERSON]"
    assert len(result.findings) == 1


def test_invalid_spans_are_ignored() -> None:
    result = redact_spans("safe", [{"start": -1, "end": 9, "label": "email"}])
    assert result.text == "safe"
    assert result.findings == ()
