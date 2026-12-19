from functools import lru_cache

import redis.asyncio as aioredis

from .config import get_settings


@lru_cache
def get_redis() -> aioredis.Redis:
    return aioredis.from_url(get_settings().redis_url, decode_responses=True)


async def fixed_window(key: str, limit: int, window_s: int = 60) -> tuple[bool, int]:
    """Returns (allowed, seconds until the window resets)."""
    import time
    r = get_redis()
    now = int(time.time())
    bucket = now // window_s
    k = f"rl:{key}:{bucket}"
    pipe = r.pipeline()
    pipe.incr(k)
    pipe.expire(k, window_s + 5)
    count, _ = await pipe.execute()
    return count <= limit, window_s - (now % window_s)
