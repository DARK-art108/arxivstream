"""AWS Bedrock Converse adapter with optional guardrails."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from arxivstream.agents.models import GenerationChunk, GenerationRequest, GenerationResult


class BedrockConverseLLM:
    provider_name = "bedrock"

    def __init__(
        self,
        client: Any,
        *,
        model_id: str,
        guardrail_id: str | None = None,
        guardrail_version: str = "DRAFT",
        fail_closed: bool = True,
    ) -> None:
        self.client = client
        self.model_id = model_id
        self.guardrail_id = guardrail_id
        self.guardrail_version = guardrail_version
        self.fail_closed = fail_closed

    def _arguments(self, request: GenerationRequest) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "modelId": request.model or self.model_id,
            "messages": [{"role": "user", "content": [{"text": request.prompt}]}],
            "inferenceConfig": {
                "maxTokens": request.max_tokens,
                "temperature": request.temperature,
            },
        }
        if request.system:
            arguments["system"] = [{"text": request.system}]
        if self.guardrail_id:
            arguments["guardrailConfig"] = {
                "guardrailIdentifier": self.guardrail_id,
                "guardrailVersion": self.guardrail_version,
                "trace": "enabled",
            }
        return arguments

    def _check_guardrail(self, response: dict[str, Any]) -> None:
        action = response.get("stopReason")
        if action == "guardrail_intervened" and self.fail_closed:
            raise PermissionError("Bedrock guardrail blocked the response")

    async def _apply_guardrail(self, text: str, *, source: str) -> None:
        if not self.guardrail_id:
            return
        response = await self.client.apply_guardrail(
            guardrailIdentifier=self.guardrail_id,
            guardrailVersion=self.guardrail_version,
            source=source,
            content=[{"text": {"text": text}}],
        )
        if response.get("action") == "GUARDRAIL_INTERVENED" and self.fail_closed:
            raise PermissionError("Bedrock guardrail blocked the content")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        await self._apply_guardrail(request.prompt, source="INPUT")
        response = await self.client.converse(**self._arguments(request))
        self._check_guardrail(response)
        content = response.get("output", {}).get("message", {}).get("content", [])
        text = "".join(part.get("text", "") for part in content)
        await self._apply_guardrail(text, source="OUTPUT")
        usage = response.get("usage", {})
        return GenerationResult(
            text=text,
            model=request.model or self.model_id,
            provider="bedrock",
            input_tokens=usage.get("inputTokens"),
            output_tokens=usage.get("outputTokens"),
            metadata={"stop_reason": response.get("stopReason")},
        )

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        await self._apply_guardrail(request.prompt, source="INPUT")
        response = await self.client.converse_stream(**self._arguments(request))
        output = ""
        async for event in response["stream"]:
            if delta := event.get("contentBlockDelta"):
                text = delta.get("delta", {}).get("text", "")
                output += text
                yield GenerationChunk(text=text)
            elif stopped := event.get("messageStop"):
                reason = stopped.get("stopReason")
                if reason == "guardrail_intervened" and self.fail_closed:
                    raise PermissionError("Bedrock guardrail blocked the response")
                await self._apply_guardrail(output, source="OUTPUT")
                yield GenerationChunk(text="", done=True, finish_reason=reason)

    async def close(self) -> None:
        close = getattr(self.client, "close", None)
        if close is not None:
            result = close()
            if hasattr(result, "__await__"):
                await result
