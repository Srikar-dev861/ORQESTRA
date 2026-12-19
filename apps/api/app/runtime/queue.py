"""The one place that talks to the job queue (ARQ). Postgres stays the source of truth;
a lost job is recovered by the sweeper."""
from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from ..core.config import get_settings

_pool: ArqRedis | None = None


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


async def get_pool() -> ArqRedis:
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings())
    return _pool


async def enqueue(job: str, *args, _job_id: str | None = None, _defer_by: float | None = None) -> None:
    pool = await get_pool()
    await pool.enqueue_job(job, *args, _job_id=_job_id, _defer_by=_defer_by)
