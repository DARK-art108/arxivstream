"""Offline JSON and SSE API contract tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi.testclient import TestClient

from arxivstream.agents.models import AgentAnswer, Citation
from arxivstream.api.app import create_app
from arxivstream.orchestration.models import RunStatus, RunSubmission, SubmissionRequest


class FakeLLM:
    async def close(self) -> None:
        return None


class FakeAgent:
    llm = FakeLLM()

    async def ask(self, query: str, **controls: object) -> AgentAnswer:
        del query, controls
        return AgentAnswer(
            answer="Grounded [chunk-1]",
            citations=(Citation("chunk-1", "doc-1", "Evidence"),),
        )

    async def stream(self, query: str, *, limit: int) -> AsyncIterator[str]:
        del query, limit
        yield '{"event":"token","text":"Grounded"}'
        yield '{"event":"done","citations":[]}'


class FakeOrchestration:
    submitted: SubmissionRequest | None = None

    async def health(self) -> bool:
        return True

    async def submit(self, request: SubmissionRequest) -> RunSubmission:
        self.submitted = request
        return RunSubmission(run_id="prefect-1", status="pending")

    async def status(self, run_id: str) -> RunStatus | None:
        del run_id
        return None


def test_json_and_sse_contracts() -> None:
    orchestration = FakeOrchestration()
    with TestClient(
        create_app(
            agent_service=FakeAgent(),  # type: ignore[arg-type]
            orchestration_client=orchestration,
        )
    ) as client:
        response = client.post("/v1/ask", json={"query": "question"})
        assert response.status_code == 200
        assert response.json()["citations"][0]["chunk_id"] == "chunk-1"

        stream = client.post("/v1/ask/stream", json={"query": "question"})
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert "data: " in stream.text

        ingestion = client.post(
            "/api/v1/papers",
            json={"arxiv_id": "2401.00001v2", "idempotency_key": "smoke-key"},
        )
        assert ingestion.status_code == 202
        assert ingestion.json()["run_id"] == "prefect-1"
        assert orchestration.submitted is not None
        assert orchestration.submitted.sources[0].arxiv_id == "2401.00001v2"
