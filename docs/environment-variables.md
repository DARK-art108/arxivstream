# Environment variable setup

This guide explains every variable in `.env.example`, where to obtain it, and
how to verify it. It was checked against current provider documentation on
2026-08-18.

Never commit `.env`. Use a password manager locally and AWS Secrets Manager plus
External Secrets in EKS.

## 1. Create the local file

```bash
cp .env.example .env
chmod 600 .env
```

The `ARXIVSTREAM_` prefix belongs to this application. Nested settings use a
double underscore, such as `ARXIVSTREAM_MODELS__JINA_API_KEY`.

## 2. Variables that normally keep their defaults

```dotenv
API_COMMAND=uvicorn arxivstream.main:app --host 0.0.0.0 --port 8000
PREFECT_WORKER_COMMAND=prefect worker start --pool arxivstream --limit 8 --with-healthcheck
ARXIVSTREAM_ENVIRONMENT=development
ARXIVSTREAM_LOG_LEVEL=INFO
ARXIVSTREAM_DATABASE__POOL_SIZE=10
ARXIVSTREAM_DATABASE__POOL_TIMEOUT_SECONDS=30
ARXIVSTREAM_QDRANT__URL=http://localhost:6333
ARXIVSTREAM_OPENSEARCH__URL=http://localhost:9200
ARXIVSTREAM_ORCHESTRATION__API_URL=http://localhost:4200/api
ARXIVSTREAM_ORCHESTRATION__WORK_POOL=arxivstream
```

Compose overrides service hostnames internally. Use the `localhost` values only
when running the API directly on the host.

## 3. PostgreSQL / Neon

### Local Compose

Use:

```dotenv
ARXIVSTREAM_DATABASE__URL=postgresql+asyncpg://arxivstream:arxivstream@localhost:5432/arxivstream
```

### Neon

1. Create a project at <https://console.neon.tech/>.
2. Create or select a database and role.
3. Open **Connect** and copy the PostgreSQL connection string.
4. Replace the scheme with `postgresql+asyncpg://` for the application.
5. Use a direct/non-pooler connection for migrations if the selected migration
   requires session-level behavior.

```dotenv
ARXIVSTREAM_DATABASE__URL=postgresql+asyncpg://USER:PASSWORD@HOST/DATABASE?ssl=require
```

Verify:

```bash
ARXIVSTREAM_DATABASE__URL='...' uv run alembic current
```

## 4. Redis / Upstash

### Local Compose

```dotenv
ARXIVSTREAM_REDIS__URL=redis://localhost:6379/0
```

### Upstash

1. Create a Redis database at <https://console.upstash.com/>.
2. Open the database details.
3. Copy the TLS Redis endpoint from the TCP/Redis connection section, not a
   REST URL.

```dotenv
ARXIVSTREAM_REDIS__URL=rediss://default:PASSWORD@HOST:PORT
```

Verify without printing the URL:

```bash
uv run python -c \
  'import asyncio,os,redis.asyncio as r; asyncio.run(r.from_url(os.environ["ARXIVSTREAM_REDIS__URL"]).ping())'
```

## 5. Qdrant

### Local Compose

```dotenv
ARXIVSTREAM_QDRANT__URL=http://localhost:6333
```

For Qdrant Cloud, create a cluster at <https://cloud.qdrant.io/> and copy its
HTTPS endpoint. This project currently exposes the URL setting; if the cluster
requires an API key, supply it through the runtime secret integration before
using Qdrant Cloud.

Verify local Qdrant:

```bash
curl -fsS http://localhost:6333/collections
```

## 6. OpenSearch

### Local Compose

The local security plugin is disabled:

```dotenv
ARXIVSTREAM_OPENSEARCH__URL=http://localhost:9200
ARXIVSTREAM_OPENSEARCH__USERNAME=
ARXIVSTREAM_OPENSEARCH__PASSWORD=
```

For a secured cluster, obtain the endpoint and a least-privilege application
user from the cluster administrator:

```dotenv
ARXIVSTREAM_OPENSEARCH__URL=https://search-example.region.es.amazonaws.com
ARXIVSTREAM_OPENSEARCH__USERNAME=...
ARXIVSTREAM_OPENSEARCH__PASSWORD=...
```

The server must be OpenSearch 2.19 or newer for the native RRF score-ranker
pipeline.

## 7. S3 and AWS credentials

### Create a development bucket

```bash
export AWS_PROFILE=arxivstream-dev
export AWS_REGION=us-east-1
aws s3api create-bucket --bucket YOUR_GLOBALLY_UNIQUE_BUCKET --region "$AWS_REGION"
```

Set:

