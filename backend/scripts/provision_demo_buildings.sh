#!/usr/bin/env bash
# docker exec does not inherit the exports of all-in-one-start.sh.
set -euo pipefail
cd /app
export STORAGE_ROOT="${STORAGE_ROOT:-${GEOINTEL_STORAGE_ROOT:-/app/storage}}"
if [[ -z "${DATABASE_URL:-}" ]]; then
  db="${GEOINTEL_POSTGRES_DB:-${POSTGRES_DB:-geointel}}"
  user="${GEOINTEL_POSTGRES_USER:-${POSTGRES_USER:-geointel}}"
  password="${GEOINTEL_POSTGRES_PASSWORD:-${POSTGRES_PASSWORD:-geointel}}"  # repopulse:allow-secret (dev default; all-in-one-start.sh refuses it in production)
  export DATABASE_URL="postgresql+psycopg://${user}:${password}@127.0.0.1:5432/${db}"
fi
exec python -m scripts.provision_demo_buildings "$@"
