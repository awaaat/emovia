"""
ai/rate_limiter.py

Sliding window rate limiter using Redis (sorted sets).
Supports multiple time windows per limiter (e.g., 10/min, 100/hour).

Features:
- Sliding window (more accurate than fixed window)
- Configurable limits: list of (duration_seconds, max_requests) or named windows like "minute", "hour"
- Redis Lua script for atomic operations
- Sync and async interfaces
- Graceful degradation (allows requests if Redis fails)
- Returns time until next allowed request (retry_after)

Usage:
    limiter = SlidingWindowRateLimiter(
        redis_client=get_redis_client(),
        default_limits=[("minute", 10), ("hour", 100)]
    )
    allowed, retry_after = limiter.check("user:123")
    if not allowed:
        return Response({"error": "rate limit", "retry_after": retry_after}, status=429)
"""

import asyncio
import logging
import time
from typing import List, Tuple, Union, Optional, Dict, Any
from dataclasses import dataclass

from ai.redis_client import get_redis_client

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------
DEFAULT_WINDOW_LIMITS = [
    (60, 10),      # 10 requests per minute
    (3600, 100),   # 100 requests per hour
]

# Lua script for atomic sliding window check + increment
# Uses sorted set with timestamp as score, removes old entries, counts current window
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])

-- Remove entries older than window
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)

-- Count current entries
local count = redis.call('ZCARD', key)

if count < limit then
    -- Add current request
    redis.call('ZADD', key, now, now .. ':' .. math.random())
    redis.call('EXPIRE', key, window)
    return {1, count + 1, 0}
else
    -- Get oldest entry to calculate retry_after
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = 0
    if oldest and #oldest > 0 then
        retry_after = (window - (now - tonumber(oldest[2]))) + 1
        if retry_after < 0 then retry_after = 0 end
    end
    return {0, count, retry_after}
