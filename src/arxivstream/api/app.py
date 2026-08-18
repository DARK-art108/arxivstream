"""FastAPI application factory and lifespan composition."""

from __future__ import annotations

import asyncio
import inspect
import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import asdict
from typing import Annotated, cast

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from arxivstream.agents.models import RiskLevel
from arxivstream.agents.service import AgentService
from arxivstream.bootstrap.container import Container
from arxivstream.bootstrap.runtime import build_runtime
from arxivstream.interfaces.a2a import create_a2a_app
from arxivstream.interfaces.gradio import mount_gradio
from arxivstream.interfaces.mcp import create_mcp_server
from arxivstream.observability.middleware import CorrelationMiddleware
from arxivstream.observability.telemetry import SSE_CONNECTIONS, Telemetry
from arxivstream.orchestration.client import OrchestrationClient, PrefectApiClient
from arxivstream.orchestration.models import Operation, SourceReference, SubmissionRequest
from arxivstream.retrieval.models import SearchRequest as RetrievalSearchRequest

from .orchestration import create_orchestration_router
from .schemas import (
    AgenticRequest,
    AskRequest,
    AskResponse,
    CitationResponse,
    FeedbackRequest,
    FeedbackResponse,
    HealthResponse,
    PaperIngestionRequest,
    ReadinessResponse,
    SearchHitResponse,
    SearchRequest,
    SearchResponse,
    SSEEventType,
    SSEPayload,
)


