"""Standalone Gradio launcher."""

from __future__ import annotations

import asyncio
import os

from arxivstream.agents.service import AgentService
from arxivstream.bootstrap.runtime import build_runtime
from arxivstream.interfaces.gradio import create_blocks


def main() -> None:
    runtime = asyncio.run(build_runtime())
    try:
        create_blocks(runtime.resolve(AgentService)).launch(
            server_name=os.getenv("HOST", "127.0.0.1"),
            server_port=int(os.getenv("PORT", "7860")),
        )
    finally:
        asyncio.run(runtime.close())


if __name__ == "__main__":
    main()
