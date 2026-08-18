"""Exact-match Redis cache with stable, control-complete keys."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from redis.asyncio import Redis


def cache_key(
    namespace: str,
    query: str,
    controls: Mapping[str, Any],
    *,
    version: str = "v1",
) -> str:
    payload = json.dumps(
        {"query": query.strip(), "controls": controls},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return f"{namespace}:{version}:{hashlib.sha256(payload.encode()).hexdigest()}"


class RedisCache:
    def __init__(
        self,
        client: Redis[bytes],
        *,
        prefix: str = "arxivstream",
        version: str = "v1",
    ) -> None:
        self.client = client
        self.prefix = prefix
        self.version = version

    def key(self, query: str, controls: Mapping[str, Any]) -> str:
        return cache_key(self.prefix, query, controls, version=self.version)

    async def get(self, key: str) -> bytes | None:
        return await self.client.get(key)

    async def set(self, key: str, value: bytes, *, ttl_seconds: int) -> None:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        await self.client.set(key, value, ex=ttl_seconds)

    async def delete(self, key: str) -> None:
        await self.client.delete(key)

    async def invalidate(self, *, version: str | None = None) -> int:
        target_version = version or self.version
        keys = [key async for key in self.client.scan_iter(f"{self.prefix}:{target_version}:*")]
        if not keys:
            return 0
        return int(await self.client.delete(*keys))

    async def close(self) -> None:
        await self.client.close()
