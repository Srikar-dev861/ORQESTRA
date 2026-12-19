"""API trigger (A5-3 order): size, IP limit, token lookup, HMAC with timestamp window,
tenant limit, idempotent insert, enqueue, respond (async 202 or sync wait up to 25 s)."""
import asyncio
import hmac
import json
import time
import uuid

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from ..core.config import get_settings
from ..core.crypto import decrypt
from ..core.db import AppSession, tenant_session
from ..core.deps import client_ip
from ..core.errors import AppError
from ..core.models import TenantSecret, WorkflowRun
from ..core.redis import fixed_window, get_redis
from ..core.security import sha256_hex, sign_payload
from ..runtime.queue import enqueue

router = APIRouter(prefix="/hooks", tags=["trigger"])
SIGNATURE_WINDOW = 300
_waiters = 0


def _parse_sig(header: str | None) -> tuple[int, str]:
    try:
        parts = dict(p.strip().split("=", 1) for p in (header or "").split(","))
        return int(parts["t"]), parts["v1"]
    except (ValueError, KeyError):
        raise AppError(401, "invalid_signature", "X-Signature header must look like t=<unix seconds>,v1=<hex hmac>")


async def _lookup(token: str) -> dict:
    async with AppSession() as s:
        row = (await s.execute(text("SELECT * FROM app.lookup_trigger(:t)"), {"t": token})).mappings().first()
    if row is None or row["is_deleted"] or row["workflow_status"] == "archived":
        raise AppError(404, "not_found", "unknown trigger URL")
    if row["tenant_status"] != "active":
        raise AppError(403, "tenant_inactive", "organisation is not active")
    return dict(row)


async def _verify(tenant_id: uuid.UUID, ts: int, sig: str, body: bytes) -> str:
    if abs(time.time() - ts) > SIGNATURE_WINDOW:
        raise AppError(401, "invalid_signature", "signature timestamp is outside the 5-minute window")
    async with tenant_session(tenant_id) as s:
        sec = (await s.execute(select(TenantSecret).where(TenantSecret.purpose == "inbound_signing"))).scalar_one()
    if sec.value_enc and hmac.compare_digest(sign_payload(decrypt(sec.value_enc), ts, body), sig):
        return "current"
    import datetime as dt
    if sec.previous_value_enc and sec.previous_valid_until and sec.previous_valid_until > dt.datetime.now(dt.UTC) \
            and hmac.compare_digest(sign_payload(decrypt(sec.previous_value_enc), ts, body), sig):
        return "previous"
    raise AppError(401, "invalid_signature", "signature does not match")


def _run_body(run: WorkflowRun, base: str, token: str) -> dict:
    return {"run_id": str(run.id), "status": run.status, "output": run.output, "error": run.error,
            "status_url": f"{base}/api/hooks/{token}/runs/{run.id}"}


