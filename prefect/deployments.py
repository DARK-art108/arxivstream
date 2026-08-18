"""Deployment entry points for Prefect workers."""

from __future__ import annotations

import argparse
import asyncio

from prefect import deploy
from prefect.client.orchestration import get_client
from prefect.client.schemas.actions import WorkPoolCreate
from prefect.exceptions import ObjectNotFound

from arxivstream.orchestration.prefect_flows import (
    backfill_sources,
    ingest_batch,
    ingest_document,
    reindex_document,
    replay_dead_letter,
)


def deployments(work_pool: str) -> list[object]:
    return [
        ingest_document.to_deployment(
            name="document", work_pool_name=work_pool, concurrency_limit=16
        ),
        ingest_batch.to_deployment(name="batch", work_pool_name=work_pool, concurrency_limit=8),
        backfill_sources.to_deployment(
            name="backfill", work_pool_name=work_pool, concurrency_limit=2
        ),
        reindex_document.to_deployment(
            name="reindex", work_pool_name=work_pool, concurrency_limit=2
        ),
        replay_dead_letter.to_deployment(
            name="dead-letter", work_pool_name=work_pool, concurrency_limit=1
        ),
    ]


async def ensure_work_pool(name: str, pool_type: str) -> None:
    async with get_client() as client:
        try:
            await client.read_work_pool(name)
        except ObjectNotFound:
            await client.create_work_pool(work_pool=WorkPoolCreate(name=name, type=pool_type))


async def register(work_pool: str, pool_type: str, image: str | None) -> None:
    await ensure_work_pool(work_pool, pool_type)
    await deploy(*deployments(work_pool), image=image, build=False, push=False)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--work-pool", default="arxivstream")
    result.add_argument("--pool-type", default="process")
    result.add_argument("--image")
    return result


if __name__ == "__main__":
    arguments = parser().parse_args()
    asyncio.run(register(arguments.work_pool, arguments.pool_type, arguments.image))