```dotenv
ARXIVSTREAM_STORAGE__BUCKET=YOUR_GLOBALLY_UNIQUE_BUCKET
ARXIVSTREAM_STORAGE__REGION=us-east-1
ARXIVSTREAM_STORAGE__ENDPOINT_URL=
ARXIVSTREAM_AWS__REGION=us-east-1
```

### Recommended local authentication

Use IAM Identity Center or an assumed-role profile:

```bash
aws configure sso --profile arxivstream-dev
aws sso login --profile arxivstream-dev
export AWS_PROFILE=arxivstream-dev
aws sts get-caller-identity
```

Boto3's current credential chain supports explicit session credentials,
environment variables, assume-role/web-identity providers, IAM Identity Center,
shared credentials/config profiles, container credentials, and EC2 role
credentials. Prefer short-lived profiles locally and EKS Pod Identity in
production.

Only when temporary environment credentials are required:

```dotenv
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_SESSION_TOKEN=...
AWS_REGION=us-east-1
```

The workload policy needs bucket-scoped `s3:GetObject`, `s3:PutObject`,
`s3:DeleteObject`, and `s3:ListBucket`, plus the required Bedrock actions.

## 8. Jina AI

Jina's current dashboard is
<https://jina.ai/api-dashboard/key-manager>. Create a key, copy it once, and
store it as:

```dotenv
ARXIVSTREAM_MODELS__JINA_API_KEY=jina_...
ARXIVSTREAM_MODELS__JINA_V5_MODEL=jinaai/jina-embeddings-v5-omni-nano
ARXIVSTREAM_MODELS__JINA_V3_MODEL=jina-embeddings-v3
```

The application uses v5 omni-nano at 768 dimensions for Qdrant and v3 at 1024
dimensions for OpenSearch. Do not change either model without creating new
dimension-compatible indexes.

Verify the key:

```bash
curl -fsS https://api.jina.ai/v1/embeddings \
  -H "Authorization: Bearer $ARXIVSTREAM_MODELS__JINA_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"jina-embeddings-v3","task":"retrieval.query","input":["health check"]}' \
  >/dev/null
```

Official documentation: <https://jina.ai/embeddings/>.

## 9. OpenAI

1. Sign in at <https://platform.openai.com/>.
2. Create or select a project.
3. Configure project billing and usage limits.
4. In the project's **API Keys** settings, select **Create new secret key**.
5. Prefer a project/service-account key with restricted endpoint permissions.
6. Copy it immediately; the full secret is not shown again.

```dotenv
ARXIVSTREAM_OPENAI_API_KEY=sk-...
ARXIVSTREAM_MODELS__OPENAI_MODEL=gpt-4.1-mini
```

Verify without printing the secret:

```bash
curl -fsS https://api.openai.com/v1/models \
  -H "Authorization: Bearer $ARXIVSTREAM_OPENAI_API_KEY" \
  >/dev/null
```

Official project/key guidance:
<https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform>.

## 10. Amazon Bedrock and Guardrails

1. Open the Amazon Bedrock console in the same region as
   `ARXIVSTREAM_AWS__REGION`.
2. Confirm the selected foundation model is available to the account and
   region.
3. Under **Guardrails**, create a guardrail with the required content filters,
   denied topics, PII filters, and grounding checks.
4. Create a numbered Guardrail version for staging/production; use `DRAFT` only
   during development.
5. Copy the model ID, Guardrail ID, and version:

```dotenv
ARXIVSTREAM_MODELS__BEDROCK_MODEL_ID=anthropic.claude-3-5-sonnet-20241022-v2:0
ARXIVSTREAM_MODELS__BEDROCK_GUARDRAIL_ID=...
ARXIVSTREAM_MODELS__BEDROCK_GUARDRAIL_VERSION=1
```

The IAM identity or EKS workload role needs:

- `bedrock:InvokeModel`
- `bedrock:InvokeModelWithResponseStream`
- `bedrock:ApplyGuardrail` on the selected Guardrail

Official permissions:
<https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-permissions.html>.

## 11. Prefect and Airflow

Local Compose configures these automatically:

```dotenv
ARXIVSTREAM_ORCHESTRATION__API_URL=http://localhost:4200/api
ARXIVSTREAM_ORCHESTRATION__WORK_POOL=arxivstream
```

Inside Compose, `PREFECT_API_URL` points to
`http://prefect-server:4200/api`. Airflow receives the
`prefect_api` connection as `AIRFLOW_CONN_PREFECT_API`.

For Prefect Cloud, create a workspace and API key in Prefect Cloud, then set the
workspace API URL and `PREFECT_API_KEY` in the worker environment. Do not put a
Prefect Cloud key in Airflow DAG source.

## 12. Langfuse

1. Create a project in the desired Langfuse data region.
2. Go to **Project → Settings**.
3. Create or copy the project public and secret keys.

The Langfuse SDK reads its standard variables:

```dotenv
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://us.cloud.langfuse.com
```

The project-specific aliases may also be retained for secret mapping:

```dotenv
ARXIVSTREAM_TELEMETRY__LANGFUSE_PUBLIC_KEY=pk-lf-...
ARXIVSTREAM_TELEMETRY__LANGFUSE_SECRET_KEY=sk-lf-...
```

For current OTLP ingestion, Langfuse uses HTTP with Basic authentication built
from `public-key:secret-key`; the legacy ingestion API is being retired.

Verify:

```bash
curl -fsS -u "$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY" \
  "$LANGFUSE_HOST/api/public/projects" >/dev/null
```

Official docs: <https://langfuse.com/faq/all/where-are-langfuse-api-keys> and
<https://langfuse.com/integrations/native/opentelemetry>.

## 13. Logfire

1. Create/select a project at <https://logfire.pydantic.dev/>.
2. Open **Project Settings → Write tokens**.
3. Create a write token and set:

```dotenv
LOGFIRE_TOKEN=...
ARXIVSTREAM_TELEMETRY__LOGFIRE_TOKEN=...
```

`LOGFIRE_TOKEN` is the variable consumed automatically by the Logfire SDK. The
application uses `send_to_logfire="if-token-present"`, so local execution
continues without export when no token exists.

For interactive development you can instead authenticate the CLI:

```bash
uv run logfire auth
```

Official docs:
<https://logfire.pydantic.dev/docs/how-to-guides/create-write-tokens/>.

## 14. OpenTelemetry / Alloy

For the local stack:

```dotenv
ARXIVSTREAM_TELEMETRY__OTLP_ENDPOINT=http://alloy:4318
OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy:4318
OTEL_SERVICE_NAME=arxivstream
OTEL_RESOURCE_ATTRIBUTES=deployment.environment=development
```

For a managed collector, use its OTLP HTTP endpoint and secret headers. Do not
configure Logfire and a second global provider in a way that exports every span
twice.

## 15. Grafana Cloud

1. Create/select a Grafana Cloud stack.
2. Open the stack's **Connections** or telemetry-send configuration.
3. Record the Prometheus remote-write URL, Loki write URL, and stack username.
4. Create an access policy/service-account token scoped only to metrics and
   logs publishing. Grafana recommends service accounts/access-policy tokens
   rather than legacy stack API keys.

Kubernetes Alloy expects a `grafana-cloud` Secret containing:

```text
prometheus-url
loki-url
username
token
```

Equivalent variables used by Alloy are:

```dotenv
PROMETHEUS_REMOTE_WRITE_URL=...
LOKI_WRITE_URL=...
GRAFANA_CLOUD_USER=...
GRAFANA_CLOUD_TOKEN=...
```

Local Grafana credentials are unrelated:

```dotenv
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=change-me
```

## 16. Telegram

1. Open the verified <https://t.me/BotFather> account.
2. Send `/newbot`.
3. Choose a display name and a unique username ending in `bot`.
4. Copy the generated authentication token and store it securely.

```dotenv
TELEGRAM_BOT_TOKEN=123456789:...
```

Anyone with this token controls the bot. If exposed, use BotFather's `/token`
or revoke operation to rotate it.

Official docs: <https://core.telegram.org/bots/features#creating-a-new-bot>.

## 17. GitHub Actions and AWS deployment

Create a GitHub OIDC deploy role whose trust policy is restricted to this
repository, protected branch, and GitHub Environment. Configure:

```text
GitHub secret: AWS_DEPLOY_ROLE_ARN
GitHub variable: AWS_REGION
GitHub variable: AWS_ACCOUNT_ID
GitHub variable: EKS_CLUSTER
GitHub variable: ECR_REGISTRY
```

The workflow obtains short-lived AWS credentials; do not add
`AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` as repository secrets.

## 18. Test-run switches

These are not credentials. They deliberately enable network/container tests:

```dotenv
ARXIVSTREAM_BASE_URL=http://localhost:8000
ARXIVSTREAM_RUN_INTEGRATION=1
ARXIVSTREAM_RUN_E2E=1
ARXIVSTREAM_RUN_LIVE_EVALS=1
ARXIVSTREAM_RUN_LOAD=1
ARXIVSTREAM_ALLOW_NONLOCAL_TESTS=0
```

Enable them only against an environment you own.

## 19. Final validation

Check configuration without printing secrets:

```bash
uv run python scripts/test_connections.py
docker compose config --quiet
curl -fsS http://localhost:8000/api/v1/admin/telemetry/status
```

Search for unresolved placeholders:

```bash
rg '=$|change-me|ACCOUNT_ID|REGION|REPLACE_|example\.com' .env deployment
```

Rotate any credential that was pasted into chat, logs, screenshots, or source
control.