def _service(request: Request) -> AgentService:
    container = getattr(request.app.state, "container", None)
    if container is not None:
        return cast(Container, container).resolve(AgentService)
    service = getattr(request.app.state, "agent_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="agent service unavailable")
    return cast(AgentService, service)


def _telemetry(request: Request) -> Telemetry:
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise HTTPException(status_code=503, detail="telemetry unavailable")
    return cast(Container, container).resolve(Telemetry)


AgentDependency = Annotated[AgentService, Depends(_service)]
TelemetryDependency = Annotated[Telemetry, Depends(_telemetry)]


def _encode_sse(payload: SSEPayload) -> str:
    return (
        f"id: {payload.request_id}:{payload.sequence}\n"
        f"event: {payload.event.value}\n"
        f"data: {payload.model_dump_json()}\n\n"
    )


def create_app(
    *,
    agent_service: AgentService | None = None,
    service_factory: Callable[[], AgentService | Awaitable[AgentService]] | None = None,
    orchestration_client: OrchestrationClient | None = None,
) -> FastAPI:
    prefect_client = orchestration_client or PrefectApiClient()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        service = agent_service
        runtime: Container | None = None
        if service is None and service_factory is not None:
            created = service_factory()
            service = await created if inspect.isawaitable(created) else created
        elif service is None:
            runtime = await build_runtime()
            service = runtime.resolve(AgentService)
            app.state.container = runtime
        app.state.agent_service = service
        async with AsyncExitStack() as stack:
            if service is not None:
                mcp_app = create_mcp_server(service).http_app(path="/")
                await stack.enter_async_context(mcp_app.lifespan(mcp_app))
                app.mount("/mcp", mcp_app)
                app.mount("/a2a", create_a2a_app(service))
                mount_gradio(app, service, path="/ui")
            try:
                yield
            finally:
                close_orchestration = getattr(prefect_client, "close", None)
                if close_orchestration is not None:
                    await close_orchestration()
                if runtime is not None:
                    await runtime.close()
                elif service is not None:
                    close = getattr(service, "close", None)
                    if close is not None:
                        await close()
                    else:
                        await service.llm.close()

    app = FastAPI(title="arxivstream", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationMiddleware)
    router = APIRouter()

    @router.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok")

    @router.get("/readiness", response_model=ReadinessResponse)
    async def readiness(request: Request) -> ReadinessResponse:
        _service(request)
        return ReadinessResponse(status="ready", checks={"agent_service": True})

    @router.get("/papers/{paper_id}")
    async def paper(paper_id: str) -> dict[str, str]:
        return {"id": paper_id, "canonical_url": f"https://arxiv.org/abs/{paper_id}"}

    @router.post("/papers", status_code=202)
    async def ingest_paper(body: PaperIngestionRequest) -> dict[str, object]:
        source = SourceReference.model_validate(
            {
                "source_uri": f"https://arxiv.org/pdf/{body.arxiv_id}.pdf",
                "version": body.arxiv_id,
                "arxiv_id": body.arxiv_id,
                "correlation_id": body.test_run_id,
            }
        )
        submission = await prefect_client.submit(
            SubmissionRequest(
                operation=Operation.INGEST,
                sources=[source],
                idempotency_key=body.idempotency_key,
            )
        )
        return submission.model_dump()

    @router.post("/search", response_model=SearchResponse)
    async def search(body: SearchRequest, service: AgentDependency) -> SearchResponse:
        result = await service.retriever.search(
            RetrievalSearchRequest(query=body.query, limit=body.limit, filters=body.filters)
        )
        return SearchResponse(
            hits=[
                SearchHitResponse(
                    chunk_id=item.chunk_id,
                    document_id=item.document_id,
                    text=item.text,
                    score=item.score,
                    backend=item.backend,
                    source_uri=item.source_uri,
                    title=item.title,
                    page=item.page,
                )
                for item in result.hits
            ],
            degraded_backends=list(result.degraded_backends),
        )

    @router.post("/answers", response_model=AskResponse)
    async def ask(body: AskRequest, service: AgentDependency) -> AskResponse:
        answer = await service.ask(
            body.query,
            limit=body.limit,
            filters=body.filters,
            risk=RiskLevel.RESTRICTED if body.restricted else RiskLevel.PUBLIC,
        )
        return AskResponse(
            answer=answer.answer,
            citations=[CitationResponse(**asdict(item)) for item in answer.citations],
            degraded_backends=list(answer.degraded_backends),
            cache_hit=answer.cache_hit,
        )

    @router.post("/answers/stream")
    async def ask_stream(body: AskRequest, service: AgentDependency) -> StreamingResponse:
        request_id = uuid.uuid4().hex
        SSE_CONNECTIONS.labels("/api/v1/answers/stream").inc()

        async def events() -> AsyncIterator[str]:
            sequence = 0
            yield _encode_sse(
                SSEPayload(event=SSEEventType.START, request_id=request_id, sequence=sequence)
            )
            iterator = service.stream(body.query, limit=body.limit).__aiter__()
            try:
                while True:
                    try:
                        raw = await asyncio.wait_for(iterator.__anext__(), timeout=15)
                    except TimeoutError:
                        sequence += 1
                        yield _encode_sse(
                            SSEPayload(
                                event=SSEEventType.HEARTBEAT,
                                request_id=request_id,
                                sequence=sequence,
                            )
                        )
                        continue
                    except StopAsyncIteration:
                        break
                    sequence += 1
                    data = json.loads(raw)
                    event = SSEEventType(data.pop("event"))
                    yield _encode_sse(
                        SSEPayload(
                            event=event,
                            request_id=request_id,
                            sequence=sequence,
                            data=data,
                        )
                    )
            except asyncio.CancelledError:
                await cast(AsyncGenerator[str, None], iterator).aclose()
                raise

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/agentic", response_model=AskResponse)
    async def agentic(body: AgenticRequest, service: AgentDependency) -> AskResponse:
        return await ask(body, service)

    @router.post("/feedback", response_model=FeedbackResponse)
    async def feedback(body: FeedbackRequest, telemetry: TelemetryDependency) -> FeedbackResponse:
        telemetry.score(body.trace_id, name="user_feedback", value=body.score, comment=body.comment)
        return FeedbackResponse()

    @router.get("/supervisor")
    async def supervisor() -> dict[str, str]:
        return {"status": "available"}

    @router.get("/admin")
    async def admin() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/admin/cache/status")
    async def cache_status(service: AgentDependency) -> dict[str, bool]:
        return {"configured": service.cache is not None}

    @router.get("/admin/telemetry/status")
    async def telemetry_status(telemetry: TelemetryDependency) -> dict[str, str]:
        del telemetry
        return {"status": "configured"}

    app.include_router(router, prefix="/api/v1")
    app.include_router(create_orchestration_router(prefect_client), prefix="/api/v1")
    aliases = APIRouter(include_in_schema=False)
    aliases.add_api_route("/v1/health", health, methods=["GET"])
    aliases.add_api_route("/v1/ask", ask, methods=["POST"])
    aliases.add_api_route("/v1/ask/stream", ask_stream, methods=["POST"])
    aliases.add_api_route("/health", health, methods=["GET"])
    app.include_router(aliases)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
