#!/bin/sh
# Start command for hosted deploys (Railway). Docker Compose sets its own commands and ignores this.
# ROLE=worker runs the job worker; anything else migrates and serves the API.
# The API binds "::" so it is reachable over Railway's private (IPv6) network as well as IPv4.
set -e
if [ "$ROLE" = "worker" ]; then
  exec arq app.runtime.worker.WorkerSettings
fi
alembic upgrade head
# SEED_ON_BOOT=1 loads the demo data once the API is up (set it for one deploy, then remove it).
if [ "$SEED_ON_BOOT" = "1" ]; then
  (sleep 15 && python -m app.seed --with-runs) &
fi
exec uvicorn app.main:app --host :: --port "${PORT:-8000}"
