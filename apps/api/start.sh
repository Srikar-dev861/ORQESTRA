#!/bin/sh
# Start command for hosted deploys (Railway). Docker Compose sets its own commands and ignores this.
# ROLE=worker runs the job worker; anything else migrates and serves the API.
# The API binds "::" so it is reachable over Railway's private (IPv6) network as well as IPv4.
set -e
if [ "$ROLE" = "worker_test" ]; then
  # One-off test run on a deployed stack: the worker keeps running while the suite runs beside it.
  # Seed is idempotent; it refreshes demo-secrets.json, which the integration tests read.
  arq app.runtime.worker.WorkerSettings &
  python -m app.seed
  uv pip install --python /opt/venv/bin/python 'pytest>=9' 'pytest-asyncio>=1.5'
  status=0
  python -m pytest -q -p no:cacheprovider || status=$?
  echo "ORQESTRA TESTS EXIT CODE: $status"
  wait
fi
if [ "$ROLE" = "worker" ]; then
  exec arq app.runtime.worker.WorkerSettings
fi
alembic upgrade head
# SEED_ON_BOOT=1 loads the demo data once the API is up (set it for one deploy, then remove it).
if [ "$SEED_ON_BOOT" = "1" ]; then
  (sleep 15 && python -m app.seed --with-runs) &
fi
exec uvicorn app.main:app --host :: --port "${PORT:-8000}"
