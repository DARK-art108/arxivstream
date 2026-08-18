"""Offline orchestration contract and Prefect adapter tests."""

from __future__ import annotations

import json
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from arxivstream.api.orchestration import create_orchestration_router
from arxivstream.orchestration.client import PrefectApiClient
from arxivstream.orchestration.models import (
    Operation,
    RunStatus,
    RunSubmission,
    SourceReference,
    SubmissionRequest,
)


class FakeOrchestration:
    async def health(self) -> bool:
        return True

    async def submit(self, request: SubmissionRequest) -> RunSubmission:
        del request
        return RunSubmission(run_id="run-1", status="pending", duplicate=True)

    async def status(self, run_id: str) -> RunStatus | None:
        if run_id == "missing":
            return None
        return RunStatus(
            run_id=run_id,
            status="running",
            operation=Operation.INGEST,
            idempotency_key="key",
        )


def request() -> SubmissionRequest:
    return SubmissionRequest(
        sources=[
            SourceReference.model_validate(
                {
                    "source_uri": "https://arxiv.org/pdf/2401.00001.pdf",
                    "version": "v1",
                    "arxiv_id": "2401.00001",
                }
            )
        ]
    )


def test_source_idempotency_is_stable_and_operation_scoped() -> None:
    source = request().sources[0]
    assert source.idempotency_key() == source.idempotency_key()
    assert source.idempotency_key() != source.idempotency_key(Operation.REINDEX)


def test_mountable_router_exposes_duplicate_and_polling_semantics() -> None:
    app = FastAPI()
    app.include_router(create_orchestration_router(FakeOrchestration()), prefix="/api/v1")
    with TestClient(app) as client:
        submitted = client.post(
            "/api/v1/orchestration/runs",
            json={"sources": [request().sources[0].model_dump(mode="json")]},
        )
        assert submitted.status_code == 202
        assert submitted.json()["status"] == "duplicate"
        assert client.get("/api/v1/orchestration/runs/run-1").json()["status"] == "running"
        assert client.get("/api/v1/orchestration/runs/missing").status_code == 404


async def test_prefect_adapter_uses_server_idempotency_and_polls_state() -> None:
    calls: list[httpx.Request] = []

    def handler(incoming: httpx.Request) -> httpx.Response:
        calls.append(incoming)
        if incoming.url.path.endswith("/deployments/name/ingest-batch/batch"):
            return httpx.Response(200, json={"id": "deployment-1"})
        if incoming.url.path.endswith("/create_flow_run"):
            return httpx.Response(201, json={"id": "run-1"})
        return httpx.Response(
            200,
            json={
                "id": "run-1",
                "tags": ["operation:ingest", "idempotency:key"],
                "state": {"type": "RUNNING"},
            },
        )

    http_client = httpx.AsyncClient(
        base_url="http://prefect.test/api",
        transport=httpx.MockTransport(handler),
    )
    client = PrefectApiClient(client=http_client)
    first = await client.submit(request())
    duplicate = await client.submit(request())
    run = await client.status(first.run_id)
    await http_client.aclose()

    assert duplicate.duplicate
    assert run is not None and run.status == "running"
    create_call = next(call for call in calls if call.url.path.endswith("/create_flow_run"))
    payload: dict[str, Any] = json.loads(create_call.content)
    assert payload["idempotency_key"]
