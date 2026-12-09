import time

from app.core.rate_limit import get_valkey
from app.core.runtime_config import get_runtime_settings

GLOBAL_ACTIVE_KEY = "pdf:slots:global"
QUEUE_ORDER_KEY = "pdf:queue:order"
SLOT_LEASE_SECONDS = 600

# Atomic Valkey slot acquisition with stale-lease eviction to prevent deadlocks on worker crashes.
_ACQUIRE_LUA = """
local gkey = KEYS[1]
local ukey = KEYS[2]
local job_id = ARGV[1]
local now = tonumber(ARGV[2])
local expire_at = tonumber(ARGV[3])
local max_global = tonumber(ARGV[4])
local max_user = tonumber(ARGV[5])

redis.call('ZREMRANGEBYSCORE', gkey, '-inf', now)
redis.call('ZREMRANGEBYSCORE', ukey, '-inf', now)

if redis.call('ZSCORE', gkey, job_id) then
    redis.call('ZADD', gkey, expire_at, job_id)
    redis.call('ZADD', ukey, expire_at, job_id)
    return 1
end

local gcount = redis.call('ZCARD', gkey)
local ucount = redis.call('ZCARD', ukey)

if gcount >= max_global then
    return 0
end
if ucount >= max_user then
    return -1
end

redis.call('ZADD', gkey, expire_at, job_id)
redis.call('ZADD', ukey, expire_at, job_id)
redis.call('EXPIRE', ukey, 3600)
return 1
"""


def _user_key(user_id: str) -> str:
    return f"pdf:slots:user:{user_id}"


def enqueue_job_order(job_id: str) -> int:
    try:
        client = get_valkey()
        now = time.time()
        client.zadd(QUEUE_ORDER_KEY, {job_id: now})
        rank = client.zrank(QUEUE_ORDER_KEY, job_id)
        return int(rank) + 1 if rank is not None else 1
    except Exception:
        return 1


def remove_from_queue_order(job_id: str) -> None:
    try:
        get_valkey().zrem(QUEUE_ORDER_KEY, job_id)
    except Exception:
        pass


def get_queue_position(job_id: str) -> int | None:
    try:
        rank = get_valkey().zrank(QUEUE_ORDER_KEY, job_id)
        return int(rank) + 1 if rank is not None else None
    except Exception:
        return None


def try_acquire_slot(job_id: str, user_id: str) -> int:
    runtime = get_runtime_settings()
    client = get_valkey()
    now = time.time()
    expire_at = now + SLOT_LEASE_SECONDS
    result = client.eval(
        _ACQUIRE_LUA,
        2,
        GLOBAL_ACTIVE_KEY,
        _user_key(user_id),
        job_id,
        now,
        expire_at,
        runtime.max_global_concurrency,
        runtime.max_user_concurrency,
    )
    return int(result)


def release_slot(job_id: str, user_id: str) -> None:
    try:
        client = get_valkey()
        pipe = client.pipeline()
        pipe.zrem(GLOBAL_ACTIVE_KEY, job_id)
        pipe.zrem(_user_key(user_id), job_id)
        pipe.zrem(QUEUE_ORDER_KEY, job_id)
        pipe.execute()
    except Exception:
        pass


def get_concurrency_snapshot() -> tuple[int, int]:
    try:
        client = get_valkey()
        now = time.time()
        client.zremrangebyscore(GLOBAL_ACTIVE_KEY, "-inf", now)
        active = int(client.zcard(GLOBAL_ACTIVE_KEY))
        queued = int(client.zcard(QUEUE_ORDER_KEY))
        return active, queued
    except Exception:
        return 0, 0
