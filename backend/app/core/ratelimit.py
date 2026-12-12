"""Fixed-window rate limiting. Uses Redis when LGOS_REDIS_URL is set (shared across workers), memory otherwise."""

from __future__ import annotations

import threading
import time

from fastapi import HTTPException, status

from app.config import get_settings

_lock = threading.Lock()
_mem: dict[str, tuple[int, float]] = {}
_redis = None


def _client():
    global _redis
    url = get_settings().redis_url
    if not url:
        return None
    if _redis is None:
        import redis  # optional dependency
        _redis = redis.Redis.from_url(url, socket_timeout=1)
    return _redis


def hit(key: str, limit: int, window: int = 60) -> None:
    """Count one request; raise 429 when `limit` is exceeded within `window` seconds."""
    r = _client()
    if r is not None:
        try:
            bucket = f"rl:{key}:{int(time.time() // window)}"
            n = r.incr(bucket)
            if n == 1:
                r.expire(bucket, window + 1)
            count = int(n)
        except Exception:  # Redis down: fall back to memory rather than fail open globally
            count = _mem_hit(key, window)
    else:
        count = _mem_hit(key, window)
    if count > limit:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again shortly.",
                            headers={"Retry-After": str(window)})


def _mem_hit(key: str, window: int) -> int:
    now = time.time()
    with _lock:
        count, start = _mem.get(key, (0, now))
        if now - start >= window:
            count, start = 0, now
        count += 1
        _mem[key] = (count, start)
        if len(_mem) > 50_000:  # bound memory
            for k in [k for k, (_, s) in _mem.items() if now - s >= window]:
                _mem.pop(k, None)
        return count


def reset() -> None:
    with _lock:
        _mem.clear()
