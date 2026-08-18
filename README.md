# arxivstream

Production-oriented ResearchOps platform for ingesting public and private
multimodal research, redacting sensitive data, indexing it in Qdrant and
OpenSearch, and answering with validated citations through REST, SSE, MCP, A2A,
Gradio, and Telegram.

## Architecture

1. Airflow discovers or schedules arXiv sources.
2. Prefect executes idempotent ingestion, backfill, reindex, and DLQ flows.
3. Docling extracts text, tables, formulas, figures, and page provenance.
4. GLiNER2 extracts metadata and redacts PII.
5. PostgreSQL stores provenance, runs, chunks, assets, projections, outbox
   events, conversations, citations, and feedback.
6. Qdrant stores Jina v5 omni 768-dimensional dense vectors plus SPLADE sparse
   vectors.
7. OpenSearch 2.19 stores BM25 plus Jina v3 1024-dimensional vectors.
8. LangGraph performs scope checks, retrieval, grading, rewriting, grounded
   generation, and output checks. Redis caches versioned answers.
9. structlog, Logfire, OpenTelemetry, Langfuse, Prometheus, Alloy, Loki, and
   Grafana provide observability and evaluation signals.

Architecture diagrams:

- [Detailed production architecture](docs/architecture/researchops-production-architecture.png)
- [Executive AWS architecture](docs/architecture/researchops-executive-aws-architecture.png)

![Detailed production architecture](docs/architecture/researchops-production-architecture.png)

![Executive AWS architecture](docs/architecture/researchops-executive-aws-architecture.png)

## 0. Prerequisites

Install:

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Docker with Compose v2 (Docker Desktop, Colima, or equivalent)
- Git and curl
- At least 12 GB RAM and 20 GB free disk for the full local stack

For complete RAG and ingestion tests, obtain:

- Jina API key
- OpenAI API key
- AWS credentials with S3 and Bedrock permissions
- An S3 bucket
- Bedrock model access and, optionally, a Guardrail ID/version

Optional managed observability credentials:

- Langfuse
- Logfire
- Grafana Cloud OTLP/Prometheus/Loki endpoints
- Telegram bot token

Confirm the local tools:

```bash
python3.12 --version
uv --version
docker version
docker compose version
```

If Docker uses Colima:

```bash
colima start --cpu 6 --memory 12 --disk 60
docker info
```

## 1. Install the project

```bash
git clone <your-repository-url> arxivstream
cd arxivstream
uv sync --all-groups --all-extras
uv run pre-commit install
```

Airflow 2.10 is deliberately isolated from the application because it requires
SQLAlchemy 1.4 while the API and Prefect use SQLAlchemy 2. Do not install
Airflow into the main uv environment; its dedicated Docker image uses
`airflow/requirements.txt`.

