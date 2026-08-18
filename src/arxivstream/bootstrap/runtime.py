"""Production application composition and lifecycle ownership."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aioboto3  # type: ignore[import-untyped]
import httpx
from pydantic import SecretStr
from redis.asyncio import Redis

from arxivstream.agents.service import AgentService
from arxivstream.bootstrap.container import Container
from arxivstream.config import Settings, get_settings
from arxivstream.infrastructure.cache.redis import RedisCache
from arxivstream.infrastructure.database.session import Database
from arxivstream.infrastructure.llm.bedrock import BedrockConverseLLM
from arxivstream.infrastructure.llm.openai import OpenAIResponsesLLM
from arxivstream.infrastructure.llm.router import RoutedLLM
from arxivstream.infrastructure.opensearch.store import OpenSearchHybridStore, opensearch_hosts
from arxivstream.infrastructure.qdrant.store import QdrantHybridStore
from arxivstream.infrastructure.storage.s3 import S3Storage
from arxivstream.observability.telemetry import Telemetry, configure_observability
from arxivstream.retrieval.embeddings import (
    FastEmbedSpladeEmbedder,
    JinaV3CloudEmbedder,
    JinaV5MultimodalEmbedder,
)
from arxivstream.retrieval.federated import FederatedRetriever


class RuntimeConfigurationError(RuntimeError):
    """A required production runtime contract is not configured."""


async def build_runtime(
    settings: Settings | None = None,
    *,
    ensure_indexes: bool = True,
    warm_models: bool = True,
) -> Container:
    """Construct and validate all process-scoped application resources."""
    resolved = settings or get_settings()
    container = Container(settings=resolved)
    try:
        database = container.register(
            Database,
            Database(
                resolved.database.url,
                pool_size=resolved.database.pool_size,
                pool_timeout=resolved.database.pool_timeout_seconds,
            ),
        )
        container.add_async_shutdown_callback(database.close)

        redis_client: Redis[bytes] = Redis.from_url(resolved.redis.url)
        cache = container.register(RedisCache, RedisCache(redis_client))

        http_client = container.register(httpx.AsyncClient, httpx.AsyncClient(timeout=30.0))
        container.add_async_shutdown_callback(http_client.aclose)
        container.register(
            S3Storage,
            S3Storage(
                resolved.storage.bucket,
                endpoint_url=(
                    str(resolved.storage.endpoint_url)
                    if resolved.storage.endpoint_url is not None
                    else None
                ),
                region_name=resolved.storage.region,
            ),
        )

        jina_key = _secret(resolved.models.jina_api_key)
        if not jina_key:
            raise RuntimeConfigurationError("ARXIVSTREAM_MODELS__JINA_API_KEY is required")
        qdrant_embedder = JinaV5MultimodalEmbedder(resolved.models.jina_v5_model)
        opensearch_embedder = JinaV3CloudEmbedder(
            jina_key,
            model=resolved.models.jina_v3_model,
            client=http_client,
        )
        _validate_dimensions(resolved, qdrant_embedder, opensearch_embedder)

        qdrant = QdrantHybridStore(
            qdrant_embedder,
            FastEmbedSpladeEmbedder(),
            url=str(resolved.qdrant.url),
        )
        auth = None
        if resolved.opensearch.username is not None:
            password = _secret(resolved.opensearch.password)
            if password is None:
                raise RuntimeConfigurationError("OpenSearch username requires a password")
            auth = (resolved.opensearch.username, password)
        opensearch = OpenSearchHybridStore(
            opensearch_embedder,
            index_name=resolved.opensearch.index_name,
            pipeline_name=resolved.opensearch.pipeline_name,
            hosts=opensearch_hosts(str(resolved.opensearch.url)),
            http_auth=auth,
        )
        if warm_models:
            await qdrant_embedder.warm()
        if ensure_indexes:
            await qdrant.ensure_index()
            await opensearch.ensure_index(minimum_version=resolved.opensearch.minimum_version)

        llm = await _build_llm(resolved)
        service = container.register(
            AgentService,
            AgentService(
                FederatedRetriever([qdrant, opensearch]),
                llm,
                cache=cache,
            ),
        )
        container.add_async_shutdown_callback(service.close)
        telemetry = container.register(
            Telemetry,
            configure_observability(
                otlp_endpoint=(
                    str(resolved.telemetry.otlp_endpoint)
                    if resolved.telemetry.otlp_endpoint is not None
                    else None
                )
            ),
        )
        container.add_async_shutdown_callback(telemetry.close)
        return container
    except BaseException:
        await container.close()
        raise


async def _build_llm(settings: Settings) -> RoutedLLM:
    public = OpenAIResponsesLLM(
        model=settings.models.openai_model,
        api_key=_secret(settings.openai_api_key),
    )
    session = aioboto3.Session(region_name=settings.aws.region)
    bedrock_context = session.client("bedrock-runtime")
    bedrock_client = await bedrock_context.__aenter__()
    restricted = BedrockConverseLLM(
        bedrock_client,
        model_id=settings.models.bedrock_model_id,
        guardrail_id=settings.models.bedrock_guardrail_id,
        guardrail_version=settings.models.bedrock_guardrail_version,
    )
    return RoutedLLM(public, restricted)


def _secret(value: SecretStr | None) -> str | None:
    if value is None:
        return None
    return value.get_secret_value()


def _validate_dimensions(
    settings: Settings,
    qdrant: JinaV5MultimodalEmbedder,
    opensearch: JinaV3CloudEmbedder,
) -> None:
    contracts = (
        ("Qdrant/Jina v5", qdrant.dimension, settings.models.jina_v5_dimension),
        ("OpenSearch/Jina v3", opensearch.dimension, settings.models.jina_v3_dimension),
    )
    for name, actual, configured in contracts:
        if actual != configured:
            raise RuntimeConfigurationError(
                f"{name} dimension contract mismatch: model={actual}, configured={configured}"
            )


@asynccontextmanager
async def runtime_lifecycle(settings: Settings | None = None) -> AsyncIterator[Container]:
    """Yield a validated runtime and always close it in reverse order."""
    container = await build_runtime(settings)
    try:
        yield container
    finally:
        await container.close()
