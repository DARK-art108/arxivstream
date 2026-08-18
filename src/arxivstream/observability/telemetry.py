"""Concrete process-wide tracing, scoring, and metrics composition."""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import Any

import logfire
from langfuse import Langfuse
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Histogram

REQUESTS = Counter(
    "arxivstream_http_requests_total",
    "HTTP requests handled",
    ("method", "route", "status"),
)
REQUEST_LATENCY = Histogram(
    "arxivstream_http_request_duration_seconds",
    "HTTP request latency",
    ("method", "route"),
)
SSE_CONNECTIONS = Counter(
    "arxivstream_sse_connections_total",
    "SSE connections opened",
    ("endpoint",),
)


class Telemetry:
    def __init__(
        self,
        langfuse: Langfuse | None = None,
        provider: TracerProvider | None = None,
    ) -> None:
        self.langfuse = langfuse
        self.provider = provider

    def span(self, name: str, **attributes: Any) -> AbstractContextManager[Any]:
        if self.langfuse is None:
            return nullcontext()
        return self.langfuse.start_as_current_observation(
            name=name,
            as_type="span",
            metadata=attributes,
        )

    def score(self, trace_id: str, *, name: str, value: float, comment: str | None = None) -> None:
        if self.langfuse is not None:
            self.langfuse.create_score(
                trace_id=trace_id,
                name=name,
                value=value,
                comment=comment,
            )

    async def close(self) -> None:
        if self.langfuse is not None:
            self.langfuse.flush()
        if self.provider is not None:
            self.provider.shutdown()


def configure_observability(
    app: Any | None = None,
    *,
    service_name: str = "arxivstream",
    otlp_endpoint: str | None = None,
    enable_logfire: bool = True,
) -> Telemetry:
    provider: TracerProvider | None = None
    current_provider = trace.get_tracer_provider()
    if isinstance(current_provider, TracerProvider):
        provider = current_provider
    else:
        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        trace.set_tracer_provider(provider)

    if enable_logfire:
        logfire.configure(
            service_name=service_name,
            send_to_logfire="if-token-present",
            console=False,
        )
        if app is not None:
            logfire.instrument_fastapi(app)
        logfire.instrument_httpx()
        logfire.instrument_redis()
        logfire.instrument_sqlalchemy()
    del otlp_endpoint

    try:
        langfuse = Langfuse()
        return Telemetry(langfuse, provider)
    except RuntimeError:
        return Telemetry(provider=provider)
