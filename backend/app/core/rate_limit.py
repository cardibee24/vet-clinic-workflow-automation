"""Small in-process sliding-window rate limiter.

Per-process memory, so with several workers the effective limit is
limit * workers. Fine for a single-container clinic deployment; swap for a
Redis-backed limiter if that changes.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import get_settings

_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    # nginx/Caddy set X-Forwarded-For; take the left-most (original client) entry.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    if not get_settings().RATE_LIMIT_ENABLED:
        return
    now = time.monotonic()
    with _lock:
        hits = _hits[key]
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            retry_after = max(1, int(window_seconds - (now - hits[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a moment and try again.",
                headers={"Retry-After": str(retry_after)},
            )
        hits.append(now)


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()


def public_rate_limit(request: Request) -> None:
    s = get_settings()
    check_rate_limit(f"public:{client_ip(request)}", s.PUBLIC_RATE_LIMIT, s.PUBLIC_RATE_WINDOW_SECONDS)
