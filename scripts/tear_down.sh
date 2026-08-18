#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
APPLY=false
DELETE_VOLUMES=false

for arg in "$@"; do
  case "$arg" in
    --apply) APPLY=true ;;
    --volumes) DELETE_VOLUMES=true ;;
    -h|--help) echo "Usage: $0 [--apply] [--volumes]"; exit 0 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

cmd=(docker compose down --remove-orphans)
$DELETE_VOLUMES && cmd+=(--volumes)
if ! $APPLY; then
  printf 'DRY RUN: '; printf '%q ' "${cmd[@]}"; printf '\n'
  echo "Pass --apply to execute. --volumes permanently removes local data."
  exit 0
fi
"${cmd[@]}"