end
"""


@dataclass
class RateLimitResult:
    """Result of a rate limit check."""
    allowed: bool
    current_count: int
    limit: int
    window_seconds: int
    retry_after: int  # seconds until next allowed request (0 if allowed)

    def to_dict(self) -> Dict:
        return {
            "allowed": self.allowed,
            "current_count": self.current_count,
            "limit": self.limit,
            "window_seconds": self.window_seconds,
            "retry_after": self.retry_after,
        }


class SlidingWindowRateLimiter:
    """
    Sliding window rate limiter using Redis sorted sets.
    Thread‑safe, async‑safe, supports multiple windows per key.
    """

    def __init__(
        self,
        redis_client=None,
        default_limits: Optional[List[Union[Tuple[int, int], Tuple[str, int]]]] = None,
    ):
        """
        Args:
            redis_client: RedisClient instance (if None, uses get_redis_client())
            default_limits: list of (window_seconds, max_requests) or (window_name, max_requests)
                            window_name can be: "minute", "hour", "day"
        """
        self.redis = redis_client or get_redis_client()
        self.default_limits = self._parse_limits(default_limits or DEFAULT_WINDOW_LIMITS)
        # Load Lua script
        self._lua_script = None
        self._lua_sha = None
        self._load_lua_script()

    def _parse_limits(self, limits: List[Union[Tuple[int, int], Tuple[str, int]]]) -> List[Tuple[int, int]]:
        """Convert named windows to seconds."""
        parsed = []
        name_to_seconds = {
            "minute": 60,
            "hour": 3600,
            "day": 86400,
        }
        for item in limits:
            if len(item) != 2:
                continue
            name_or_sec, max_req = item
            if isinstance(name_or_sec, str):
                seconds = name_to_seconds.get(name_or_sec.lower())
                if seconds is None:
                    raise ValueError(f"Unknown window name: {name_or_sec}")
                parsed.append((seconds, max_req))
            else:
                parsed.append((name_or_sec, max_req))
        return sorted(parsed, key=lambda x: x[0])  # smallest window first

    def _load_lua_script(self):
        """Load Lua script into Redis (for atomicity)."""
        try:
            # For sync client
            if hasattr(self.redis, '_sync_client') and self.redis._sync_client:
                self._lua_sha = self.redis._sync_client.script_load(SLIDING_WINDOW_LUA)
                self._lua_script = SLIDING_WINDOW_LUA
        except Exception as e:
            logger.warning(f"Failed to load Lua script (fallback to non-atomic): {e}")
            self._lua_sha = None

    # ------------------------------------------------------------------
    # Sync API
    # ------------------------------------------------------------------
    def check(
        self,
        key: str,
        limits: Optional[List[Tuple[int, int]]] = None,
    ) -> Tuple[bool, int]:
        """
        Check rate limit for a key against all windows.
        Returns (allowed, retry_after_seconds).
        If allowed is False, retry_after indicates when to retry.
        """
        limits = limits or self.default_limits
        if not limits:
            return True, 0

        now = int(time.time())
        # Check each window; if any fails, return false with highest retry_after
        overall_allowed = True
        max_retry_after = 0

        for window_sec, limit in limits:
            allowed, count, retry_after = self._check_single_window(key, now, window_sec, limit)
            if not allowed:
                overall_allowed = False
                if retry_after > max_retry_after:
                    max_retry_after = retry_after

        return overall_allowed, max_retry_after

    def _check_single_window(self, key: str, now: int, window_sec: int, limit: int) -> Tuple[bool, int, int]:
        """
        Check single window.
        Returns (allowed, current_count, retry_after)
        """
        full_key = f"rate_limit:{key}:{window_sec}"
        try:
            # Try Lua script first
            if self._lua_sha and hasattr(self.redis, '_sync_client') and self.redis._sync_client:
                result = self.redis._sync_client.evalsha(
                    self._lua_sha, 1, full_key, now, window_sec, limit
                )
                # result is [allowed_flag, current_count, retry_after]
                allowed = result[0] == 1
                count = result[1]
                retry_after = result[2]
                return allowed, count, retry_after
            else:
                # Fallback to non-atomic Lua (string eval) or manual logic
                return self._check_single_window_fallback(full_key, now, window_sec, limit)
        except Exception as e:
            logger.error(f"Rate limit check failed for key {full_key}: {e}")
            # On error, allow request (fail open)
            return True, 0, 0

    def _check_single_window_fallback(self, key: str, now: int, window_sec: int, limit: int) -> Tuple[bool, int, int]:
        """Manual sliding window without Lua (less accurate but works)."""
        try:
            # Clean old entries
            min_score = now - window_sec
            self.redis.zremrangebyscore(key, 0, min_score)

            # Count current
            count = self.redis.zcard(key)

            if count < limit:
                # Add new entry
                score = now
                member = f"{now}:{time.time_ns()}"
                self.redis.zadd(key, {member: score})
                self.redis.expire(key, window_sec)
                return True, count + 1, 0
            else:
                # Get oldest entry to compute retry_after
                oldest = self.redis.zrange(key, 0, 0, withscores=True)
                retry_after = 0
                if oldest:
                    oldest_score = oldest[0][1]
                    retry_after = (window_sec - (now - oldest_score)) + 1
                    if retry_after < 0:
                        retry_after = 0
                return False, count, retry_after
        except Exception as e:
            logger.error(f"Fallback rate limit failed: {e}")
            return True, 0, 0

    # ------------------------------------------------------------------
    # Async API
    # ------------------------------------------------------------------
    async def acheck(
        self,
        key: str,
        limits: Optional[List[Tuple[int, int]]] = None,
    ) -> Tuple[bool, int]:
        """Async version of check."""
        limits = limits or self.default_limits
        if not limits:
            return True, 0

        now = int(time.time())
        overall_allowed = True
        max_retry_after = 0

        for window_sec, limit in limits:
            allowed, count, retry_after = await self._acheck_single_window(key, now, window_sec, limit)
            if not allowed:
                overall_allowed = False
                if retry_after > max_retry_after:
                    max_retry_after = retry_after

        return overall_allowed, max_retry_after

    async def _acheck_single_window(self, key: str, now: int, window_sec: int, limit: int) -> Tuple[bool, int, int]:
        """Async single window check."""
        full_key = f"rate_limit:{key}:{window_sec}"
        try:
            # Try to use async Lua (if redis.asyncio supports it)
            if hasattr(self.redis, '_async_client') and self.redis._async_client and self._lua_sha:
                result = await self.redis._async_client.evalsha(
                    self._lua_sha, 1, full_key, now, window_sec, limit
                )
                allowed = result[0] == 1
                count = result[1]
                retry_after = result[2]
                return allowed, count, retry_after
            else:
                # Fallback to async manual
                return await self._acheck_single_window_fallback(full_key, now, window_sec, limit)
        except Exception as e:
            logger.error(f"Async rate limit check failed: {e}")
            return True, 0, 0

    async def _acheck_single_window_fallback(self, key: str, now: int, window_sec: int, limit: int) -> Tuple[bool, int, int]:
        try:
            min_score = now - window_sec
            await self.redis.azremrangebyscore(key, 0, min_score)

            count = await self.redis.azcard(key)

            if count < limit:
                member = f"{now}:{time.time_ns()}"
                await self.redis.azadd(key, {member: now})
                await self.redis.aexpire(key, window_sec)
                return True, count + 1, 0
            else:
                oldest = await self.redis.azrange(key, 0, 0, withscores=True)
                retry_after = 0
                if oldest:
                    oldest_score = oldest[0][1]
                    retry_after = (window_sec - (now - oldest_score)) + 1
                    if retry_after < 0:
                        retry_after = 0
                return False, count, retry_after
        except Exception as e:
            logger.error(f"Async fallback rate limit failed: {e}")
            return True, 0, 0

    # ------------------------------------------------------------------
    # Reset / Admin
    # ------------------------------------------------------------------
    def reset(self, key: str) -> None:
        """Delete all rate limit data for a key."""
        for window_sec, _ in self.default_limits:
            full_key = f"rate_limit:{key}:{window_sec}"
            try:
                self.redis.delete(full_key)
            except Exception as e:
                logger.warning(f"Failed to reset rate limit for {full_key}: {e}")

    async def areset(self, key: str) -> None:
        for window_sec, _ in self.default_limits:
            full_key = f"rate_limit:{key}:{window_sec}"
            try:
                await self.redis.adelete(full_key)
            except Exception as e:
                logger.warning(f"Failed to async reset rate limit for {full_key}: {e}")

    def get_current_counts(self, key: str) -> Dict[int, int]:
        """Return current request counts per window for debugging."""
        result = {}
        for window_sec, _ in self.default_limits:
            full_key = f"rate_limit:{key}:{window_sec}"
            try:
                count = self.redis.zcard(full_key)
                result[window_sec] = count
            except Exception:
                result[window_sec] = 0
        return result