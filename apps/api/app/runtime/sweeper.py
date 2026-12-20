"""Recovery (A5-2): Postgres is the source of truth; this rebuilds lost queue state every minute."""
import logging
import uuid

from sqlalchemy import select, text

from ..core.db import platform_session, tenant_session
from ..core.models import HumanTask
from .queue import enqueue
from .run_job import lg_connect

log = logging.getLogger("mint.sweeper")
STALE_SECONDS = 60


async def sweep() -> int:
    async with platform_session() as s:
        rows = (await s.execute(text("SELECT * FROM app.list_stale_runs(:s)"), {"s": STALE_SECONDS})).mappings().all()
        deleting = (await s.execute(text("SELECT id FROM app.tenants WHERE status = 'deleting' "
                                         "AND (purge_lease_until IS NULL OR purge_lease_until < now())"))).scalars().all()
    for r in rows:
        if r["status"] == "paused":
            async with tenant_session(r["tenant_id"]) as s:
                task_id = (await s.execute(select(HumanTask.id).where(HumanTask.run_id == r["run_id"],
                                                                      HumanTask.status.in_(["completed", "rejected"])))).scalar()
            await enqueue("resume_run", str(r["tenant_id"]), str(r["run_id"]), _job_id=f"resume:{task_id}")
        else:
            await enqueue("run_workflow", str(r["tenant_id"]), str(r["run_id"]), _job_id=f"run:{r['run_id']}")
    for tid in deleting:
        await enqueue("purge_tenant", str(tid), _job_id=f"purge:{tid}")
    if rows:
        log.info("sweeper re-enqueued %d runs", len(rows))
    return len(rows)


async def prune_checkpoints(days: int | None = None, batch: int = 500) -> int:
    """Checkpoint retention: a finished run never resumes, so its LangGraph checkpoints are only history.
    After CHECKPOINT_RETENTION_DAYS they are deleted. Step-by-step history stays in node_runs, which the
    run detail page reads, so nothing visible is lost. Idempotent; each pass handles up to `batch` threads."""
    from ..core.config import get_settings
    days = get_settings().checkpoint_retention_days if days is None else days
    async with await lg_connect() as conn:
        threads = [r["thread_id"] for r in await (await conn.execute("SELECT DISTINCT thread_id FROM checkpoints")).fetchall()]
    expired: list[str] = []
    for i in range(0, len(threads), 1000):
        if len(expired) >= batch:
            break
        async with platform_session() as s:
            expired += (await s.execute(text("SELECT lg_thread_id FROM app.expired_threads(:t, :d)"),
                                        {"t": threads[i:i + 1000], "d": days})).scalars().all()
    expired = expired[:batch]
    if expired:
        async with await lg_connect() as conn:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await conn.execute(f"DELETE FROM {table} WHERE thread_id = ANY(%s)", (expired,))
        log.info("retention: deleted checkpoints of %d finished runs older than %d days", len(expired), days)
    return len(expired)


async def purge_tenant(tenant_id: uuid.UUID) -> str:
    """Background purge (A2-4): lease, drain runs, delete checkpoints, delete rows, tombstone. Idempotent."""
    async with platform_session() as s:
        got = (await s.execute(text(
            "UPDATE app.tenants SET purge_lease_until = now() + interval '5 minutes' WHERE id = :t AND status = 'deleting' "
            "AND (purge_lease_until IS NULL OR purge_lease_until < now()) RETURNING id"), {"t": tenant_id})).first()
    if not got:
        return "not deleting or another purge holds the lease"
    async with platform_session() as s:
        threads = (await s.execute(text("SELECT lg_thread_id FROM app.purge_drain(:t)"), {"t": tenant_id})).scalars().all()
    if threads:
        async with await lg_connect() as conn:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await conn.execute(f"DELETE FROM {table} WHERE thread_id = ANY(%s)", (list(threads),))
    async with platform_session() as s:
        n = (await s.execute(text("SELECT app.purge_tenant_rows(:t)"), {"t": tenant_id})).scalar()
        await s.execute(text("UPDATE app.tenants SET status = 'deleted', deleted_at = now(), purge_lease_until = NULL "
                             "WHERE id = :t"), {"t": tenant_id})
    log.info("purged tenant %s: %s rows, %s checkpoint threads", tenant_id, n, len(threads))
    return f"purged {n} rows"
