"""Submit explicit arXiv IDs for ingest, backfill, reindex, or DLQ replay."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable
from typing import Any, cast

from prefect.deployments import run_deployment

from arxivstream.ingestion.arxiv import normalize_arxiv_id
from arxivstream.orchestration.client import DEPLOYMENTS
from arxivstream.orchestration.models import Operation, SourceReference


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("ids", nargs="+", help="arXiv IDs or arXiv URLs")
    result.add_argument("--operation", choices=[item.value for item in Operation], default="ingest")
    result.add_argument("--version", default="requested", help="Stable source revision")
    result.add_argument("--deployment", help="Override the operation's deployment")
    result.add_argument("--wait", action="store_true", help="Wait for flow completion")
    return result


async def main() -> None:
    args = parser().parse_args()
    operation = Operation(args.operation)
    sources = [
        SourceReference.model_validate(
            {
                "arxiv_id": arxiv_id,
                "source_uri": f"https://arxiv.org/pdf/{arxiv_id}.pdf",
                "version": args.version,
            }
        ).model_dump(mode="json")
        for arxiv_id in (normalize_arxiv_id(value) for value in args.ids)
    ]
    if operation is Operation.REINDEX and len(sources) != 1:
        raise SystemExit("reindex requires exactly one ID")
    parameter_name = "failed_sources" if operation is Operation.REPLAY_DLQ else "sources"
    parameters: dict[str, object] = {parameter_name: sources}
    if operation is Operation.REINDEX:
        parameters = {"source": sources[0]}
    flow_run = await cast(
        Awaitable[Any],
        run_deployment(
            name=args.deployment or DEPLOYMENTS[operation],
            parameters=parameters,
            timeout=None if args.wait else 0,
            idempotency_key=":".join(
                SourceReference.model_validate(source).idempotency_key(operation)
                for source in sources
            ),
        ),
    )
    print(flow_run.id)


if __name__ == "__main__":
    asyncio.run(main())
