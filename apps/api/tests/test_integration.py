"""Integration tests against the real stack: Postgres (RLS), Redis, the running API and worker.

Prerequisites: API on PUBLIC_BASE_URL, worker running, and `python -m app.seed` done (it writes
demo-secrets.json). Skipped automatically when the API is not reachable.
Tests that need deterministic timing call the executor in-process and record task decisions
directly in the database, so no worker job races them.
"""
import asyncio
import datetime as dt
import hashlib
import hmac
import json
import time
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from arq import Retry
from sqlalchemy import select, text, update

from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.models import HumanTask, NodeRun, Tenant, WorkflowRun
from app.runtime import run_job
from app.runtime.deps import Fenced, RunDeps

S = get_settings()
API = S.public_base_url.rstrip("/") + "/api"
SECRETS_FILE = Path(__file__).resolve().parents[1] / "demo-secrets.json"


def _api_up() -> bool:
    try:
        return httpx.get(S.public_base_url + "/api/health", timeout=2).status_code < 500 and SECRETS_FILE.exists()
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="API not running or seed not done")
DEMO = json.loads(SECRETS_FILE.read_text()) if SECRETS_FILE.exists() else {}


# ---------- helpers ----------

async def login(c: httpx.AsyncClient, slug: str, email: str) -> dict:
    r = await c.post(f"{API}/auth/login", json={"org_slug": slug, "email": email, "password": "Passw0rd!"})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def platform(c: httpx.AsyncClient) -> dict:
    r = await c.post(f"{API}/platform/auth/login", json={"email": S.seed_platform_email, "password": S.seed_platform_password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def signed(secret: str, payload: dict, key: str | None = None, sync: bool = False) -> tuple[bytes, dict]:
    body = json.dumps(payload).encode()
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    h = {"Content-Type": "application/json", "X-Signature": f"t={ts},v1={sig}"}
    if key:
        h["Idempotency-Key"] = key
    if sync:
        h["X-Mode"] = "sync"
    return body, h


async def trigger(c, url, secret, payload, key=None, sync=False) -> httpx.Response:
    body, h = signed(secret, payload, key, sync)
    return await c.post(url, content=body, headers=h)


async def tenant_id(slug: str) -> uuid.UUID:
    async with tenant_session(None, platform=True) as s:
        return (await s.execute(select(Tenant.id).where(Tenant.slug == slug))).scalar_one()


async def run_row(tid, run_id) -> WorkflowRun:
    async with tenant_session(tid) as s:
        return (await s.execute(select(WorkflowRun).where(WorkflowRun.id == uuid.UUID(str(run_id))))).scalar_one()


async def wait_status(tid, run_id, *want, timeout=20.0) -> str:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        st = (await run_row(tid, run_id)).status
        if st in want:
            return st
        await asyncio.sleep(0.3)
    raise AssertionError(f"run {run_id} stuck in {st}, wanted {want}")


async def open_task(tid, run_id) -> HumanTask:
    async with tenant_session(tid) as s:
        return (await s.execute(select(HumanTask).where(HumanTask.run_id == uuid.UUID(str(run_id))))).scalar_one()


async def decide_in_db(tid, task_id, outcome="completed", form=None) -> None:
    """Record a decision without enqueueing a resume job, so the test controls who resumes."""
    async with tenant_session(tid) as s:
        await s.execute(update(HumanTask).where(HumanTask.id == task_id).values(
            status=outcome, completed_by=uuid.UUID(DEMO["acme"]["asha_id"]), form_data=form or {"reason": "integration test", "severity": "high"},
            completed_at=dt.datetime.now(dt.UTC), updated_at=dt.datetime.now(dt.UTC)))


async def node_attempts(tid, run_id, node_id) -> int:
    async with tenant_session(tid) as s:
        return len((await s.execute(select(NodeRun).where(NodeRun.run_id == uuid.UUID(str(run_id)), NodeRun.node_id == node_id))).all())


async def paused_escalation(c) -> tuple[uuid.UUID, str]:
    """A fresh 'Ticket escalation' run paused on Asha's approval task."""
    a = DEMO["acme"]
    r = await trigger(c, a["ticket_escalation"], a["secret"], {"ticket_id": f"IT-{uuid.uuid4().hex[:6]}", "priority": "high",
                                                                "tier": "pro", "customer": "Test", "owner_id": a["asha_id"]})
    assert r.status_code == 202, r.text
    tid = await tenant_id("acme")
    await wait_status(tid, r.json()["run_id"], "paused")
    return tid, r.json()["run_id"]


@pytest.fixture
async def c():
    async with httpx.AsyncClient(timeout=40) as client:
        yield client


# ---------- tenant isolation ----------

async def test_rls_without_tenant_context_sees_nothing():
    async with tenant_session(None) as s:
        assert (await s.execute(text("SELECT count(*) FROM app.workflows"))).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM app.users"))).scalar() == 0
    async with tenant_session(await tenant_id("acme")) as s:
        assert (await s.execute(text("SELECT count(*) FROM app.workflows"))).scalar() > 0


async def test_rls_blocks_cross_tenant_reads_and_writes():
    acme, globex = await tenant_id("acme"), await tenant_id("globex")
    async with tenant_session(globex) as s:
        assert (await s.execute(text("SELECT count(*) FROM app.workflows WHERE tenant_id = :t"), {"t": acme})).scalar() == 0
    with pytest.raises(Exception, match="row-level security"):
        async with tenant_session(globex) as s:
            await s.execute(text("INSERT INTO app.task_types (tenant_id, name, field_schema) VALUES (:t, 'evil', '[]')"), {"t": acme})


async def test_runtime_role_cannot_delete():
    with pytest.raises(Exception, match="permission denied"):
        async with tenant_session(await tenant_id("acme")) as s:
            await s.execute(text("DELETE FROM app.audit_log"))


async def test_cross_tenant_api_returns_404(c):
    A, G = await login(c, "acme", "admin@acme.test"), await login(c, "globex", "admin@globex.test")
    wf = (await c.get(f"{API}/workflows", headers=A)).json()[0]
    assert (await c.get(f"{API}/workflows/{wf['id']}", headers=G)).status_code == 404
    assert (await c.put(f"{API}/workflows/{wf['id']}/draft", headers=G, json={"definition": {}})).status_code in (404, 422)
    run = (await c.get(f"{API}/runs", headers=A)).json()["items"][0]
    assert (await c.get(f"{API}/runs/{run['id']}", headers=G)).status_code == 404
    acme_ids = {w["id"] for w in (await c.get(f"{API}/workflows", headers=A)).json()}
    assert not acme_ids & {w["id"] for w in (await c.get(f"{API}/workflows", headers=G)).json()}


async def test_org_admin_cannot_create_super_admin(c):
    A = await login(c, "acme", "admin@acme.test")
    r = await c.post(f"{API}/users", headers=A, json={"email": f"x{uuid.uuid4().hex[:5]}@acme.test", "display_name": "X",
                                                      "password": "Passw0rd!", "role": "super_admin"})
    assert r.status_code == 422
    assert (await c.get(f"{API}/platform/tenants", headers=A)).status_code in (401, 403)


# ---------- triggers ----------

async def test_bad_signature_rejected(c):
    a = DEMO["acme"]
    body, h = signed("wrong-secret", {"priority": "low"})
    assert (await c.post(a["ticket_escalation"], content=body, headers=h)).status_code == 401


async def test_concurrent_same_key_creates_one_run(c):
    a, key = DEMO["acme"], f"it-{uuid.uuid4()}"
    payload = {"ticket_id": "IT-dup", "priority": "low", "tier": "free"}
    rs = await asyncio.gather(*[trigger(c, a["ticket_escalation"], a["secret"], payload, key) for _ in range(6)])
    assert all(r.status_code in (200, 202) for r in rs), [r.text for r in rs]
    assert len({r.json()["run_id"] for r in rs}) == 1
    other = await trigger(c, a["ticket_escalation"], a["secret"], {**payload, "ticket_id": "IT-different"}, key)
    assert other.status_code == 409


async def test_sync_trigger_returns_result(c):
    a = DEMO["acme"]
    r = await trigger(c, a["ticket_escalation"], a["secret"], {"ticket_id": "IT-sync", "priority": "low", "tier": "free"}, sync=True)
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text


async def test_ssrf_destination_blocked_and_branch_not_taken(c):
    g = DEMO["globex"]
    r = await trigger(c, g["blocked_destination"], g["secret"], {"note": "it"}, sync=True)
    body = r.json()
    assert body["status"] == "failed"
    run = await run_row(await tenant_id("globex"), body["run_id"])
    assert run.error["code"] == "ssrf_blocked"
    assert await node_attempts(run.tenant_id, run.id, "never") == 0


# ---------- tasks ----------

async def test_concurrent_completes_decide_once(c):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    asha = await login(c, "acme", "asha@acme.test")
    form = {"form_data": {"reason": "race", "severity": "low"}}
    rs = await asyncio.gather(c.post(f"{API}/tasks/{task.id}/complete", headers=asha, json=form),
                              c.post(f"{API}/tasks/{task.id}/reject", headers=asha, json={"comment": "race"}))
    assert sorted(r.status_code for r in rs) == [200, 409], [r.text for r in rs]
    assert await wait_status(tid, run_id, "succeeded") == "succeeded"


async def test_only_assignee_can_decide_and_form_is_validated(c):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    ravi, asha = await login(c, "acme", "ravi@acme.test"), await login(c, "acme", "asha@acme.test")
    ok_form = {"form_data": {"reason": "x", "severity": "low"}}
    assert (await c.post(f"{API}/tasks/{task.id}/complete", headers=ravi, json=ok_form)).status_code in (403, 404)
    assert (await c.post(f"{API}/tasks/{task.id}/complete", headers=asha, json={"form_data": {"severity": "nope"}})).status_code == 422
    assert (await c.post(f"{API}/tasks/{task.id}/reject", headers=asha, json={})).status_code == 200
    assert await wait_status(tid, run_id, "succeeded") == "succeeded"
    assert await node_attempts(tid, run_id, "notify_declined") == 1


async def test_file_upload_checks_content_and_size(c):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    asha = await login(c, "acme", "asha@acme.test")
    url = f"{API}/tasks/{task.id}/files"
    exe_as_pdf = await c.post(url, params={"filename": "report.pdf"}, content=b"MZ\x90\x00" + b"\x00" * 200, headers=asha)
    assert exe_as_pdf.status_code == 415
    big = await c.post(url, params={"filename": "big.txt"}, content=b"a" * (5 * 1024 * 1024 + 1), headers=asha)
    assert big.status_code == 413
    good = await c.post(url, params={"filename": "notes.txt"}, content=b"all good", headers=asha)
    assert good.status_code in (200, 201), good.text


# ---------- execution recovery ----------

async def test_stale_epoch_cannot_write():
    tid = await tenant_id("acme")
    async with tenant_session(tid) as s:
        run = (await s.execute(select(WorkflowRun).where(WorkflowRun.status == "succeeded"))).scalars().first()
    stale = RunDeps(tid, run.id, run.claim_epoch)  # run is not 'running' any more
    with pytest.raises(Fenced):
        await stale.check_fence("any")
    with pytest.raises(Fenced):
        await stale.node_started("x", "webhook", 1, {})


async def test_advisory_lock_blocks_second_executor(c):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    run = await run_row(tid, run_id)
    holder = await run_job.lg_connect()
    try:
        await holder.execute("SELECT pg_advisory_lock(hashtext(%s))", (run.lg_thread_id,))
        await decide_in_db(tid, task.id)
        # A fresh executor refuses; a resume job is retried instead (paused-before-decided race, A6-6).
        assert await run_job.execute(tid, run.id) == "another worker holds this run"
        with pytest.raises(Retry):
            await run_job.execute(tid, run.id, is_resume=True, job_try=1)
        assert (await run_row(tid, run_id)).status == "paused"
    finally:
        await holder.close()
    assert await run_job.execute(tid, run.id, is_resume=True, job_try=2) in ("succeeded", "nothing to do")
    assert await wait_status(tid, run_id, "succeeded") == "succeeded"


async def test_duplicate_resume_jobs_run_the_branch_once(c):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    await decide_in_db(tid, task.id)
    rid = uuid.UUID(run_id)
    results = await asyncio.gather(*[run_job.execute(tid, rid, is_resume=False) for _ in range(4)])
    assert results.count("succeeded") == 1, results
    assert await node_attempts(tid, run_id, "escalate") == 1
    assert await node_attempts(tid, run_id, "approve") == 1


async def test_suspended_run_resumes_from_checkpoint_only_after_reactivation(c, monkeypatch):
    tid, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    await decide_in_db(tid, task.id)
    P = await platform(c)

    original = RunDeps.check_fence
    async def suspend_then_check(self, node_id):
        async with tenant_session(None, platform=True) as s:
            await s.execute(update(Tenant).where(Tenant.id == tid).values(status="suspended"))
        return await original(self, node_id)
    monkeypatch.setattr(RunDeps, "check_fence", suspend_then_check)
    try:
        assert await run_job.execute(tid, uuid.UUID(run_id), is_resume=True) == "suspended"
    finally:
        monkeypatch.setattr(RunDeps, "check_fence", original)
    assert (await run_row(tid, run_id)).status == "suspended"

    # While suspended: users are locked out and the sweeper leaves the run alone.
    r = await c.post(f"{API}/auth/login", json={"org_slug": "acme", "email": "asha@acme.test", "password": "Passw0rd!"})
    assert r.status_code in (401, 403)
    await asyncio.sleep(1.5)
    assert (await run_row(tid, run_id)).status == "suspended"

    assert (await c.post(f"{API}/platform/tenants/{tid}/reactivate", headers=P)).status_code == 200
    assert await wait_status(tid, run_id, "succeeded", timeout=30) == "succeeded"
    assert await node_attempts(tid, run_id, "approve") == 1  # the task was not re-created
    assert await node_attempts(tid, run_id, "escalate") == 1


async def test_tenant_rate_limit_returns_429(c):
    g, P = DEMO["globex"], await platform(c)
    gid = await tenant_id("globex")
    await c.patch(f"{API}/platform/tenants/{gid}", headers=P, json={"rate_limit_per_min": 3})
    try:
        codes = [(await trigger(c, g["large_payment_review"], g["secret"], {"payment_id": f"RL{i}", "amount": 1, "country": "FR"})).status_code
                 for i in range(6)]
        assert 429 in codes, codes
    finally:
        await c.patch(f"{API}/platform/tenants/{gid}", headers=P, json={"rate_limit_per_min": 60})


# ---------- parallel branches, run quota, checkpoint retention ----------

async def node_status(tid, run_id, node_id) -> str | None:
    async with tenant_session(tid) as s:
        rows = (await s.execute(select(NodeRun.status).where(NodeRun.run_id == uuid.UUID(str(run_id)), NodeRun.node_id == node_id)
                                .order_by(NodeRun.attempt.desc()))).scalars().all()
    return rows[0] if rows else None


async def wait_node(tid, run_id, node_id, want="succeeded", timeout=20.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if await node_status(tid, run_id, node_id) == want:
            return
        await asyncio.sleep(0.3)
    raise AssertionError(f"{node_id} never reached {want}")


async def test_parallel_branches_pause_and_resume_independently(c):
    a = DEMO["acme"]
    r = await trigger(c, a["deal_kickoff"], a["secret"], {"deal_id": f"D-{uuid.uuid4().hex[:6]}", "customer": "T", "value": 1})
    assert r.status_code == 202, r.text
    tid, run_id = await tenant_id("acme"), r.json()["run_id"]
    await wait_status(tid, run_id, "paused")
    async with tenant_session(tid) as s:
        tasks = {t.node_id: t for t in (await s.execute(select(HumanTask).where(HumanTask.run_id == uuid.UUID(run_id)))).scalars()}
    assert set(tasks) == {"legal_review", "finance_review"}  # both branches paused at once
    assert await node_status(tid, run_id, "update_crm") == "succeeded"  # the branch with no task did not wait

    asha, ravi = await login(c, "acme", "asha@acme.test"), await login(c, "acme", "ravi@acme.test")
    ok = await c.post(f"{API}/tasks/{tasks['legal_review'].id}/complete", headers=asha, json={"form_data": {"notes": "fine"}})
    assert ok.status_code == 200, ok.text
    await wait_node(tid, run_id, "contract_out")  # legal's branch moved on while finance still waits
    assert (await run_row(tid, run_id)).status == "paused"
    assert await node_status(tid, run_id, "invoice") is None

    rej = await c.post(f"{API}/tasks/{tasks['finance_review'].id}/reject", headers=ravi, json={"comment": "credit first"})
    assert rej.status_code == 200, rej.text
    assert await wait_status(tid, run_id, "succeeded") == "succeeded"
    assert await node_status(tid, run_id, "credit_check") == "succeeded" and await node_status(tid, run_id, "invoice") is None
    assert await node_attempts(tid, run_id, "legal_review") == 1 and await node_attempts(tid, run_id, "contract_out") == 1


async def test_tenant_run_quota_defers_extra_runs(c):
    P, tid = await platform(c), await tenant_id("acme")
    _, run_id = await paused_escalation(c)
    task = await open_task(tid, run_id)
    await decide_in_db(tid, task.id)
    async with tenant_session(tid) as s:
        other = (await s.execute(select(WorkflowRun).where(WorkflowRun.status == "succeeded"))).scalars().first()
        await s.execute(update(WorkflowRun).where(WorkflowRun.id == other.id).values(status="running"))
    assert (await c.patch(f"{API}/platform/tenants/{tid}", headers=P, json={"max_concurrent_runs": 1})).status_code == 200
    try:
        with pytest.raises(Retry):  # the tenant's one slot is busy: the resume waits instead of running
            await run_job.execute(tid, uuid.UUID(run_id), is_resume=True, job_try=1)
        assert (await run_row(tid, run_id)).status == "paused"
    finally:
        async with tenant_session(tid) as s:
            await s.execute(update(WorkflowRun).where(WorkflowRun.id == other.id).values(status="succeeded"))
        await c.patch(f"{API}/platform/tenants/{tid}", headers=P, json={"max_concurrent_runs": 10})
    assert await run_job.execute(tid, uuid.UUID(run_id), is_resume=True, job_try=2) in ("succeeded", "nothing to do")
    assert await wait_status(tid, run_id, "succeeded") == "succeeded"


async def test_checkpoint_retention_keeps_paused_runs_and_history(c):
    from app.runtime.sweeper import prune_checkpoints
    tid, paused_id = await paused_escalation(c)
    paused, finished = await run_row(tid, paused_id), None
    async with tenant_session(tid) as s:
        finished = (await s.execute(select(WorkflowRun).where(WorkflowRun.status == "succeeded"))).scalars().first()

    async def threads() -> set[str]:
        conn = await run_job.lg_connect()
        try:
            return {r["thread_id"] for r in await (await conn.execute("SELECT DISTINCT thread_id FROM checkpoints")).fetchall()}
        finally:
            await conn.close()

    assert paused.lg_thread_id in await threads()
    assert await prune_checkpoints(days=0) >= 1
    left = await threads()
    assert paused.lg_thread_id in left and finished.lg_thread_id not in left
    admin = await login(c, "acme", "admin@acme.test")
    detail = await c.get(f"{API}/runs/{finished.id}", headers=admin)
    assert detail.status_code == 200 and detail.json()["nodes"]  # step history survives retention