@router.post("/{token}", responses={202: {"description": "accepted"}, 200: {"description": "finished (sync mode)"}})
async def trigger(token: str, request: Request, x_signature: str | None = Header(None),
                  idempotency_key: str | None = Header(None), x_mode: str | None = Header(None)):
    st = get_settings()
    body = await request.body()
    if len(body) > st.trigger_max_body_bytes:
        raise AppError(413, "payload_too_large", "payload is larger than 256 KB")
    ip = client_ip(request, st.trusted_proxy_list)
    ok, retry = await fixed_window(f"ip:{ip}", st.ip_rate_limit_per_min)
    if not ok:
        raise AppError(429, "rate_limited", "too many requests from this address", headers={"Retry-After": str(retry)})

    wf = await _lookup(token)
    ts, sig = _parse_sig(x_signature)
    signed_with = await _verify(wf["tenant_id"], ts, sig, body)

    ok, retry = await fixed_window(f"tenant:{wf['tenant_id']}", wf["rate_limit_per_min"])
    if not ok:
        raise AppError(429, "rate_limited", "organisation trigger rate limit exceeded", headers={"Retry-After": str(retry)})
    if not wf["live_version_id"]:
        raise AppError(409, "not_published", "workflow has no published version")
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise AppError(400, "invalid_json", "body must be a JSON object")
    if not isinstance(payload, dict):
        raise AppError(400, "invalid_json", "body must be a JSON object")
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 128):
        raise AppError(400, "invalid_idempotency_key", "Idempotency-Key must be 1 to 128 characters")
    mode = "sync" if (x_mode or request.query_params.get("mode", "")).lower() == "sync" else "async"
    try:
        await get_redis().ping()
    except Exception:
        raise AppError(503, "queue_unavailable", "queue is unavailable, retry later", headers={"Retry-After": "5"})

    req_hash = sha256_hex(body)
    run_id = uuid.uuid4()
    async with tenant_session(wf["tenant_id"]) as s:
        inserted = (await s.execute(text(
            "INSERT INTO app.workflow_runs (id, tenant_id, workflow_id, workflow_version_id, mode, source_ip, user_agent, "
            "signed_with, idempotency_key, request_hash, trigger_payload, lg_thread_id) "
            "VALUES (:id, :t, :w, :v, :m, CAST(:ip AS inet), :ua, :sw, :k, :h, CAST(:p AS jsonb), :th) "
            "ON CONFLICT (tenant_id, workflow_id, idempotency_key) WHERE idempotency_key IS NOT NULL DO NOTHING RETURNING id"),
            {"id": run_id, "t": wf["tenant_id"], "w": wf["workflow_id"], "v": wf["live_version_id"], "m": mode, "ip": ip,
             "ua": request.headers.get("user-agent", "")[:300], "sw": signed_with, "k": idempotency_key, "h": req_hash,
             "p": json.dumps(payload), "th": f"run-{run_id}"})).first()
        if inserted is None:
            existing = (await s.execute(select(WorkflowRun).where(WorkflowRun.workflow_id == wf["workflow_id"],
                                                                  WorkflowRun.idempotency_key == idempotency_key))).scalar_one()
            if existing.request_hash != req_hash:
                raise AppError(409, "idempotency_conflict", "this Idempotency-Key was already used with a different body")
            return JSONResponse(_run_body(existing, st.public_base_url, token), status_code=200 if existing.status in
                                ("succeeded", "failed", "cancelled", "paused") else 202, headers={"Idempotent-Replay": "true"})
    await enqueue("run_workflow", str(wf["tenant_id"]), str(run_id), _job_id=f"run:{run_id}")

    if mode == "sync":
        run = await _wait(wf["tenant_id"], run_id, st.sync_wait_seconds, st.sync_max_waiters)
        if run and run.status in ("succeeded", "failed", "cancelled", "paused"):
            return JSONResponse(_run_body(run, st.public_base_url, token), status_code=200)
    return JSONResponse({"run_id": str(run_id), "status": "queued",
                         "status_url": f"{st.public_base_url}/api/hooks/{token}/runs/{run_id}"}, status_code=202)


async def _read(tenant_id, run_id) -> WorkflowRun | None:
    async with tenant_session(tenant_id) as s:
        return (await s.execute(select(WorkflowRun).where(WorkflowRun.id == run_id))).scalar_one_or_none()


async def _wait(tenant_id, run_id, seconds: float, cap: int) -> WorkflowRun | None:
    """Postgres read loop with a 1 s Redis BLPOP poke (A5-6): a missed wake-up costs at most 1 s."""
    global _waiters
    if _waiters >= cap:
        return None
    _waiters += 1
    try:
        deadline = time.monotonic() + seconds
        r = get_redis()
        while True:
            run = await _read(tenant_id, run_id)
            if run is None or run.status in ("succeeded", "failed", "cancelled", "paused") or time.monotonic() >= deadline:
                return run
            try:
                await r.blpop([f"run:wake:{run_id}"], timeout=1)
            except Exception:
                await asyncio.sleep(1)
    finally:
        _waiters -= 1


@router.get("/{token}/runs/{run_id}")
async def run_status(token: str, run_id: uuid.UUID, request: Request, x_signature: str | None = Header(None)):
    """Status for external callers, signed like a trigger request with an empty body."""
    st = get_settings()
    ip = client_ip(request, st.trusted_proxy_list)
    ok, retry = await fixed_window(f"ip:{ip}", st.ip_rate_limit_per_min)
    if not ok:
        raise AppError(429, "rate_limited", "too many requests from this address", headers={"Retry-After": str(retry)})
    wf = await _lookup(token)
    ts, sig = _parse_sig(x_signature)
    await _verify(wf["tenant_id"], ts, sig, b"")
    run = await _read(wf["tenant_id"], run_id)
    if run is None or run.workflow_id != wf["workflow_id"]:
        raise AppError(404, "not_found", "run not found")
    return {**_run_body(run, st.public_base_url, token), "created_at": run.created_at, "finished_at": run.finished_at}
