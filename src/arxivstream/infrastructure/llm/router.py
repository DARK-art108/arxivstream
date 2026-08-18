"""Policy-based LLM provider routing."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import assert_never

from arxivstream.agents.models import (
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    RiskLevel,
)
from arxivstream.agents.protocols import LLM


class RoutedLLM:
    def __init__(self, public: LLM, restricted: LLM) -> None:
        self.public = public
        self.restricted = restricted

    def _provider(self, request: GenerationRequest) -> LLM:
        if request.risk is RiskLevel.PUBLIC:
            if getattr(self.public, "provider_name", None) not in {None, "openai"}:
                raise RuntimeError("public requests require an OpenAI provider")
            return self.public
        if request.risk is RiskLevel.RESTRICTED:
            if getattr(self.restricted, "provider_name", None) not in {None, "bedrock"}:
                raise RuntimeError("restricted requests require a Bedrock provider")
            return self.restricted
        return assert_never(request.risk)  # type: ignore[unreachable]

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await self._provider(request).generate(request)

    def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        return self._provider(request).stream(request)

    async def close(self) -> None:
        await self.public.close()
        if self.restricted is not self.public:
            await self.restricted.close()
