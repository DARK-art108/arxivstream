"""Airflow 2.10 control plane: discover references, then submit Prefect runs."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime
from typing import Any

import httpx
from airflow.decorators import dag, get_current_context, task, task_group
from airflow.hooks.base import BaseHook
from airflow.models.param import Param

from arxivstream.ingestion.arxiv import ArxivClient
from arxivstream.orchestration.client import connection_api_url
from arxivstream.orchestration.models import Operation, SourceReference

PREFECT_CONNECTION_ID = "prefect_api"
BATCH_SIZE = 20


def _request(method: str, path: str, payload: dict[str, object] | None = None) -> dict[str, Any]:
    connection = BaseHook.get_connection(PREFECT_CONNECTION_ID)
    api_url = connection_api_url(connection.extra_dejson, connection.host)
    response = httpx.request(method, f"{api_url}{path}", json=payload, timeout=20)
    response.raise_for_status()
    return response.json()


@task
def discover() -> list[list[dict[str, Any]]]:
    async def run() -> list[dict[str, Any]]:
        context = get_current_context()
        configured_ids = [str(value) for value in context["params"].get("arxiv_ids", [])]
        async with ArxivClient() as client:
            papers = (
                await client.by_ids(configured_ids)
                if configured_ids
                else await client.discover(
                    str(context["params"]["query"]),
                    max_results=int(context["params"]["max_results"]),
                )
            )
        return [
            SourceReference(
                source_uri=paper.pdf_url,
                arxiv_id=paper.arxiv_id,
                version=paper.updated_at.isoformat() if paper.updated_at else "unknown",
            ).model_dump(mode="json")
            for paper in papers
        ]

    sources = asyncio.run(run())
    return [sources[index : index + BATCH_SIZE] for index in range(0, len(sources), BATCH_SIZE)]


@task
def submit_prefect(batch: list[dict[str, Any]], operation: str = "ingest") -> dict[str, Any]:
    references = [SourceReference.model_validate(item) for item in batch]
    selected = Operation(operation)
    deployment = (
        "backfill-sources/backfill" if selected is Operation.BACKFILL else "ingest-batch/batch"
    )
    deployment_payload = _request("GET", f"/deployments/name/{deployment}")
    keys = sorted(reference.idempotency_key(selected) for reference in references)
    idempotency_key = "-".join(keys)
    if len(idempotency_key) > 128:
        idempotency_key = hashlib.sha256(idempotency_key.encode()).hexdigest()
    flow_run = _request(
        "POST",
        f"/deployments/{deployment_payload['id']}/create_flow_run",
        {
            "name": f"airflow-{get_current_context()['run_id']}-{idempotency_key[:8]}",
            "idempotency_key": idempotency_key,
            "parameters": {"sources": [item.model_dump(mode="json") for item in references]},
            "tags": [f"airflow:{get_current_context()['run_id']}", f"operation:{operation}"],
        },
    )
    return {"prefect_flow_run_id": str(flow_run["id"]), "source_count": len(references)}


@task_group
def submit_batches(batches: list[list[dict[str, Any]]], operation: str) -> None:
    submit_prefect.partial(operation=operation).expand(batch=batches)


@dag(
    dag_id="arxiv_weekday_ingestion",
    schedule="0 6 * * 1-5",
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    catchup=False,
    params={
        "query": Param("cat:cs.AI", type="string", minLength=1),
        "max_results": Param(100, type="integer", minimum=1, maximum=2000),
        "arxiv_ids": Param([], type="array", items={"type": "string"}),
        "operation": Param("ingest", enum=["ingest", "backfill"]),
    },
    tags=["arxiv", "prefect"],
)
def arxiv_ingestion() -> None:
    submit_batches(discover(), "{{ params.operation }}")


arxiv_ingestion()