## 2. Configure environment variables

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env`. At minimum, set:

```dotenv
ARXIVSTREAM_MODELS__JINA_API_KEY=...
ARXIVSTREAM_OPENAI_API_KEY=...
ARXIVSTREAM_STORAGE__BUCKET=your-non-production-bucket
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=us-east-1
```

For restricted Bedrock requests:

```dotenv
ARXIVSTREAM_MODELS__BEDROCK_MODEL_ID=anthropic.claude-3-5-sonnet-20241022-v2:0
ARXIVSTREAM_MODELS__BEDROCK_GUARDRAIL_ID=...
ARXIVSTREAM_MODELS__BEDROCK_GUARDRAIL_VERSION=1
```

Use only test/development credentials locally. Never commit `.env`.

## 3. Run static and offline checks first

These checks do not require containers or cloud calls:

```bash
uv lock --check
uv run ruff format --check .
uv run ruff check .
uv run mypy --strict src
uv run pytest -m "not integration and not e2e and not load and not live"
uv run python scripts/smoke_test.py --offline
```

Or run the standard local gate:

```bash
make check
```

## 4. Start the complete local infrastructure

Build and start PostgreSQL, Redis, Qdrant, OpenSearch, OpenSearch Dashboards,
Prefect, Airflow, Prometheus, Loki, Grafana, Alloy, workers, migrations, and
the API:

```bash
docker compose config --quiet
docker compose build
docker compose up -d --wait
docker compose ps
```

The first build and first model use can take several minutes.

Follow logs when a service is unhealthy:

```bash
docker compose logs -f api
docker compose logs -f prefect-server prefect-init prefect-worker
docker compose logs -f airflow outbox-worker
docker compose logs -f opensearch qdrant
```

## 5. Verify every service

```bash
curl -fsS http://localhost:8000/api/v1/health
curl -fsS http://localhost:8000/api/v1/readiness
curl -fsS http://localhost:8000/metrics
curl -fsS http://localhost:4200/api/health
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:9200/_cluster/health
curl -fsS http://localhost:6333/collections
curl -fsS http://localhost:5601/api/status
curl -fsS http://localhost:9090/-/ready
curl -fsS http://localhost:3100/ready
curl -fsS http://localhost:3000/api/health
curl -fsS http://localhost:12345/-/ready
```

Service UIs:

- API/OpenAPI: <http://localhost:8000/docs>
- Gradio: <http://localhost:8000/ui>
- Prefect: <http://localhost:4200>
- Airflow: <http://localhost:8080>
- OpenSearch Dashboards: <http://localhost:5601>
- Grafana: <http://localhost:3000> (`admin` / value of
  `GRAFANA_ADMIN_PASSWORD`)

## 6. Confirm database and orchestration setup

Migrations and Prefect deployment registration run as Compose one-shot
services. Verify them:

```bash
docker compose logs migrate
docker compose logs prefect-init
docker compose exec postgres psql -U arxivstream -d arxivstream -c '\dt'
```

Check Prefect deployments:

```bash
docker compose exec prefect-worker prefect deployment ls
docker compose exec prefect-worker prefect work-pool inspect arxivstream
```

Open Airflow and confirm `arxiv_weekday_ingestion` has no import errors.

## 7. Ingest a paper end to end

Submit through the API:

```bash
RUN_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
curl -fsS -X POST http://localhost:8000/api/v1/papers \
  -H 'Content-Type: application/json' \
  -H "X-Correlation-ID: $RUN_ID" \
  -d "{
    \"arxiv_id\": \"1706.03762\",
    \"idempotency_key\": \"readme:$RUN_ID:1706.03762\",
    \"test_run_id\": \"$RUN_ID\"
  }"
```

The response contains a Prefect run ID. Poll it:

```bash
curl -fsS http://localhost:8000/api/v1/orchestration/runs/<run-id>
```

Alternatively:

```bash
uv run python scripts/ingest_arxiv.py 1706.03762
```

Verify projections:

```bash
curl -fsS http://localhost:6333/collections
curl -fsS http://localhost:9200/_cat/indices?v
docker compose exec postgres psql -U arxivstream -d arxivstream \
  -c 'select backend, status, count(*) from index_projections group by backend, status;'
```

Resubmit the same idempotency key and confirm it does not create duplicate
documents or vectors.

## 8. Test retrieval and grounded answers

```bash
curl -fsS -X POST http://localhost:8000/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"What is the attention mechanism?","limit":5}'

curl -fsS -X POST http://localhost:8000/api/v1/answers \
  -H 'Content-Type: application/json' \
  -d '{"query":"Explain the attention mechanism with citations","limit":5}'

curl -N -X POST http://localhost:8000/api/v1/answers \
  -H 'Content-Type: application/json' \
  -d '{"query":"Explain the attention mechanism with citations","limit":5,"stream":true}'
```

Repeat the non-streaming request and verify `"cache_hit": true`.

For restricted Bedrock routing, use the agentic request contract shown in
OpenAPI and set the risk/restricted field.

## 9. Test MCP, A2A, Gradio, and Telegram

MCP Streamable HTTP:

```bash
curl -fsS -X POST http://localhost:8000/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"1","method":"tools/list","params":{}}'
```

A2A:

```bash
curl -fsS http://localhost:8000/a2a/.well-known/agent-card.json
```

Use Gradio at <http://localhost:8000/ui>.

The Telegram adapter is an optional separate polling process. Install the
`telegram` extra, provide the token to
`arxivstream.interfaces.telegram.telegram_lifecycle`, and run exactly one
poller instance. It is intentionally not started by every multi-worker API
process because that would create duplicate polling consumers.

## 10. Run integration, E2E, evaluation, and load tests

```bash
ARXIVSTREAM_RUN_INTEGRATION=1 uv run pytest -m integration

ARXIVSTREAM_BASE_URL=http://localhost:8000 \
ARXIVSTREAM_RUN_E2E=1 uv run pytest -m e2e

ARXIVSTREAM_BASE_URL=http://localhost:8000 \
ARXIVSTREAM_RUN_LIVE_EVALS=1 uv run pytest tests/golden/test_live_rag_baseline.py

