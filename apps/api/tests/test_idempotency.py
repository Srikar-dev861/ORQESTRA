"""Idempotency-Key deduplication (PDF minimum test 3), without a database.

Three layers keep a retried trigger from doing work twice:
1. Trigger: a partial unique index plus INSERT ... ON CONFLICT DO NOTHING makes one run per key,
   and resolve_duplicate decides between replay (same body) and 409 (different body).
2. Webhook node: every outbound call carries Idempotency-Key "<run_id>:<node_id>", identical on every
   retry, so the receiving system can drop duplicates.
3. Task node: re-executing the node on resume reuses its task instead of creating a second one.
The concurrent-insert race itself is covered against real Postgres in test_integration.py.
"""
import re
from pathlib import Path

import pytest
from langgraph.types import Command

from app.core.errors import AppError
from app.triggers.idempotency import FINISHED, request_hash, resolve_duplicate, validate_key

from .fakes import FakeDeps
from .test_traversal import USER, compile_, definition, start

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial.sql"


# ---------- trigger-level dedup rules ----------
def test_same_body_replays_the_earlier_run():
    h = request_hash(b'{"ticket_id":"T-1"}')
    assert resolve_duplicate(h, request_hash(b'{"ticket_id":"T-1"}'), "queued") == 202
    for status in FINISHED:
        assert resolve_duplicate(h, h, status) == 200


def test_different_body_under_same_key_is_refused():
    with pytest.raises(AppError) as e:
        resolve_duplicate(request_hash(b'{"ticket_id":"T-1"}'), request_hash(b'{"ticket_id":"T-2"}'), "succeeded")
    assert e.value.status == 409 and e.value.code == "idempotency_conflict"


def test_hash_is_over_exact_bytes():
    # The signature covers the raw bytes, so the dedup hash does too: reformatted JSON is a different request.
    assert request_hash(b'{"a":1}') != request_hash(b'{"a": 1}')
    assert request_hash(b'{"a":1}') == request_hash(b'{"a":1}')


@pytest.mark.parametrize("key", [None, "k", "T-2001", "x" * 128])
def test_valid_keys(key):
    assert validate_key(key) == key


@pytest.mark.parametrize("key", ["", "x" * 129])
def test_invalid_keys(key):
    with pytest.raises(AppError) as e:
        validate_key(key)
    assert e.value.status == 400 and e.value.code == "invalid_idempotency_key"


def test_database_enforces_one_run_per_key():
    sql = re.sub(r"\s+", " ", MIGRATION.read_text())
    assert ("CREATE UNIQUE INDEX ON app.workflow_runs (tenant_id, workflow_id, idempotency_key) "
            "WHERE idempotency_key IS NOT NULL") in sql


# ---------- node-level dedup ----------
async def test_webhook_retries_reuse_one_idempotency_key():
    calls = iter([ConnectionError("reset"), {"status_code": 503, "body": {}}, {"status_code": 200, "body": {}}])
    d = FakeDeps(http=lambda *a: next(calls))
    await start(compile_(definition(attempts=3)), d, {"priority": "high", "id": 1, "owner": USER})
    keys = [r["headers"]["Idempotency-Key"] for r in d.requests if r["url"].startswith("https://example.com/t/")]
    assert len(keys) == 3 and set(keys) == {f"{d.run_id}:call"}


async def test_resumed_task_node_creates_one_task():
    d = FakeDeps()
    g = compile_(definition())
    cfg, _ = await start(g, d, {"priority": "high", "id": 2, "owner": USER})
    first = d.tasks["approve"]["id"]
    await g.ainvoke(Command(resume={"outcome": "completed", "form": {}}), cfg)
    assert len(d.tasks) == 1 and d.tasks["approve"]["id"] == first
