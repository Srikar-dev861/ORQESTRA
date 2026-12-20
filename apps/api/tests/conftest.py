"""Lets the unit tests run on a fresh clone with no .env and no running services.

Settings need database URLs and secrets at import time. When neither the environment nor the
repo-root .env provides them, fill in local-dev placeholders. Nothing connects at import, so the
unit tests (conditions, traversal, idempotency) run anywhere; the integration and AI tests skip
themselves when the API is not up.
"""
import os
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

if not _ENV_FILE.exists():
    for k, v in {
        "DATABASE_URL_MIGRATOR": "postgresql+psycopg://migrator:migrator_dev@localhost:5432/mint",
        "DATABASE_URL_APP": "postgresql+psycopg://app_rw:app_dev@localhost:5432/mint",
        "DATABASE_URL_PLATFORM": "postgresql+psycopg://platform_rw:platform_dev@localhost:5432/mint",
        "DATABASE_URL_LG": "postgresql://lg_rw:lg_dev@localhost:5432/mint",
        "JWT_SECRET": "unit-test-only-jwt-secret-not-for-real-use",
        "SECRETS_KEYS": "Zm9yLXVuaXQtdGVzdHMtb25seS0zMi1ieXRlcy1rZXk=",
    }.items():
        os.environ.setdefault(k, v)
