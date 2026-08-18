"""Request correlation, structured logging, and HTTP metrics middleware."""

from __future__ import annotations

import time
import uuid

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from .telemetry import REQUEST_LATENCY, REQUESTS

CORRELATION_HEADER = "X-Correlation-ID"
logger = structlog.get_logger(__name__)


class CorrelationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        correlation_id = request.headers.get(CORRELATION_HEADER) or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(correlation_id=correlation_id)
        started = time.perf_counter()
        status = 500
        route = request.url.path
        try:
            response = await call_next(request)
            status = response.status_code
            matched_route = request.scope.get("route")
            route = getattr(matched_route, "path", route)
            response.headers[CORRELATION_HEADER] = correlation_id
            return response
        finally:
            elapsed = time.perf_counter() - started
            REQUESTS.labels(request.method, route, str(status)).inc()
            REQUEST_LATENCY.labels(request.method, route).observe(elapsed)
            logger.info(
                "http_request",
                method=request.method,
                route=route,
                status=status,
                duration_seconds=elapsed,
            )
            structlog.contextvars.clear_contextvars()
