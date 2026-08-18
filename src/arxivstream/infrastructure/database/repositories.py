"""Transactional repositories and stable identifiers."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from arxivstream.agents.models import Citation as AgentCitation
from arxivstream.agents.models import RiskLevel

from .models import (
    Chunk,
    Citation,
    Conversation,
    ConversationMessage,
    Document,
    Feedback,
    IndexProjection,
    IngestionRun,
    JsonValue,
    OutboxEvent,
    PIIFinding,
    ProjectionBackend,
    ProjectionState,
    SourceObject,
    VisualAsset,
)

ID_NAMESPACE = uuid.UUID("f83a9d6c-46a8-4af2-b986-38f4aa813381")


def content_hash(data: bytes | str) -> str:
    value = data.encode() if isinstance(data, str) else data
    return hashlib.sha256(value).hexdigest()


def stable_id(kind: str, *parts: object) -> str:
    canonical = json.dumps([kind, *parts], separators=(",", ":"), ensure_ascii=False)
    return uuid.uuid5(ID_NAMESPACE, canonical).hex


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def _id(thread_id: str) -> uuid.UUID:
        return uuid.uuid5(ID_NAMESPACE, f"conversation:{thread_id}")

    async def start(self, thread_id: str, *, user_id: str | None, risk: RiskLevel) -> None:
        conversation_id = self._id(thread_id)
        if await self.session.get(Conversation, conversation_id) is None:
            self.session.add(
                Conversation(
                    id=conversation_id,
                    user_id=user_id,
                    access_scope=risk.value,
                    metadata_={"thread_id": thread_id},
                )
            )
            await self.session.flush()

    async def record_turn(
        self,
        *,
        thread_id: str,
        message_id: str,
        query: str,
        answer: str,
        evidence: Sequence[AgentCitation],
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        cost_usd: float | None,
        metadata: Mapping[str, object],
    ) -> None:
        conversation_id = self._id(thread_id)
        self.session.add(
            ConversationMessage(
                id=uuid.uuid4(),
                conversation_id=conversation_id,
                message_id=message_id,
                query=query,
                answer=answer,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd_micros=None if cost_usd is None else round(cost_usd * 1_000_000),
                metadata_=cast(dict[str, JsonValue], dict(metadata)),
            )
        )
        for rank, item in enumerate(evidence):
            self.session.add(
                Citation(
                    id=uuid.uuid4(),
                    conversation_id=conversation_id,
                    message_id=message_id,
                    chunk_stable_id=item.chunk_id,
                    document_stable_id=item.document_id,
                    quote=item.quote,
                    page_number=item.page,
                    rank=rank,
                )
            )
        await self.session.flush()

    async def recent_messages(self, thread_id: str, *, limit: int) -> Sequence[str]:
        rows = list(
            await self.session.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == self._id(thread_id))
                .order_by(ConversationMessage.created_at.desc())
                .limit(limit)
            )
        )
        return [f"User: {row.query}\nAssistant: {row.answer}" for row in reversed(rows)]

    async def record_feedback(
        self,
        *,
        thread_id: str,
        message_id: str,
        user_id: str,
        score: int,
        comment: str | None = None,
    ) -> None:
        if score < -1 or score > 1:
            raise ValueError("score must be between -1 and 1")
        self.session.add(
            Feedback(
                id=uuid.uuid4(),
                conversation_id=self._id(thread_id),
                message_id=message_id,
                user_id=user_id,
                score=score,
                comment=comment,
            )
        )
        await self.session.flush()


class IngestionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_run(self, idempotency_key: str) -> IngestionRun | None:
        return cast(
            IngestionRun | None,
            await self.session.scalar(
                select(IngestionRun).where(IngestionRun.idempotency_key == idempotency_key)
            ),
        )

    async def start_run(self, idempotency_key: str, source_uri: str) -> IngestionRun:
        existing = await self.get_run(idempotency_key)
        if existing is not None:
            return existing
        run = IngestionRun(
            id=uuid.uuid4(),
            idempotency_key=idempotency_key,
            source_uri=source_uri,
            status="running",
        )
        self.session.add(run)
        await self.session.flush()
        return run

    async def upsert_source(
        self,
        *,
        source_uri: str,
        version: str,
        hash_: str,
        media_type: str,
        size_bytes: int,
        storage_key: str,
        metadata: dict[str, JsonValue] | None = None,
    ) -> SourceObject:
        existing = await self.session.scalar(
            select(SourceObject).where(
                SourceObject.source_uri == source_uri,
                SourceObject.version == version,
            )
        )
        if existing is not None:
            return existing
        source = SourceObject(
            id=uuid.uuid4(),
            source_uri=source_uri,
            version=version,
            content_hash=hash_,
            media_type=media_type,
            size_bytes=size_bytes,
            storage_key=storage_key,
            metadata_=metadata or {},
        )
        self.session.add(source)
        await self.session.flush()
        return source

    async def finish_run(
        self,
        run: IngestionRun,
        *,
        status: str,
        summary: dict[str, JsonValue],
        error: str | None = None,
    ) -> None:
        run.status = status
        run.summary = summary
        run.error = error
        run.completed_at = datetime.now(UTC)
        await self.session.flush()

    async def replace_document(
        self,
        *,
        source_object_id: uuid.UUID,
        document_stable_id: str,
        version: str,
        hash_: str,
        title: str,
        chunks: Iterable[dict[str, JsonValue]],
        metadata: dict[str, JsonValue] | None = None,
    ) -> Document:
        await self.session.execute(
            update(Document)
            .where(
                Document.stable_id == document_stable_id,
                Document.is_current.is_(True),
            )
            .values(is_current=False)
        )
        document = Document(
            id=uuid.uuid4(),
            stable_id=document_stable_id,
            version=version,
            source_object_id=source_object_id,
            content_hash=hash_,
            title=title,
            status="processed",
            metadata_=metadata or {},
        )
        self.session.add(document)
        for ordinal, item in enumerate(chunks):
            text = str(item["text"])
            chunk = Chunk(
                id=uuid.uuid4(),
                stable_id=stable_id("chunk", document_stable_id, ordinal),
                document=document,
                ordinal=ordinal,
                content_hash=content_hash(text),
                text=text,
                modality=str(item.get("modality", "text")),
                page_number=cast(int | None, item.get("page_number")),
                section=cast(str | None, item.get("section")),
                metadata_=cast(dict[str, JsonValue], item.get("metadata", {})),
            )
            self.session.add(chunk)
        await self.session.flush()
        await self.add_outbox(
            "document",
            document_stable_id,
            "document.replaced",
            {"document_id": str(document.id), "version": version},
        )
        return document

    async def add_findings(self, chunk: Chunk, findings: Iterable[dict[str, JsonValue]]) -> None:
        for finding in findings:
            self.session.add(
                PIIFinding(
                    id=uuid.uuid4(),
                    chunk_id=chunk.id,
                    label=str(finding["label"]),
                    start=cast(int, finding["start"]),
                    end=cast(int, finding["end"]),
                    confidence=int(cast(float, finding["score"]) * 10_000),
                    value_hash=str(finding["value_hash"]),
                )
            )
        await self.session.flush()

    async def add_visual(
        self,
        chunk: Chunk,
        *,
        kind: str,
        storage_key: str,
        hash_: str,
        width: int | None = None,
        height: int | None = None,
    ) -> VisualAsset:
        asset = VisualAsset(
            id=uuid.uuid4(),
            chunk_id=chunk.id,
            kind=kind,
            storage_key=storage_key,
            content_hash=hash_,
            width=width,
            height=height,
        )
        self.session.add(asset)
        await self.session.flush()
        return asset

    async def add_outbox(
        self,
        aggregate_type: str,
        aggregate_id: str,
        event_type: str,
        payload: dict[str, JsonValue],
    ) -> OutboxEvent:
        event = OutboxEvent(
            id=uuid.uuid4(),
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=payload,
        )
        self.session.add(event)
        await self.session.flush()
        return event


class ProjectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def stage_generation(
        self,
        document: Document,
        backend: ProjectionBackend,
        generation: int,
    ) -> list[IndexProjection]:
        rows: list[IndexProjection] = []
        for chunk in document.chunks:
            row = IndexProjection(
                id=uuid.uuid4(),
                chunk_id=chunk.id,
                chunk_stable_id=chunk.stable_id,
                document_stable_id=document.stable_id,
                backend=backend,
                external_id=stable_id(
                    "projection", backend.value, chunk.stable_id, chunk.content_hash
                ),
                generation=generation,
                content_hash=chunk.content_hash,
                state=ProjectionState.PENDING,
            )
            self.session.add(row)
            rows.append(row)
        await self.session.flush()
        return rows

    async def activate_generation(
        self,
        document_stable_id: str,
        backend: ProjectionBackend,
        generation: int,
    ) -> list[str]:
        stale_ids = list(
            await self.session.scalars(
                select(IndexProjection.external_id).where(
                    IndexProjection.document_stable_id == document_stable_id,
                    IndexProjection.backend == backend,
                    IndexProjection.is_active.is_(True),
                    IndexProjection.generation != generation,
                )
            )
        )
        await self.session.execute(
            update(IndexProjection)
            .where(
                IndexProjection.document_stable_id == document_stable_id,
                IndexProjection.backend == backend,
                IndexProjection.generation != generation,
                IndexProjection.is_active.is_(True),
            )
            .values(is_active=False, state=ProjectionState.DELETING)
        )
        await self.session.execute(
            update(IndexProjection)
            .where(
                IndexProjection.document_stable_id == document_stable_id,
                IndexProjection.backend == backend,
                IndexProjection.generation == generation,
            )
            .values(
                is_active=True,
                state=ProjectionState.INDEXED,
                indexed_at=datetime.now(UTC),
            )
        )
        await self.add_projection_event(document_stable_id, backend, stale_ids)
        return stale_ids

    async def add_projection_event(
        self,
        document_stable_id: str,
        backend: ProjectionBackend,
        stale_ids: list[str],
    ) -> None:
        self.session.add(
            OutboxEvent(
                id=uuid.uuid4(),
                aggregate_type="index_projection",
                aggregate_id=document_stable_id,
                event_type="projection.activated",
                payload={"backend": backend.value, "delete_external_ids": stale_ids},
            )
        )
        await self.session.flush()
