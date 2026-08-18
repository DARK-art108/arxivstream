#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

command -v docker >/dev/null || { echo "docker is required" >&2; exit 1; }
docker compose config --quiet
docker compose up -d --build --wait
python3 scripts/test_connections.py
