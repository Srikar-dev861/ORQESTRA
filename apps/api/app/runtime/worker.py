"""ARQ worker: `arq app.runtime.worker.WorkerSettings`."""
import logging
import uuid

from arq import cron

from .queue import redis_settings
from .run_job import execute, setup_checkpointer
from .sweeper import prune_checkpoints as _prune
from .sweeper import purge_tenant as _purge
from .sweeper import sweep as _sweep

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


async def run_workflow(ctx, tenant_id: str, run_id: str) -> str:
    return await execute(uuid.UUID(tenant_id), uuid.UUID(run_id), job_try=ctx.get("job_try", 1))


async def resume_run(ctx, tenant_id: str, run_id: str) -> str:
    return await execute(uuid.UUID(tenant_id), uuid.UUID(run_id), is_resume=True, job_try=ctx.get("job_try", 1))


async def purge_tenant(ctx, tenant_id: str) -> str:
    return await _purge(uuid.UUID(tenant_id))


async def sweep(ctx) -> int:
    return await _sweep()


async def prune_checkpoints(ctx) -> int:
    return await _prune()


async def startup(ctx) -> None:
    await setup_checkpointer()


class WorkerSettings:
    functions = [run_workflow, resume_run, purge_tenant, sweep, prune_checkpoints]
    cron_jobs = [cron(sweep, second=0, run_at_startup=True),
                 cron(prune_checkpoints, minute=17, second=30, run_at_startup=True)]  # hourly checkpoint retention
    on_startup = startup
    redis_settings = redis_settings()
    keep_result = 0          # job ids can be reused once a job finishes
    max_tries = 6
    job_timeout = 600
    max_jobs = 20