ARXIVSTREAM_RUN_LOAD=1 uv run pytest -m load
uv run locust -f locustfile.py --headless \
  --host http://localhost:8000 --users 10 --spawn-rate 2 --run-time 2m
```

Run the complete black-box sequence:

```bash
uv run python scripts/smoke_test.py \
  --base-url http://localhost:8000 --allow-network
```

Expected verification:

- Airflow submits exactly one logical Prefect run.
- Duplicate ingestion is idempotent.
- PostgreSQL, Qdrant, and OpenSearch share stable chunk identities.
- Answers cite only retrieved evidence.
- Qdrant-only or OpenSearch-only degradation remains available.
- Redis cache hits preserve answer/citation equivalence.
- Langfuse contains retrieval, grading, rewrite, generation, and score spans.
- Prometheus/Grafana show API, cache, retrieval, worker, and evaluation metrics.
- Loki logs can be filtered by the request correlation ID.

## 11. Test observability

```bash
curl -fsS http://localhost:8000/api/v1/admin/telemetry/status
curl -fsS http://localhost:8000/api/v1/admin/cache/status
curl -fsS http://localhost:9090/api/v1/targets
curl -fsS 'http://localhost:9090/api/v1/query?query=arxivstream_http_requests_total'
```

In Grafana, verify provisioned dashboards and both Prometheus and Loki data
sources. If managed telemetry credentials are configured, verify the same
correlation ID in Langfuse, Logfire, and Grafana Cloud.

## 12. Failure and recovery checks

Run only in a disposable environment:

```bash
docker compose stop opensearch
curl -fsS -X POST http://localhost:8000/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"attention","limit":3}'
docker compose start opensearch

docker compose stop qdrant
# Repeat search and confirm OpenSearch degradation.
docker compose start qdrant
```

Also test reindex and DLQ replay using the Prefect deployments. Confirm stale
projection IDs are deleted and no duplicate active generation remains.

## 13. Stop or reset local services

Preserve data:

```bash
docker compose down
```

Delete all local volumes and indexed test data:

```bash
docker compose down --volumes --remove-orphans
```

This does not delete objects from an external S3 bucket.

## 14. AWS/EKS deployment

The cloud target is AWS EKS. Use a dedicated staging account: the EKS control
plane, EC2 nodes, load balancers, EBS volumes, NAT gateways, managed databases,
telemetry, and model APIs can generate significant cost.

### 14.1 Install and authenticate cloud tools

Install AWS CLI v2, `eksctl`, `kubectl`, Helm 3, and Docker Buildx. Then:

```bash
aws configure sso --profile arxivstream-staging
export AWS_PROFILE=arxivstream-staging
export AWS_REGION=us-east-1
export EKS_CLUSTER=arxivstream-prod

aws sts get-caller-identity
aws eks describe-cluster --name "$EKS_CLUSTER" --region "$AWS_REGION" \
  >/dev/null 2>&1 || true
eksctl version
kubectl version --client
helm version
```

### 14.2 Replace deployment placeholders

Before applying anything, replace every placeholder:

```bash
export AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
rg 'ACCOUNT_ID|REGION|IMAGE_TAG|REPLACE_|example\.com' deployment
```

Update:

- `deployment/eks/cluster.yaml`
- `deployment/kubernetes/*.yaml`
- `deployment/helm/*/values.yaml`
- the workload IAM policy and DNS/TLS settings

Pin EKS add-on and Helm chart versions before production. The checked-in
OpenSearch manifests disable security for internal staging; do not expose them
publicly without TLS, authentication, and network policy.

### 14.3 Create AWS data-plane dependencies

Provision these before the application:

1. An S3 bucket for source documents and rendered assets.
2. Neon PostgreSQL or Amazon RDS/Aurora PostgreSQL databases for the application,
   Prefect, and Airflow.
3. Upstash Redis or ElastiCache Redis.
4. OpenAI and Jina API credentials.
5. Bedrock model access and optional Guardrail.
6. Langfuse, Logfire, and Grafana Cloud projects if managed telemetry is used.

Create a least-privilege `arxivstream-workload` IAM policy permitting only the
chosen S3 bucket and required Bedrock model/Guardrail operations. Replace
`ACCOUNT_ID` in `deployment/eks/cluster.yaml`.

### 14.4 Create the EKS cluster

```bash
eksctl create cluster -f deployment/eks/cluster.yaml
aws eks update-kubeconfig --name "$EKS_CLUSTER" --region "$AWS_REGION"
kubectl get nodes -L workload
kubectl -n kube-system get pods
```

Verify the EBS CSI add-on and `gp3` StorageClass:

```bash
aws eks describe-addon --cluster-name "$EKS_CLUSTER" \
  --addon-name aws-ebs-csi-driver
