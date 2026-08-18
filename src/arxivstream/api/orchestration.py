"""Mountable orchestration submission and polling routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from arxivstream.orchestration.client import OrchestrationClient
from arxivstream.orchestration.models import RunStatus, RunSubmission, SubmissionRequest


def create_orchestration_router(client: OrchestrationClient) -> APIRouter:
    router = APIRouter(prefix="/orchestration", tags=["orchestration"])

    def orchestration_client() -> OrchestrationClient:
        return client

    service_dependency = Depends(orchestration_client)

    @router.get("/health")
    async def health(
        response: Response,
        service: OrchestrationClient = service_dependency,
    ) -> dict[str, str]:
        healthy = await service.health()
        if not healthy:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "ok" if healthy else "unavailable"}

    @router.post("/runs", response_model=RunSubmission, status_code=status.HTTP_202_ACCEPTED)
    async def submit(
        body: SubmissionRequest,
        service: OrchestrationClient = service_dependency,
    ) -> RunSubmission:
        submission = await service.submit(body)
        if submission.duplicate:
            return submission.model_copy(update={"status": "duplicate"})
        return submission

    @router.get("/runs/{run_id}", response_model=RunStatus)
    async def get_status(
        run_id: str,
        service: OrchestrationClient = service_dependency,
    ) -> RunStatus:
        run = await service.status(run_id)
        if run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="run not found")
        return run

    return router
