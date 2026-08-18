"""Prefect API adapter with deterministic duplicate-request semantics."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Protocol

import httpx

from arxivstream.orchestration.models import (
    Operation,
    RunStatus,
    RunSubmission,
    SubmissionRequest,
)

DEPLOYMENTS = {
    Operation.INGEST: "ingest-batch/batch",
    Operation.BACKFILL: "backfill-sources/backfill",
    Operation.REINDEX: "reindex-document/reindex",
    Operation.REPLAY_DLQ: "replay-dead-letter/dead-letter",
}

PREFECT_STATES = {
    "SCHEDULED": "pending",
    "PENDING": "pending",
    "RUNNING": "running",
    "COMPLETED": "succeeded",
    "FAILED": "failed",
    "CRASHED": "failed",
    "CANCELLED": "failed",
    "CANCELLING": "running",
    "PAUSED": "pending",
}


class OrchestrationClient(Protocol):
    async def submit(self, request: SubmissionRequest) -> RunSubmission: ...

    async def status(self, run_id: str) -> RunStatus | None: ...

    async def health(self) -> bool: ...


class PrefectApiClient:
    def __init__(
        self,
        api_url: str = "http://localhost:4200/api",
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(base_url=api_url.rstrip("/"), timeout=15)
        self._requests: dict[str, tuple[str, Operation]] = {}

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def health(self) -> bool:
        try:
            response = await self._client.get("/health")
            return response.is_success
        except httpx.HTTPError:
            return False

    async def submit(self, request: SubmissionRequest) -> RunSubmission:
        key = request.idempotency_key or self._request_key(request)
        previous = self._requests.get(key)
        if previous is not None:
            return RunSubmission(run_id=previous[0], status="pending", duplicate=True)

        deployment_name = DEPLOYMENTS[request.operation]
        deployment_response = await self._client.get(
            f"/deployments/name/{deployment_name}",
        )
        deployment_response.raise_for_status()
        deployment_id = str(deployment_response.json()["id"])
        response = await self._client.post(
            f"/deployments/{deployment_id}/create_flow_run",
            json={
                "name": f"{request.operation.value}-{key[:12]}",
                "idempotency_key": key,
                "parameters": self._parameters(request),
                "tags": [f"idempotency:{key}", f"operation:{request.operation.value}"],
            },
        )
        response.raise_for_status()
        run_id = str(response.json()["id"])
        self._requests[key] = (run_id, request.operation)
        return RunSubmission(run_id=run_id, status="pending")

    async def status(self, run_id: str) -> RunStatus | None:
        response = await self._client.get(f"/flow_runs/{run_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        payload = response.json()
        tags = payload.get("tags", [])
        operation = self._tag_value(tags, "operation") or Operation.INGEST.value
        key = self._tag_value(tags, "idempotency") or ""
        state = payload.get("state") or {}
        state_type = str(state.get("type", "PENDING")).upper()
        message = state.get("message")
        return RunStatus(
            run_id=run_id,
            status=PREFECT_STATES.get(state_type, state_type.lower()),
            operation=Operation(operation),
            idempotency_key=key,
            error=str(message) if state_type in {"FAILED", "CRASHED"} and message else None,
            result={"prefect_state": state_type},
        )

    @staticmethod
    def _request_key(request: SubmissionRequest) -> str:
        keys = sorted(source.idempotency_key(request.operation) for source in request.sources)
        return keys[0] if len(keys) == 1 else hashlib.sha256("|".join(keys).encode()).hexdigest()

    @staticmethod
    def _parameters(request: SubmissionRequest) -> dict[str, object]:
        sources = [source.model_dump(mode="json") for source in request.sources]
        if request.operation is Operation.REINDEX:
            return {"source": sources[0], "backends": request.backends}
        if request.operation is Operation.REPLAY_DLQ:
            return {"failed_sources": sources, "concurrency": request.concurrency}
        return {"sources": sources, "concurrency": request.concurrency}

    @staticmethod
    def _tag_value(tags: list[object], prefix: str) -> str | None:
        marker = f"{prefix}:"
        return next(
            (str(tag)[len(marker) :] for tag in tags if str(tag).startswith(marker)),
            None,
        )


def connection_api_url(extra: Mapping[str, object], host: str | None) -> str:
    """Resolve an Airflow HTTP connection without leaking credentials."""
    configured = extra.get("api_url")
    if configured:
        return str(configured).rstrip("/")
    return (host or "http://prefect-server:4200/api").rstrip("/")
