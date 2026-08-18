# mypy: disable-error-code="import-not-found,import-untyped,misc,assignment"

from __future__ import annotations

import os
import socket

import pytest

try:
    import psycopg
    from redis import Redis
    from testcontainers.postgres import PostgresContainer
    from testcontainers.redis import RedisContainer
except ImportError:
    psycopg = None
    Redis = None
    PostgresContainer = None
    RedisContainer = None


pytestmark = pytest.mark.integration


def test_testcontainers_postgres_boundary() -> None:
    if PostgresContainer is None or psycopg is None:
        pytest.skip("install testcontainers[postgres] and psycopg")

    image = os.getenv("ARXIVSTREAM_TEST_POSTGRES_IMAGE", "postgres:16-alpine")
    with (
        PostgresContainer(image) as postgres,
        psycopg.connect(postgres.get_connection_url()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("CREATE TABLE ingest_keys (key text PRIMARY KEY, payload text)")
        cursor.execute(
            "INSERT INTO ingest_keys VALUES (%s, %s) ON CONFLICT (key) DO NOTHING",
            ("fixture-key", "first"),
        )
        cursor.execute(
            "INSERT INTO ingest_keys VALUES (%s, %s) ON CONFLICT (key) DO NOTHING",
            ("fixture-key", "duplicate"),
        )
        cursor.execute("SELECT payload FROM ingest_keys")
        assert cursor.fetchall() == [("first",)]


def test_testcontainers_redis_cache_boundary() -> None:
    if RedisContainer is None or Redis is None:
        pytest.skip("install testcontainers[redis] and redis")

    image = os.getenv("ARXIVSTREAM_TEST_REDIS_IMAGE", "redis:7-alpine")
    with RedisContainer(image) as redis_container:
        host = redis_container.get_container_host_ip()
        port = int(redis_container.get_exposed_port(6379))
        cache = Redis(host=host, port=port, socket_timeout=2)
        cache.set("fixture:answer", "grounded", ex=30)
        assert cache.get("fixture:answer") == b"grounded"


def test_no_implicit_external_socket_target() -> None:
    base_url = os.getenv("ARXIVSTREAM_BASE_URL", "http://localhost:8000")
    host = base_url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    assert (
        host in {"localhost", "127.0.0.1", "::1"}
        or os.getenv("ARXIVSTREAM_ALLOW_NONLOCAL_TESTS") == "1"
    )
    assert socket.getdefaulttimeout() is None
