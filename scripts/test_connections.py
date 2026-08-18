#!/usr/bin/env python3
import json
import os
import sys
import time
import urllib.error
import urllib.request

ENDPOINTS = {
    "api": os.getenv("API_HEALTH_URL", "http://localhost:8000/api/v1/health"),
    "prefect": os.getenv("PREFECT_HEALTH_URL", "http://localhost:4200/api/health"),
    "airflow": os.getenv("AIRFLOW_HEALTH_URL", "http://localhost:8080/health"),
    "opensearch": os.getenv("OPENSEARCH_HEALTH_URL", "http://localhost:9200/_cluster/health"),
    "dashboards": os.getenv("DASHBOARDS_HEALTH_URL", "http://localhost:5601/api/status"),
    "qdrant": os.getenv("QDRANT_HEALTH_URL", "http://localhost:6333/readyz"),
}


def check(name: str, url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            body = response.read(256).decode(errors="replace")
            return response.status < 400, body
    except (urllib.error.URLError, TimeoutError) as exc:
        return False, str(exc)


def main() -> int:
    retries = int(os.getenv("CONNECTION_RETRIES", "12"))
    pending = dict(ENDPOINTS)
    for attempt in range(1, retries + 1):
        for name, url in list(pending.items()):
            ok, detail = check(name, url)
            if ok:
                print(json.dumps({"service": name, "status": "ok", "url": url}))
                del pending[name]
            elif attempt == retries:
                print(
                    json.dumps({"service": name, "status": "failed", "url": url, "error": detail}),
                    file=sys.stderr,
                )
        if not pending:
            return 0
        time.sleep(min(attempt, 5))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
