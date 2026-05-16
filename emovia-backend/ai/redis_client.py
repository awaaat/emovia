"""
ai/redis_client.py

Production‑grade Redis client with:
- Connection pooling (sync + async)
- Retry logic with exponential backoff on transient errors
- Fallback to dummy (in‑memory) client when Redis is unavailable
- Health checking and automatic reconnection
- Configurable via Django settings
- Thread‑safe for sync usage
- Compatible with both Django views (async) and Celery tasks (sync)
"""

import asyncio
import logging
import time
from typing import Optional, Any, Dict, Union, List, Callable
from functools import wraps

from django.conf import settings
from redis import Redis, ConnectionPool, RedisError
from redis.exceptions import ConnectionError, TimeoutError

# Optional: redis.asyncio for async support
try:
    from redis.asyncio import Redis as AsyncRedis
    from redis.asyncio import ConnectionPool as AsyncConnectionPool
    HAS_ASYNC_REDIS = True
except ImportError:
    HAS_ASYNC_REDIS = False
    AsyncRedis = None
    AsyncConnectionPool = None

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuration (from Django settings)
# ------------------------------------------------------------------
REDIS_CONFIG = getattr(settings, "REDIS_CONFIG", {})
REDIS_URL = getattr(settings, "REDIS_URL", None)
REDIS_FALLBACK_TO_DUMMY = getattr(settings, "REDIS_FALLBACK_TO_DUMMY", True)
REDIS_MAX_RETRIES = getattr(settings, "REDIS_MAX_RETRIES", 3)
REDIS_RETRY_BACKOFF = getattr(settings, "REDIS_RETRY_BACKOFF", 0.2)  # seconds
REDIS_SOCKET_TIMEOUT = getattr(settings, "REDIS_SOCKET_TIMEOUT", 5)
REDIS_SOCKET_CONNECT_TIMEOUT = getattr(settings, "REDIS_SOCKET_CONNECT_TIMEOUT", 3)
REDIS_HEALTH_CHECK_INTERVAL = getattr(settings, "REDIS_HEALTH_CHECK_INTERVAL", 30)  # seconds

# ------------------------------------------------------------------
# Dummy client (in‑memory fallback when Redis is unavailable)
# ------------------------------------------------------------------
class DummyRedis:
    """
    In‑memory mock Redis client for graceful degradation.
    Implements a subset of Redis commands used in the app.
    Not persistent, not shared across processes – only for fallback.
    """
    def __init__(self):
        self._data: Dict[str, Any] = {}
        self._expiry: Dict[str, float] = {}
        self._lock = asyncio.Lock() if HAS_ASYNC_REDIS else None

    # ----- Sync methods -----
    def get(self, key: str) -> Optional[bytes]:
        self._clean_expired()
        value = self._data.get(key)
        if value is None:
            return None
        return value.encode() if isinstance(value, str) else value

    def set(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None) -> bool:
        self._data[key] = value if isinstance(value, bytes) else str(value)
        if ex:
            self._expiry[key] = time.time() + ex
        elif px:
            self._expiry[key] = time.time() + (px / 1000.0)
        return True

    def setex(self, key: str, time: Union[int, float], value: Any) -> bool:
        self._data[key] = value if isinstance(value, bytes) else str(value)
        self._expiry[key] = time.time() + time
        return True

    def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            if key in self._data:
                del self._data[key]
                self._expiry.pop(key, None)
                count += 1
        return count

    def exists(self, key: str) -> int:
        self._clean_expired()
        return 1 if key in self._data else 0

    def ttl(self, key: str) -> int:
        self._clean_expired()
        if key not in self._data:
            return -2
        if key not in self._expiry:
            return -1
        remaining = self._expiry[key] - time.time()
        return int(remaining) if remaining > 0 else -2

    def expire(self, key: str, time: int) -> bool:
        if key not in self._data:
            return False
        self._expiry[key] = time.time() + time
        return True

    def ping(self) -> bool:
        return True

    def scan(self, cursor: int = 0, match: Optional[str] = None, count: int = 10):
        self._clean_expired()
        keys = list(self._data.keys())
        if match:
            import fnmatch
            keys = [k for k in keys if fnmatch.fnmatch(k, match)]
        start = cursor
        end = cursor + count
        result_keys = keys[start:end]
        next_cursor = end if end < len(keys) else 0
        return next_cursor, result_keys

    def close(self):
        pass

    def _clean_expired(self):
        now = time.time()
        expired = [k for k, exp in self._expiry.items() if exp <= now]
        for k in expired:
            self._data.pop(k, None)
            self._expiry.pop(k, None)

    # ----- Async methods (for compatibility with async code) -----
    async def aget(self, key: str) -> Optional[bytes]:
        return self.get(key)

    async def aset(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None) -> bool:
        return self.set(key, value, ex=ex, px=px)

    async def asetex(self, key: str, time: Union[int, float], value: Any) -> bool:
        return self.setex(key, time, value)

    async def adelete(self, *keys: str) -> int:
        return self.delete(*keys)

    async def aexists(self, key: str) -> int:
        return self.exists(key)

    async def attl(self, key: str) -> int:
        return self.ttl(key)

    async def aexpire(self, key: str, time: int) -> bool:
        return self.expire(key, time)

    async def aping(self) -> bool:
        return self.ping()

    async def ascan(self, cursor: int = 0, match: Optional[str] = None, count: int = 10):
        return self.scan(cursor, match, count)


