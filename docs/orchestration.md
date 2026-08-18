# Orchestration runtime requirements

Airflow 2.10 is the scheduling control plane and Prefect 3 is the execution
plane. They must run in separate Python environments: Airflow 2.10 pins
SQLAlchemy below 2, while the application and Prefect workers use SQLAlchemy 2.

## Compose requirements

- Build a dedicated Airflow 2.10.5 / Python 3.12 image using
  `airflow/requirements.txt` and the matching official Airflow constraints URL.
  Mount `airflow/dags` and make `src` importable; do not install the full
  application distribution into the Airflow environment.
- Create an Airflow HTTP connection named `prefect_api`. Set its host or
  `extra.api_url` to the internal Prefect API URL, including `/api`.
- Use a Prefect 3 server plus a one-shot registration container running
  `python prefect/deployments.py --work-pool arxivstream --pool-type process`.
- Start workers with
  `prefect worker start --pool arxivstream --limit 8 --with-healthcheck`.
  Expose the worker health port only to the internal health checker.
- Give Airflow and Prefect separate metadata databases. Persist Prefect results
  in shared durable storage; XCom contains only source references and run IDs.

## Kubernetes requirements

- Use separate Airflow scheduler/webserver and Prefect server/worker images,
  service accounts, secrets, databases, and network policies.
- Register a Kubernetes work pool and deployments as a pre-deploy Job. Pass the
  worker image to `prefect/deployments.py`; the image must contain application
  source and the `orchestration` extra.
- Configure readiness/liveness probes for the Prefect API health route and the
  worker `--with-healthcheck` endpoint. Add graceful termination long enough
  for workers to stop polling and finish or reschedule active runs.
- Set worker `--limit` and deployment concurrency together. Autoscale on queued
  work rather than CPU alone, and retain a PodDisruptionBudget for schedulers
  and active workers.
- Store the Airflow connection and Prefect API/auth settings in Secrets or
  ExternalSecrets. Restrict Airflow to Prefect control-plane endpoints; workers
  alone receive database, object-store, and index credentials.

The orchestration API router is intentionally mountable. The central app owner
must include `create_orchestration_router(...)` under `/api/v1` and close its
`PrefectApiClient` during lifespan shutdown.
