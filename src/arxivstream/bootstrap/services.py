"""Compatibility service factory backed by the owned runtime."""

from __future__ import annotations

from typing import Any, cast

from arxivstream.agents.service import AgentService
from arxivstream.bootstrap.runtime import build_runtime
from arxivstream.config import Settings


async def create_agent_service(settings: Settings | None = None) -> AgentService:
    """Build a service and retain its runtime owner for legacy callers."""
    runtime = await build_runtime(settings)
    service = runtime.resolve(AgentService)
    cast(Any, service)._runtime_container = runtime
    return service
