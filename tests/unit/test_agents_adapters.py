"""Offline provider adapter tests."""

from __future__ import annotations

from typing import Any

import pytest

from arxivstream.agents.models import GenerationRequest
from arxivstream.infrastructure.llm.bedrock import BedrockConverseLLM
from arxivstream.infrastructure.llm.openai import OpenAIResponsesLLM


class Responses:
    async def create(self, **arguments: Any) -> Any:
        if arguments.get("stream"):

            async def events() -> Any:
                yield type("Event", (), {"type": "response.output_text.delta", "delta": "ok"})()
                yield type("Event", (), {"type": "response.completed"})()

            return events()
        return type(
            "Response",
            (),
            {"output_text": "ok", "model": "fake", "id": "r1", "usage": None},
        )()


class OpenAIClient:
    responses = Responses()

    async def close(self) -> None:
        return None


class BedrockClient:
    async def converse(self, **arguments: Any) -> dict[str, Any]:
        del arguments
        return {
            "output": {"message": {"content": [{"text": "ok"}]}},
            "usage": {"inputTokens": 1, "outputTokens": 1},
            "stopReason": "end_turn",
        }

    async def converse_stream(self, **arguments: Any) -> dict[str, Any]:
        del arguments

        async def events() -> Any:
            yield {"contentBlockDelta": {"delta": {"text": "ok"}}}
            yield {"messageStop": {"stopReason": "end_turn"}}

        return {"stream": events()}


@pytest.mark.asyncio
async def test_openai_responses_generate_and_stream() -> None:
    llm = OpenAIResponsesLLM(client=OpenAIClient())
    assert (await llm.generate(GenerationRequest(prompt="question"))).text == "ok"
    chunks = [chunk async for chunk in llm.stream(GenerationRequest(prompt="question"))]
    assert "".join(chunk.text for chunk in chunks) == "ok"
    assert chunks[-1].done


@pytest.mark.asyncio
async def test_bedrock_converse_generate_and_stream() -> None:
    llm = BedrockConverseLLM(BedrockClient(), model_id="fake")
    assert (await llm.generate(GenerationRequest(prompt="question"))).text == "ok"
    chunks = [chunk async for chunk in llm.stream(GenerationRequest(prompt="question"))]
    assert chunks[-1].done
