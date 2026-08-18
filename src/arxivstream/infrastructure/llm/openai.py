"""OpenAI Responses API adapter."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from arxivstream.agents.models import GenerationChunk, GenerationRequest, GenerationResult


class OpenAIResponsesLLM:
    provider_name = "openai"

    def __init__(
        self,
        *,
        model: str = "gpt-4.1-mini",
        api_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.model = model
        self.client = client or AsyncOpenAI(api_key=api_key)
        self._owns_client = client is None

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        model = request.model or self.model
        response = await self.client.responses.create(
            model=model,
            input=request.prompt,
            instructions=request.system,
            max_output_tokens=request.max_tokens,
            temperature=request.temperature,
            store=False,
        )
        usage = getattr(response, "usage", None)
        return GenerationResult(
            text=response.output_text,
            model=getattr(response, "model", model),
            provider="openai",
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            metadata={"response_id": getattr(response, "id", None)},
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        stream = await self.client.responses.create(
            model=request.model or self.model,
            input=request.prompt,
            instructions=request.system,
            max_output_tokens=request.max_tokens,
            temperature=request.temperature,
            store=False,
            stream=True,
        )
        async for event in stream:
            event_type = getattr(event, "type", "")
            if event_type == "response.output_text.delta":
                yield GenerationChunk(text=str(getattr(event, "delta", "")))
            elif event_type == "response.completed":
                yield GenerationChunk(text="", done=True, finish_reason="stop")
            elif event_type in {"response.failed", "error"}:
                error = getattr(event, "error", None)
                raise RuntimeError(f"OpenAI stream failed: {error}")

    async def close(self) -> None:
        if self._owns_client:
            await self.client.close()
