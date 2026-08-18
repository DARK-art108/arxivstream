from __future__ import annotations

import os
import urllib.parse

import pytest

pytestmark = pytest.mark.load


def test_load_target_is_explicit_and_bounded() -> None:
    target = os.getenv("ARXIVSTREAM_BASE_URL", "http://localhost:8000")
    parsed = urllib.parse.urlparse(target)
    assert parsed.scheme in {"http", "https"}
    assert parsed.hostname
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        assert os.getenv("ARXIVSTREAM_ALLOW_NONLOCAL_LOAD") == "1"

    users = int(os.getenv("ARXIVSTREAM_LOAD_USERS", "10"))
    duration_seconds = int(os.getenv("ARXIVSTREAM_LOAD_SECONDS", "120"))
    assert 1 <= users <= 100
    assert 1 <= duration_seconds <= 900
