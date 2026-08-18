#!/usr/bin/env python3
"""Generate a deterministic synthetic golden dataset without network access."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def build_dataset() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "description": "Synthetic CC0 fixtures; safe for offline tests.",
        "cases": [
            {
                "id": "synthetic-grounding",
                "query": "How is the fixture answer grounded?",
                "expected_answer_terms": ["citation", "source"],
                "expected_citations": ["fixture.00001#p1"],
                "retrieved_citations": ["fixture.00001#p1"],
                "claims": [
                    {
                        "text": "A claim names its supporting source.",
                        "citation_ids": ["fixture.00001#p1"],
                    }
                ],
            }
        ],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/generated_golden_dataset.json"),
    )
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.output.exists() and not args.force:
        raise FileExistsError(f"{args.output} exists; pass --force to replace it")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(build_dataset(), indent=2, sort_keys=True) + "\n"
    args.output.write_text(serialized, encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
