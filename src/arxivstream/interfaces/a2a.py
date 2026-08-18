"""Pinned A2A SDK executor with streaming and cancellation."""

from __future__ import annotations

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.apps.jsonrpc.starlette_app import A2AStarletteApplication
from a2a.server.events import EventQueue
from a2a.server.request_handlers.default_request_handler import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentSkill, Part, TextPart
from starlette.applications import Starlette

from arxivstream.agents.service import AgentService


class ArxivStreamExecutor(AgentExecutor):
    def __init__(self, service: AgentService) -> None:
        self.service = service

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = _updater(context, event_queue)
        await updater.start_work()
        result = await self.service.ask(context.get_user_input())
        await updater.add_artifact(
            [Part(root=TextPart(text=result.answer))],
            name="answer",
            metadata={"citations": [item.chunk_id for item in result.citations]},
            last_chunk=True,
        )
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = _updater(context, event_queue)
        await updater.cancel()


def _updater(context: RequestContext, event_queue: EventQueue) -> TaskUpdater:
    if context.task_id is None or context.context_id is None:
        raise ValueError("A2A request context must include task and context IDs")
    return TaskUpdater(event_queue, context.task_id, context.context_id)


def create_a2a_app(service: AgentService, *, url: str = "/a2a") -> Starlette:
    card = AgentCard(
        name="arxivstream",
        description="Grounded research intelligence agent",
        url=url,
        version="0.1.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=True),
        skills=[
            AgentSkill(
                id="research",
                name="Research question answering",
                description="Answer questions with citations from indexed research.",
                tags=["research", "citations"],
            )
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=ArxivStreamExecutor(service),
        task_store=InMemoryTaskStore(),
    )
    return A2AStarletteApplication(agent_card=card, http_handler=handler).build()
