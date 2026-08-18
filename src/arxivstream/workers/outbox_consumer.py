"""Retrying transactional-outbox consumer with DLQ operations."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from arxivstream.infrastructure.database.models import JsonValue, OutboxEvent

EventHandler = Callable[[OutboxEvent], Awaitable[None]]


class OutboxConsumer:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        handlers: dict[str, EventHandler],
        *,
        batch_size: int = 50,
        max_attempts: int = 8,
    ) -> None:
        self._sessions = sessions
        self._handlers = handlers
        self.batch_size = batch_size
        self.max_attempts = max_attempts

    async def list_pending(self, *, limit: int | None = None) -> list[OutboxEvent]:
        now = datetime.now(UTC)
        async with self._sessions() as session:
            return list(
                await session.scalars(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.published_at.is_(None),
                        OutboxEvent.dead_lettered_at.is_(None),
                        or_(
                            OutboxEvent.next_attempt_at.is_(None),
                            OutboxEvent.next_attempt_at <= now,
                        ),
                    )
                    .order_by(OutboxEvent.created_at)
                    .limit(limit or self.batch_size)
                )
            )

    async def process_batch(self) -> int:
        event_ids = [event.id for event in await self.list_pending()]
        processed = 0
        for event_id in event_ids:
            async with self._sessions() as session, session.begin():
                event = await session.get(OutboxEvent, event_id, with_for_update=True)
                if (
                    event is None
                    or event.published_at is not None
                    or event.dead_lettered_at is not None
                ):
                    continue
                try:
                    handler = self._handlers[event.event_type]
                    await handler(event)
                except Exception as error:
                    event.attempts += 1
                    event.last_error = f"{type(error).__name__}: {error}"[:4000]
                    if event.attempts >= self.max_attempts:
                        event.dead_lettered_at = datetime.now(UTC)
                    else:
                        event.next_attempt_at = datetime.now(UTC) + timedelta(
                            seconds=min(2**event.attempts, 3600)
                        )
                else:
                    event.published_at = datetime.now(UTC)
                    event.last_error = None
                    processed += 1
        return processed

    async def flush(self) -> int:
        total = 0
        while pending := await self.list_pending():
            count = await self.process_batch()
            total += count
            if count == 0 and pending:
                break
        return total

    async def list_dlq(self, *, limit: int = 100) -> list[OutboxEvent]:
        async with self._sessions() as session:
            return list(
                await session.scalars(
                    select(OutboxEvent)
                    .where(OutboxEvent.dead_lettered_at.is_not(None))
                    .order_by(OutboxEvent.dead_lettered_at.desc())
                    .limit(limit)
                )
            )

    async def replay_dlq(self, event_ids: list[str] | None = None) -> int:
        events = await self.list_dlq(limit=10_000)
        selected = set(event_ids or ())
        count = 0
        async with self._sessions() as session, session.begin():
            for detached in events:
                if selected and str(detached.id) not in selected:
                    continue
                event = await session.get(OutboxEvent, detached.id, with_for_update=True)
                if event is not None:
                    event.attempts = 0
                    event.last_error = None
                    event.next_attempt_at = None
                    event.dead_lettered_at = None
                    count += 1
        return count

    async def enqueue_reindex(self, document_ids: list[str], *, generation: int) -> int:
        async with self._sessions() as session, session.begin():
            for document_id in document_ids:
                session.add(
                    OutboxEvent(
                        aggregate_type="document",
                        aggregate_id=document_id,
                        event_type="document.reindex",
                        payload={
                            "document_id": document_id,
                            "generation": generation,
                        },
                    )
                )
        return len(document_ids)

    async def run(self, *, poll_seconds: float = 1.0) -> None:
        while True:
            await self.process_batch()
            await asyncio.sleep(poll_seconds)


def event_payload(event: OutboxEvent) -> dict[str, JsonValue]:
    return event.payload
