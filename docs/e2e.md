# End-to-end verification

## Local

1. Install the application using its project package manager and copy the example environment file if one exists.
2. Start required databases, queues, object storage, and telemetry through the project's Compose file.
3. Apply database migrations and seed only non-production fixture data.
4. Start the API, worker, Prefect worker/server, and Airflow scheduler/webserver.
5. Confirm health endpoints before testing.
6. Run the bounded smoke flow:

```bash
python scripts/smoke_test.py --base-url http://localhost:8000 --allow-network
```

7. Run integration and E2E suites:

```bash
ARXIVSTREAM_BASE_URL=http://localhost:8000 \
ARXIVSTREAM_RUN_INTEGRATION=1 pytest -m integration

ARXIVSTREAM_BASE_URL=http://localhost:8000 \
ARXIVSTREAM_RUN_E2E=1 pytest -m e2e
```

8. Inspect the trace using the smoke correlation ID. Confirm one Airflow request maps to one Prefect flow and that duplicate ingest returns the original logical resource.
9. Stop services and remove test volumes only after confirming they contain no needed development data.

Endpoint paths are configurable because deployments may version routes. See `python scripts/smoke_test.py --help`.

## AWS

Prerequisites: a dedicated non-production account or isolated environment, least-privilege deploy role, configured AWS CLI profile, deployed stack outputs, and approval for external model/provider spend.

```bash
export AWS_PROFILE=arxivstream-staging
export AWS_REGION=us-east-1
aws sts get-caller-identity
aws cloudformation describe-stacks --stack-name arxivstream-staging
```

1. Retrieve the API URL from the infrastructure stack output; do not paste bearer tokens into shell history.
2. Obtain a short-lived identity token through the deployment's supported login flow.
3. Set environment variables in the current shell:

```bash
export ARXIVSTREAM_BASE_URL=https://staging.example.invalid
export ARXIVSTREAM_AUTH_HEADER_FILE=/secure/path/auth-header.txt
export ARXIVSTREAM_RUN_E2E=1
```

4. Run a tagged, uniquely identified fixture ingest. Never use a production arXiv identifier for destructive cleanup tests.
5. Execute:

```bash
python scripts/smoke_test.py --base-url "$ARXIVSTREAM_BASE_URL" \
  --allow-network --allow-nonlocal --auth-header-file "$ARXIVSTREAM_AUTH_HEADER_FILE"
pytest -m e2e
```

6. Verify CloudWatch error rate, queue age, throttles, dead-letter queue depth, database connections, cache hit rate, and trace continuity.
7. Delete only resources carrying the run's test tag. Confirm object, index, cache, and metadata deletion according to retention policy.
8. Review Cost Explorer after usage data settles and compare against the test budget.

## Acceptance

- Duplicate submission is safe and returns a stable identity.
- Retrieved sources include canonical identifiers and locations.
- SSE reconnect does not repeat committed output unexpectedly.
- MCP and A2A envelopes validate and failures remain structured.
- Cache hit and miss answers are equivalent.
- Correlation identifiers join orchestration, API, worker, and model spans.
- Simulated downstream failure is retryable; exhaustion reaches a visible terminal state and recovery does not duplicate data.
