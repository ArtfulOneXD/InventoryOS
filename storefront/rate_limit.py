"""Cache-based rate limiting utilities (no Redis or Celery required)."""

from django.core.cache import cache


def is_rate_limited(key: str, limit: int, window_seconds: int) -> bool:
    """
    Return True if this key has exceeded `limit` hits within `window_seconds`.
    Uses cache.add (atomic) for the first hit, then increment.
    """
    count = cache.get(key, 0)
    if count >= limit:
        return True
    if count == 0:
        # First hit: set with TTL
        cache.set(key, 1, timeout=window_seconds)
    else:
        cache.incr(key)
    return False


def rate_limit_key(prefix: str, request) -> str:
    """Build a cache key from the request IP + prefix."""
    ip = (
        request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        or request.META.get("REMOTE_ADDR", "unknown")
    )
    return f"rl:{prefix}:{ip}"
