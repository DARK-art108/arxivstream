# Verification strategy

## Test pyramid and markers

The default command is intentionally offline:

```bash
pytest -m "not integration and not e2e and not load"
```

| Marker | Boundary | Enablement |
|---|---|---|
| `unit` | Pure logic and fixture validation | Always |
| `contract` | JSON/protocol shape, normally offline | Always |
| `integration` | Containers or a running service | `ARXIVSTREAM_RUN_INTEGRATION=1` |
| `e2e` | Deployed system and orchestration | `ARXIVSTREAM_RUN_E2E=1` |
| `golden` | Deterministic retrieval/citation quality | Always |
| `load` | Sustained traffic | `ARXIVSTREAM_RUN_LOAD=1` |

The environment switches are deliberate guardrails, not convenience defaults. Tests must remain deterministic without internet access, API keys, Docker, AWS, or a model provider.

## Core invariants

1. Ingest is idempotent by canonical arXiv identifier and source revision.
2. Replaying orchestration events does not duplicate chunks or citations.
3. Retrieval returns stable document identifiers and source locations.
4. API failures use structured errors and never include credentials.
5. SSE frames contain `event` and JSON `data`, terminate cleanly, and tolerate reconnect via an event identifier.
6. MCP responses use JSON-RPC envelopes; A2A task states are explicit and terminal states do not regress.
7. Cache hits are semantically equivalent to uncached responses; invalidation follows source revision changes.
8. Traces correlate ingest, retrieval, and answer spans without recording document bodies or secrets by default.

## Orchestration handoff

The smoke model treats Airflow as the scheduled/backfill control plane and Prefect as the runtime flow plane:

1. Airflow emits one immutable run request with a correlation and idempotency key.
2. Prefect accepts it and returns a deployment/flow-run identifier.
3. Duplicate Airflow retries reuse the same logical request.
4. Prefect task retries are bounded and observable.
5. Completion is reflected back to the initiating run, including partial-failure metadata.

The smoke script models this handoff offline and can call a live deployment through configurable endpoints. This validates the concept without coupling tests to either orchestrator's internal database.

## Golden metrics

`data/golden_dataset.json` contains expected documents and citation identifiers. Tests compute:

- citation precision: expected citations among returned citations;
- citation recall: expected citations recovered;
- grounding coverage: answer claims associated with at least one expected source;
- reciprocal rank: rank sensitivity for the first relevant result.

Quality gates should be set from a measured baseline. Suggested initial gates are precision and recall `>= 0.80`, then tightened only after reviewing dataset diversity and annotator agreement.

## Contract evolution

Additive fields are compatible. Removing or renaming fields, changing identifier meaning, changing SSE event names, or changing MCP/A2A state values requires a versioned contract and migration test. Keep external-provider recordings redacted and pinned; do not make default CI depend on live provider behavior.