kubectl get storageclass
```

The cluster configuration creates system, compute, and stateful node groups.
Keep OpenSearch/Qdrant state on on-demand stateful nodes, not Spot nodes.

### 14.5 Create ECR repositories and push images

```bash
aws ecr create-repository --repository-name arxivstream/api \
  --image-scanning-configuration scanOnPush=true 2>/dev/null || true
aws ecr create-repository --repository-name arxivstream/prefect \
  --image-scanning-configuration scanOnPush=true 2>/dev/null || true
aws ecr create-repository --repository-name arxivstream/airflow \
  --image-scanning-configuration scanOnPush=true 2>/dev/null || true

ECR="$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com"
TAG="$(git rev-parse --short HEAD)"
aws ecr get-login-password --region "$AWS_REGION" |
  docker login --username AWS --password-stdin "$ECR"

docker buildx build --platform linux/amd64 \
  -t "$ECR/arxivstream/api:$TAG" --push .
docker buildx build --platform linux/amd64 \
  -f docker/prefect.Dockerfile \
  -t "$ECR/arxivstream/prefect:$TAG" --push .
docker buildx build --platform linux/amd64 \
  -f docker/airflow.Dockerfile \
  -t "$ECR/arxivstream/airflow:$TAG" --push .
```

Put these immutable image references into the Kubernetes manifests. Do not use
`latest`.

### 14.6 Install secrets management

Install External Secrets Operator:

```bash
helm repo add external-secrets https://charts.external-secrets.io
helm repo update
helm upgrade --install external-secrets external-secrets/external-secrets \
  --namespace external-secrets --create-namespace --wait
```

Store application credentials in AWS Secrets Manager and update
`deployment/kubernetes/network-cache-monitoring.yaml` to reference that secret.
Expected values include database, Redis, OpenAI, Jina, Bedrock, S3, Langfuse,
Logfire, Grafana Cloud, and Telegram settings. Never store static AWS keys in a
Kubernetes Secret; use EKS Pod Identity or the documented IRSA fallback.

### 14.7 Apply storage and platform resources

Apply in dependency order:

```bash
kubectl apply -f deployment/kubernetes/storage.yaml
kubectl apply -f deployment/kubernetes/network-cache-monitoring.yaml
kubectl apply -f deployment/kubernetes/platform.yaml
kubectl apply -f deployment/kubernetes/prefect.yaml
kubectl -n arxivstream get pods,svc,pvc
```

Run the migration Job once before routing traffic:

```bash
kubectl -n arxivstream delete job arxivstream-migrate --ignore-not-found
kubectl -n arxivstream create job arxivstream-migrate \
  --image="$ECR/arxivstream/api:$TAG" -- python scripts/migrate.py
kubectl -n arxivstream wait --for=condition=complete \
  job/arxivstream-migrate --timeout=10m
kubectl -n arxivstream logs job/arxivstream-migrate
```

Register Prefect deployments and confirm the Airflow DAG has no import errors.

### 14.8 Install the observability stack

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo add opencost https://opencost.github.io/opencost-helm-chart
helm repo update

helm upgrade --install kube-prometheus-stack \
  prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace \
  -f deployment/helm/kube-prometheus-stack/values.yaml --wait

helm upgrade --install alloy grafana/alloy \
  --namespace monitoring \
  -f deployment/helm/alloy/values.yaml --wait

helm upgrade --install grafana grafana/grafana \
  --namespace monitoring \
  -f deployment/helm/grafana/values.yaml --wait

helm upgrade --install opencost opencost/opencost \
  --namespace monitoring \
  -f deployment/helm/opencost/values.yaml --wait

helm upgrade --install kepler kepler/kepler \
  --namespace monitoring \
  -f deployment/helm/kepler/values.yaml --wait
```

Before installing, provision all `existingSecret` values referenced by the
Helm files. Verify:

```bash
kubectl -n monitoring get pods,servicemonitors
kubectl -n monitoring get daemonset
kubectl -n monitoring port-forward service/kube-prometheus-stack-prometheus 9090:9090
```

### 14.9 Verify the cloud deployment end to end

