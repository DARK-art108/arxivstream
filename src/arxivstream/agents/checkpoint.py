"""Postgres-compatible LangGraph checkpoint composition."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class CheckpointerProvider:
    """Lazily construct a saver without coupling agents to a database package."""

    def __init__(self, factory: Callable[[], Any]) -> None:
        self._factory = factory
        self._instance: Any | None = None

    def create(self) -> Any:
        if self._instance is None:
            self._instance = self._factory()
        return self._instance


def checkpoint_config(thread_id: str) -> dict[str, dict[str, str]]:
    if not thread_id.strip():
        raise ValueError("thread_id must not be blank")
    return {"configurable": {"thread_id": thread_id}}
