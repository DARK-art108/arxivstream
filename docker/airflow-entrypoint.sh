#!/usr/bin/env bash
set -euo pipefail

airflow db migrate
airflow users create \
  --username "${AIRFLOW_ADMIN_USER:-admin}" \
  --password "${AIRFLOW_ADMIN_PASSWORD:-admin}" \
  --firstname Local --lastname Admin \
  --role Admin --email "${AIRFLOW_ADMIN_EMAIL:-admin@localhost}" 2>/dev/null || true
exec airflow standalone
