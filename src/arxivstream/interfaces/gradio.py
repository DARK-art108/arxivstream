"""Gradio 6 UI and FastAPI mounting."""

from __future__ import annotations

from typing import cast

import gradio as gr
from fastapi import FastAPI

from arxivstream.agents.service import AgentService


def create_blocks(service: AgentService) -> gr.Blocks:
    async def answer(query: str) -> str:
        result = await service.ask(query)
        sources = "\n".join(
            f"- [{item.title or item.document_id}]({item.source_uri})"
            for item in result.citations
            if item.source_uri
        )
        return f"{result.answer}\n\n### Sources\n{sources}" if sources else result.answer

    with gr.Blocks(title="arxivstream") as blocks:
        gr.Markdown("# ResearchOps Intelligence Hub")
        query = gr.Textbox(label="Research question")
        output = gr.Markdown()
        gr.Button("Ask", variant="primary").click(answer, inputs=query, outputs=output)
    return cast(gr.Blocks, blocks)


def mount_gradio(app: FastAPI, service: AgentService, *, path: str = "/ui") -> FastAPI:
    return cast(FastAPI, gr.mount_gradio_app(app, create_blocks(service), path=path))