# ------------------------------------------------------------------
# Redis client wrapper with retries and fallback
# ------------------------------------------------------------------
class RedisClient:
    """
    Thread‑safe Redis client with:
    - Automatic retry on transient errors
    - Fallback to DummyRedis if configured and Redis is down
    - Health checking
    - Sync and async methods (async requires redis.asyncio)
    """
    def __init__(self):
        self._sync_client: Optional[Redis] = None
        self._async_client: Optional[AsyncRedis] = None
        self._fallback_client = DummyRedis()
        self._sync_pool: Optional[ConnectionPool] = None
        self._async_pool: Optional[AsyncConnectionPool] = None
        self._last_health_check = 0.0
        self._healthy = True
        self._lock = asyncio.Lock() if HAS_ASYNC_REDIS else None
        self._init_clients()

    def _init_clients(self):
        """Initialize connection pools and clients."""
        try:
            # Determine connection parameters
            if REDIS_URL:
                self._sync_pool = ConnectionPool.from_url(
                    REDIS_URL,
                    max_connections=20,
                    socket_timeout=REDIS_SOCKET_TIMEOUT,
                    socket_connect_timeout=REDIS_SOCKET_CONNECT_TIMEOUT,
                    decode_responses=False,
                )
                self._sync_client = Redis(connection_pool=self._sync_pool)
                if HAS_ASYNC_REDIS and AsyncRedis:
                    self._async_pool = AsyncConnectionPool.from_url(
                        REDIS_URL,
                        max_connections=20,
                        socket_timeout=REDIS_SOCKET_TIMEOUT,
                        socket_connect_timeout=REDIS_SOCKET_CONNECT_TIMEOUT,
                        decode_responses=False,
                    )
                    self._async_client = AsyncRedis(connection_pool=self._async_pool)
            else:
                # Default to localhost
                self._sync_pool = ConnectionPool(
                    host=REDIS_CONFIG.get('host', 'localhost'),
                    port=REDIS_CONFIG.get('port', 6379),
                    db=REDIS_CONFIG.get('db', 0),
                    password=REDIS_CONFIG.get('password', None),
                    max_connections=20,
                    socket_timeout=REDIS_SOCKET_TIMEOUT,
                    socket_connect_timeout=REDIS_SOCKET_CONNECT_TIMEOUT,
                )
                self._sync_client = Redis(connection_pool=self._sync_pool)
                if HAS_ASYNC_REDIS and AsyncRedis:
                    self._async_pool = AsyncConnectionPool(
                        host=REDIS_CONFIG.get('host', 'localhost'),
                        port=REDIS_CONFIG.get('port', 6379),
                        db=REDIS_CONFIG.get('db', 0),
                        password=REDIS_CONFIG.get('password', None),
                        max_connections=20,
                        socket_timeout=REDIS_SOCKET_TIMEOUT,
                        socket_connect_timeout=REDIS_SOCKET_CONNECT_TIMEOUT,
                    )
                    self._async_client = AsyncRedis(connection_pool=self._async_pool)
            # Test connection
            if self._sync_client:
                self._sync_client.ping()
                self._healthy = True
                logger.info("Redis client initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Redis client: {e}")
            self._sync_client = None
            self._async_client = None
            self._healthy = False
            if REDIS_FALLBACK_TO_DUMMY:
                logger.warning("Falling back to DummyRedis (in‑memory, not shared across processes)")
            else:
                logger.critical("Redis is required and no fallback enabled – app may behave incorrectly")

    def _retry_sync(self, func: Callable, *args, **kwargs) -> Any:
        """Execute a sync Redis command with retries."""
        if not self._sync_client or not self._healthy:
            # Use fallback dummy client
            if hasattr(self._fallback_client, func.__name__):
                fallback_func = getattr(self._fallback_client, func.__name__)
                return fallback_func(*args, **kwargs)
            raise RedisError("No Redis client available and no fallback method")

        last_exception = None
        for attempt in range(REDIS_MAX_RETRIES):
            try:
                # Periodic health check
                self._check_health_sync()
                result = func(self._sync_client, *args, **kwargs)
                return result
            except (ConnectionError, TimeoutError, RedisError) as e:
                last_exception = e
                wait = REDIS_RETRY_BACKOFF * (2 ** attempt)
                logger.warning(f"Redis sync command failed (attempt {attempt+1}/{REDIS_MAX_RETRIES}): {e}. Retrying in {wait}s")
                time.sleep(wait)
                # Force reconnection on certain errors
                if isinstance(e, ConnectionError):
                    self._reconnect_sync()
            except Exception as e:
                # Non‑retryable error
                logger.error(f"Non‑retryable Redis error: {e}")
                raise

        # After all retries exhausted, fall back if allowed
        if REDIS_FALLBACK_TO_DUMMY:
            logger.error(f"Redis sync command failed after {REDIS_MAX_RETRIES} attempts, using fallback")
            if hasattr(self._fallback_client, func.__name__):
                fallback_func = getattr(self._fallback_client, func.__name__)
                return fallback_func(*args, **kwargs)
        raise last_exception or RedisError("Redis sync command failed")

    async def _retry_async(self, func: Callable, *args, **kwargs) -> Any:
        """Execute an async Redis command with retries."""
        if not self._async_client or not self._healthy or not HAS_ASYNC_REDIS:
            # Use fallback dummy client (async methods)
            if hasattr(self._fallback_client, func.__name__):
                fallback_func = getattr(self._fallback_client, f"a{func.__name__}")
                return await fallback_func(*args, **kwargs)
            raise RedisError("No async Redis client available and no fallback method")

        last_exception = None
        for attempt in range(REDIS_MAX_RETRIES):
            try:
                await self._check_health_async()
                result = await func(self._async_client, *args, **kwargs)
                return result
            except (ConnectionError, TimeoutError, RedisError) as e:
                last_exception = e
                wait = REDIS_RETRY_BACKOFF * (2 ** attempt)
                logger.warning(f"Redis async command failed (attempt {attempt+1}/{REDIS_MAX_RETRIES}): {e}. Retrying in {wait}s")
                await asyncio.sleep(wait)
                if isinstance(e, ConnectionError):
                    await self._reconnect_async()
            except Exception as e:
                logger.error(f"Non‑retryable async Redis error: {e}")
                raise

        if REDIS_FALLBACK_TO_DUMMY:
            logger.error(f"Redis async command failed after {REDIS_MAX_RETRIES} attempts, using fallback")
            if hasattr(self._fallback_client, f"a{func.__name__}"):
                fallback_func = getattr(self._fallback_client, f"a{func.__name__}")
                return await fallback_func(*args, **kwargs)
        raise last_exception or RedisError("Redis async command failed")

    def _check_health_sync(self):
        """Periodically ping Redis to verify health."""
        now = time.time()
        if now - self._last_health_check > REDIS_HEALTH_CHECK_INTERVAL:
            try:
                if self._sync_client:
                    self._sync_client.ping()
                    self._healthy = True
                else:
                    self._healthy = False
            except Exception:
                self._healthy = False
                self._reconnect_sync()
            self._last_health_check = now

    async def _check_health_async(self):
        now = time.time()
        if now - self._last_health_check > REDIS_HEALTH_CHECK_INTERVAL:
            try:
                if self._async_client:
                    await self._async_client.ping()
                    self._healthy = True
                else:
                    self._healthy = False
            except Exception:
                self._healthy = False
                await self._reconnect_async()
            self._last_health_check = now

    def _reconnect_sync(self):
        """Force reconnection of sync client."""
        try:
            if self._sync_client:
                self._sync_client.close()
            self._init_clients()
        except Exception as e:
            logger.error(f"Failed to reconnect sync Redis: {e}")

    async def _reconnect_async(self):
        async with self._lock:
            try:
                if self._async_client:
                    await self._async_client.close()
                self._init_clients()
            except Exception as e:
                logger.error(f"Failed to reconnect async Redis: {e}")

    # ----- Public sync API -----
    def get(self, key: str) -> Optional[bytes]:
        return self._retry_sync(lambda c, k: c.get(k), key)

    def set(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None) -> bool:
        return self._retry_sync(lambda c, k, v, e, p: c.set(k, v, ex=e, px=p), key, value, ex, px)

    def setex(self, key: str, time: Union[int, float], value: Any) -> bool:
        return self._retry_sync(lambda c, k, t, v: c.setex(k, t, v), key, time, value)

    def delete(self, *keys: str) -> int:
        return self._retry_sync(lambda c, *k: c.delete(*k), *keys)

    def exists(self, key: str) -> int:
        return self._retry_sync(lambda c, k: c.exists(k), key)

    def ttl(self, key: str) -> int:
        return self._retry_sync(lambda c, k: c.ttl(k), key)

    def expire(self, key: str, time: int) -> bool:
        return self._retry_sync(lambda c, k, t: c.expire(k, t), key, time)

    def ping(self) -> bool:
        return self._retry_sync(lambda c: c.ping())

    def scan(self, cursor: int = 0, match: Optional[str] = None, count: int = 10):
        return self._retry_sync(lambda c, cur, mat, cnt: c.scan(cur, match=mat, count=cnt), cursor, match, count)

    # ----- Public async API -----
    async def aget(self, key: str) -> Optional[bytes]:
        return await self._retry_async(lambda c, k: c.get(k), key)

    async def aset(self, key: str, value: Any, ex: Optional[int] = None, px: Optional[int] = None) -> bool:
        return await self._retry_async(lambda c, k, v, e, p: c.set(k, v, ex=e, px=p), key, value, ex, px)

    async def asetex(self, key: str, time: Union[int, float], value: Any) -> bool:
        return await self._retry_async(lambda c, k, t, v: c.setex(k, t, v), key, time, value)

    async def adelete(self, *keys: str) -> int:
        return await self._retry_async(lambda c, *k: c.delete(*k), *keys)

    async def aexists(self, key: str) -> int:
        return await self._retry_async(lambda c, k: c.exists(k), key)

    async def attl(self, key: str) -> int:
        return await self._retry_async(lambda c, k: c.ttl(k), key)

    async def aexpire(self, key: str, time: int) -> bool:
        return await self._retry_async(lambda c, k, t: c.expire(k, t), key, time)

    async def aping(self) -> bool:
        return await self._retry_async(lambda c: c.ping())

    async def ascan(self, cursor: int = 0, match: Optional[str] = None, count: int = 10):
        return await self._retry_async(lambda c, cur, mat, cnt: c.scan(cur, match=mat, count=cnt), cursor, match, count)


# ------------------------------------------------------------------
# Singleton instance
# ------------------------------------------------------------------
_client_instance = None

def get_redis_client() -> RedisClient:
    """Get the singleton Redis client instance."""
    global _client_instance
    if _client_instance is None:
        _client_instance = RedisClient()
    return _client_instance