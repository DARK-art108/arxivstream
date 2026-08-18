# Validation report

Validated on 2026-08-18.

## Passed

- `uv lock --check`
- `ruff format --check .`
- `ruff check .`
- strict MyPy across 63 source files
- 52 offline unit, contract, runtime, ingestion, orchestration, agent, and evaluation tests
- Docker Compose configuration rendering
- Python compilation for application, Prefect, Airflow, and scripts
- offline smoke contract covering health, orchestration, ingestion, retrieval, answers,
  SSE, MCP, A2A, cache, and telemetry
- IDE diagnostics

## Environment-gated suites

Nine tests are intentionally gated:

- two container/live end-to-end smoke tests
- two live RAG golden evaluations
- one dedicated Airflow environment parse test
- three Testcontainers integration tests
- one Locust load test

## External blockers

- The local Docker/Colima daemon was unavailable at
  `unix:///Users/ritesh/.colima/default/docker.sock`, so images and the full
  Compose stack could not be built or started.
- No `.env` credentials were present. OpenAI, Bedrock Guardrails, AWS S3/ECR/EKS,
  Neon, Upstash, Langfuse, Logfire, Grafana Cloud, and Telegram checks therefore
  could not be executed.
- Model downloads and live multimodal inference were not attempted without the
  container runtime and provider/model credentials.

These are environmental validation gaps, not silently treated as passing tests.
Run the gated commands in `docs/e2e.md` after starting Docker and configuring a
real `.env`.
