"""Rate limiting with the `limits` library (the engine slowapi is built on).

Used as a FastAPI dependency so the key can be the authenticated API key or user,
and each API key can carry its own limit (docs §8.3). In-memory storage: limits are
per backend process (docs §10, decision 8).
"""

from __future__ import annotations

from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter

_storage = MemoryStorage()
_limiter = MovingWindowRateLimiter(_storage)


def hit(limit: str | RateLimitItem, key: str) -> bool:
    item = parse(limit) if isinstance(limit, str) else limit
    return _limiter.hit(item, key)


def reset() -> None:
    _storage.reset()
