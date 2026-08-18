"""Cache key and Redis adapter tests."""

from __future__ import annotations

import pytest

from arxivstream.infrastructure.cache.redis import RedisCache, cache_key


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}

    async def get(self, key: str) -> bytes | None:
        return self.values.get(key)

    async def set(self, key: str, value: bytes, *, ex: int) -> None:
        del ex
        self.values[key] = value

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)

    async def close(self) -> None:
        return None


def test_cache_key_includes_all_controls_deterministically() -> None:
    first = cache_key("answers", " query ", {"limit": 5, "filters": {"year": 2026}})
    second = cache_key("answers", "query", {"filters": {"year": 2026}, "limit": 5})
    assert first == second
    assert first != cache_key("answers", "query", {"limit": 6, "filters": {"year": 2026}})


@pytest.mark.asyncio
async def test_redis_cache_round_trip() -> None:
    client = FakeRedis()
    cache = RedisCache(client)  # type: ignore[arg-type]
    await cache.set("key", b"value", ttl_seconds=30)
    assert await cache.get("key") == b"value"
    await cache.delete("key")
    assert await cache.get("key") is None
