"""Bounded read-heavy load profile.

Run only against an approved target:
  ARXIVSTREAM_RUN_LOAD=1 locust --host http://localhost:8000 \
    --headless -u 10 -r 2 -t 2m --stop-timeout 10
"""

from __future__ import annotations

import os
import urllib.parse

from locust import HttpUser, between, task


def assert_safe_target(host: str) -> None:
    parsed = urllib.parse.urlparse(host)
    if (
        parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        and os.getenv("ARXIVSTREAM_ALLOW_NONLOCAL_LOAD") != "1"
    ):
        raise RuntimeError("non-local load target requires ARXIVSTREAM_ALLOW_NONLOCAL_LOAD=1")


class ArxivStreamUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self) -> None:
        if os.getenv("ARXIVSTREAM_RUN_LOAD") != "1":
            raise RuntimeError("set ARXIVSTREAM_RUN_LOAD=1 to enable load traffic")
        assert_safe_target(self.host)
        self.correlation_id = f"locust-{id(self)}"

    @task(6)
    def search(self) -> None:
        self.client.post(
            "/api/v1/search",
            json={"query": "attention fixture", "limit": 5},
            headers={"X-Correlation-ID": self.correlation_id},
            name="/api/v1/search",
            timeout=10,
        )

    @task(3)
    def answer(self) -> None:
        self.client.post(
            "/api/v1/answers",
            json={"query": "Summarize with citations", "limit": 5},
            headers={"X-Correlation-ID": self.correlation_id},
            name="/api/v1/answers",
            timeout=20,
        )

    @task(1)
    def health(self) -> None:
        self.client.get("/api/v1/health", name="/api/v1/health", timeout=5)