Find or port-forward the API:

```bash
kubectl -n arxivstream get pods,svc,pvc
kubectl -n arxivstream rollout status deployment/api
kubectl -n arxivstream logs deployment/api --tail=100
kubectl -n arxivstream port-forward service/api 18000:80
```

In another terminal:

```bash
export ARXIVSTREAM_BASE_URL=http://127.0.0.1:18000
uv run python scripts/smoke_test.py \
  --base-url "$ARXIVSTREAM_BASE_URL" --allow-network

ARXIVSTREAM_RUN_E2E=1 uv run pytest -m e2e
ARXIVSTREAM_RUN_LIVE_EVALS=1 \
  uv run pytest tests/golden/test_live_rag_baseline.py

uv run locust -f locustfile.py --headless \
  --host "$ARXIVSTREAM_BASE_URL" \
  --users 10 --spawn-rate 2 --run-time 2m
```

For an external staging URL, pass `--allow-nonlocal` and use a short-lived
authorization header file. Confirm:

- one Airflow request maps to one Prefect run;
- ingestion writes PostgreSQL, S3, Qdrant, and OpenSearch;
- public traffic uses OpenAI and restricted traffic uses Bedrock Guardrails;
- MCP, A2A, Gradio, and Telegram paths work;
- Redis cache hit/miss and invalidation behave correctly;
- Langfuse/Logfire/OTel traces share the same correlation ID;
- Prometheus, Loki, Grafana, OpenCost, and Kepler receive data;
- golden citation and grounding thresholds pass.

### 14.10 Configure GitHub Actions deployment

Create an AWS IAM role trusted by GitHub OIDC. Restrict its `sub` claim to this
repository, the protected `main` branch, and the production GitHub Environment.
Grant only ECR push, EKS describe, and narrowly scoped deployment permissions.

Configure:

- Secret `AWS_DEPLOY_ROLE_ARN`
- Variable `AWS_REGION`
- Variable `AWS_ACCOUNT_ID`
- Variable `EKS_CLUSTER`
- Variable `ECR_REGISTRY`

The workflow in `.github/workflows/ci-cd.yml` runs lock, format, lint, strict
typing, unit/contract/golden tests, integration tests, image build, Kubernetes
validation, migrations, rollout checks, and a post-deployment health probe
before considering deployment successful.

### 14.11 Cloud cleanup

`scripts/tear_down.sh` only manages local Compose resources. It does not delete
AWS infrastructure.

For a disposable EKS environment, first inventory and back up anything needed:

```bash
kubectl -n arxivstream get all,pvc
aws ecr describe-repositories
```

Then delete application resources and the cluster:

```bash
kubectl delete -f deployment/kubernetes/prefect.yaml --ignore-not-found
kubectl delete -f deployment/kubernetes/platform.yaml --ignore-not-found
kubectl delete -f deployment/kubernetes/network-cache-monitoring.yaml --ignore-not-found
kubectl delete -f deployment/kubernetes/storage.yaml --ignore-not-found
eksctl delete cluster --name "$EKS_CLUSTER" --region "$AWS_REGION" --wait
```

Separately review and delete ECR repositories, Secrets Manager secrets, S3 test
objects, RDS/Neon databases, Redis, DNS records, and telemetry projects. Cluster
deletion does not necessarily remove these external resources.

For local cleanup:

```bash
./scripts/tear_down.sh
./scripts/tear_down.sh --apply
# Add --volumes only when local PostgreSQL/index/cache data may be destroyed.
```

## Troubleshooting

- Docker unavailable: start Docker Desktop or Colima, then run `docker info`.
- API startup fails for Jina: set `ARXIVSTREAM_MODELS__JINA_API_KEY`.
- OpenSearch OOM: allocate at least 12 GB to Docker or lower its local heap.
- Airflow dependency conflict: never install Airflow into the main uv
  environment; rebuild `docker/airflow.Dockerfile`.
- Search has no results: verify the Prefect run completed and inspect
  `index_projections`, Qdrant collections, and OpenSearch indices.
- No telemetry: inspect API and Alloy logs, Prometheus targets, and configured
  OTLP/Langfuse credentials.

## Additional documentation

- [End-to-end testing](docs/e2e.md)
- [Orchestration isolation](docs/orchestration.md)
- [Operations, security, retention, and cost](docs/operations.md)
- [Verification and evaluation contracts](docs/verification.md)
- [Latest validation evidence](docs/validation-report.md)
