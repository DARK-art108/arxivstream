#!/usr/bin/env python3
"""Bounded, stdlib-only smoke checks for arxivstream."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class Step:
    name: str
    method: str
    path: str
    payload: dict[str, Any] | None = None
    expected_statuses: tuple[int, ...] = (200,)


def default_steps(run_id: str) -> list[Step]:
    ingest = {
        "arxiv_id": "2401.00001v2",
        "idempotency_key": f"smoke:{run_id}:2401.00001",
        "test_run_id": run_id,
    }
    return [
        Step("health", "GET", "/api/v1/health"),
        Step(
            "airflow_to_prefect",
            "POST",
            "/api/v1/orchestration/runs",
            {
                "operation": "ingest",
                "sources": [
                    {
                        "source_uri": "https://arxiv.org/pdf/2401.00001v2.pdf",
                        "version": "2401.00001v2",
                        "arxiv_id": "2401.00001v2",
                        "correlation_id": run_id,
                    }
                ],
                "idempotency_key": f"smoke:{run_id}:orchestration",
            },
            (200, 201, 202),
        ),
        Step("ingest", "POST", "/api/v1/papers", ingest, (200, 201, 202)),
        Step("ingest_idempotent_retry", "POST", "/api/v1/papers", ingest, (200, 202, 409)),
        Step(
            "retrieval",
            "POST",
            "/api/v1/search",
            {"query": "deterministic fixture", "limit": 3},
        ),
        Step(
            "api_answer",
            "POST",
            "/api/v1/answers",
            {"query": "Summarize with citations", "stream": False},
            (200, 201, 202),
        ),
        Step(
            "sse",
            "POST",
            "/api/v1/answers/stream",
            {"query": "Summarize with citations"},
        ),
        Step(
            "mcp",
            "POST",
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": run_id,
                "method": "tools/list",
                "params": {},
            },
        ),
        Step(
            "a2a",
            "POST",
            "/a2a/tasks",
            {
                "id": run_id,
                "message": {
                    "role": "user",
                    "parts": [{"kind": "text", "text": "Find fixture paper"}],
                },
            },
            (200, 201, 202),
        ),
        Step("cache", "GET", "/api/v1/admin/cache/status"),
        Step("telemetry", "GET", "/api/v1/admin/telemetry/status"),
    ]


def offline_checks() -> list[dict[str, Any]]:
    run_id = "offline-fixture"
    steps = default_steps(run_id)
    assert steps[1].payload and steps[1].payload["operation"] == "ingest"
    assert steps[2].payload == steps[3].payload
    assert steps[6].path == "/api/v1/answers/stream"
    assert steps[7].payload and steps[7].payload["jsonrpc"] == "2.0"
    assert steps[8].payload and steps[8].payload["message"]["role"] == "user"
    return [{"name": step.name, "status": "modeled"} for step in steps]


def read_auth_header(path: str | None) -> str | None:
    if not path:
        return None
    value = Path(path).read_text(encoding="utf-8").strip()
    if not value or "\n" in value:
        raise ValueError("auth header file must contain exactly one non-empty line")
    return value


def request_step(
    base_url: str,
    step: Step,
    timeout: float,
    correlation_id: str,
    auth_header: str | None,
) -> dict[str, Any]:
    url = urllib.parse.urljoin(base_url.rstrip("/") + "/", step.path.lstrip("/"))
    body = json.dumps(step.payload).encode() if step.payload is not None else None
    headers = {
        "Accept": "text/event-stream, application/json",
        "Content-Type": "application/json",
        "X-Correlation-ID": correlation_id,
    }
    if auth_header:
        headers["Authorization"] = auth_header
    request = urllib.request.Request(url, data=body, headers=headers, method=step.method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            sample = response.read(4096).decode("utf-8", errors="replace")
            status = response.status
    except urllib.error.HTTPError as error:
        sample = error.read(4096).decode("utf-8", errors="replace")
        status = error.code
    if status not in step.expected_statuses:
        raise RuntimeError(
            f"{step.name}: expected {step.expected_statuses}, got {status}: {sample[:200]}"
        )
    return {"name": step.name, "status": status, "bytes_sampled": len(sample)}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="model checks only")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--allow-network", action="store_true", help="explicitly enable HTTP calls")
    parser.add_argument(
        "--allow-nonlocal",
        action="store_true",
        help="acknowledge traffic to a non-loopback host",
    )
    parser.add_argument("--auth-header-file", help="file containing the header value")
    parser.add_argument("--timeout", type=float, default=10.0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.offline or not args.allow_network:
        results = offline_checks()
        print(json.dumps({"mode": "offline", "steps": results}, indent=2))
        return 0

    parsed = urllib.parse.urlparse(args.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("base URL must be an absolute HTTP(S) URL")
    if parsed.hostname not in LOCAL_HOSTS and not args.allow_nonlocal:
        raise ValueError("non-local target requires --allow-nonlocal")
    if args.timeout <= 0 or args.timeout > 60:
        raise ValueError("timeout must be greater than 0 and at most 60 seconds")

    run_id = str(uuid.uuid4())
    auth_header = read_auth_header(args.auth_header_file)
    results = [
        request_step(args.base_url, step, args.timeout, run_id, auth_header)
        for step in default_steps(run_id)
    ]
    print(json.dumps({"mode": "live", "correlation_id": run_id, "steps": results}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"smoke test failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
