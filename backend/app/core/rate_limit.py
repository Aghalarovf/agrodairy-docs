import threading
import time

from redis import Redis

from app.core.config import get_settings
from app.core.runtime_config import get_runtime_settings

_redis_client: Redis | None = None
_mem_lock = threading.Lock()
_mem_attempts: dict[str, tuple[int, float]] = {}
_mem_tool_cooldowns: dict[str, float] = {}


def get_valkey() -> Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = Redis.from_url(settings.valkey_url, decode_responses=True, socket_timeout=3)
    return _redis_client


def _use_memory_rl() -> bool:
    return get_settings().queue_backend == "local"


def _check_mem_login_rl(norm: str, max_attempts: int) -> tuple[bool, int]:
    now = time.monotonic()
    with _mem_lock:
        entry = _mem_attempts.get(norm)
        if not entry or entry[1] <= now:
            _mem_attempts.pop(norm, None)
            return True, 0
        count, expires_at = entry
        if count >= max_attempts:
            return False, max(1, int(expires_at - now))
        return True, 0


def _record_mem_login_failure(norm: str, window_seconds: int) -> None:
    now = time.monotonic()
    with _mem_lock:
        entry = _mem_attempts.get(norm)
        if not entry or entry[1] <= now:
            _mem_attempts[norm] = (1, now + window_seconds)
        else:
            _mem_attempts[norm] = (entry[0] + 1, entry[1])


def check_login_rate_limit(identifier: str, *, max_attempts_override: int | None = None) -> tuple[bool, int]:
    runtime = get_runtime_settings()
    limit = max_attempts_override if max_attempts_override is not None else runtime.login_rate_limit_attempts
    norm = identifier.lower()
    if _use_memory_rl():
        return _check_mem_login_rl(norm, limit)

    key = f"rl:login:{norm}"
    try:
        client = get_valkey()
        count = int(client.get(key) or 0)
        if count >= limit:
            ttl = max(1, int(client.ttl(key)))
            return False, ttl
        return True, 0
    except Exception:
        # F-08: Fall back to local in-memory limiter instead of failing open on Valkey error.
        return _check_mem_login_rl(norm, limit)


def record_login_failure(identifier: str) -> None:
    runtime = get_runtime_settings()
    norm = identifier.lower()
    if _use_memory_rl():
        _record_mem_login_failure(norm, runtime.login_rate_limit_window_seconds)
        return

    key = f"rl:login:{norm}"
    try:
        client = get_valkey()
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, runtime.login_rate_limit_window_seconds)
        pipe.execute()
    except Exception:
        _record_mem_login_failure(norm, runtime.login_rate_limit_window_seconds)


def reset_login_failures(identifier: str) -> None:
    norm = identifier.lower()
    if _use_memory_rl():
        with _mem_lock:
            _mem_attempts.pop(norm, None)
        return

    key = f"rl:login:{norm}"
    try:
        get_valkey().delete(key)
    except Exception:
        pass


def _check_mem_tool_cooldown(user_id: str, cooldown_seconds: float) -> tuple[bool, float]:
    now = time.monotonic()
    with _mem_lock:
        expires_at = _mem_tool_cooldowns.get(user_id, 0.0)
        if expires_at > now:
            return False, max(0.1, expires_at - now)
        _mem_tool_cooldowns[user_id] = now + cooldown_seconds
        # Periodically prune stale entries so memory stays bounded.
        if len(_mem_tool_cooldowns) > 2000:
            stale = [k for k, exp in _mem_tool_cooldowns.items() if exp <= now]
            for k in stale:
                _mem_tool_cooldowns.pop(k, None)
    return True, 0.0


def check_and_set_tool_cooldown(user_id: str, cooldown_seconds: float = 3.0) -> tuple[bool, float]:
    """Atomically enforce a per-user cooldown between tool processing submissions."""
    if cooldown_seconds <= 0:
        return True, 0.0

    if _use_memory_rl():
        return _check_mem_tool_cooldown(user_id, cooldown_seconds)

    key = f"rl:tool_cooldown:{user_id}"
    ttl_ms = max(100, int(cooldown_seconds * 1000))
    try:
        client = get_valkey()
        acquired = client.set(key, "1", px=ttl_ms, nx=True)
        if acquired:
            return True, 0.0
        remaining_ms = int(client.pttl(key))
        return False, max(0.1, remaining_ms / 1000.0) if remaining_ms > 0 else cooldown_seconds
    except Exception:
        # Fail closed to local in-memory cooldown instead of failing open on Valkey error.
        return _check_mem_tool_cooldown(user_id, cooldown_seconds)


def reset_tool_cooldowns() -> None:
    with _mem_lock:
        _mem_tool_cooldowns.clear()
