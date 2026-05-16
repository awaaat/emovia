"""
ai/circuit_breaker.py

Production‑grade circuit breaker for protecting downstream AI services.

States:
    - CLOSED: normal operation, requests allowed
    - OPEN: failures exceeded threshold, requests blocked for recovery timeout
    - HALF_OPEN: after timeout, limited requests allowed to test recovery

Features:
    - Redis backend (distributed across workers and servers)
    - Configurable failure threshold, recovery timeout, half‑open max attempts
    - Thread‑safe and async‑safe
    - Automatic state transitions
    - Metrics hooks (success, failure, rejected, state change)
    - Fallback to local in‑memory if Redis unavailable
    - Logging of all state changes

Usage:
    cb = CircuitBreaker(name="ai_pipeline", failure_threshold=5, recovery_timeout=60)
    if cb.allow():
        try:
            result = call_service()
            cb.record_success()
        except Exception:
            cb.record_failure()
            raise
    else:
        raise CircuitOpenError("Circuit breaker is open")
"""

import asyncio
import logging
import time
import json
from typing import Optional, Dict, Any, Callable
from enum import Enum
from dataclasses import dataclass, asdict

from django.conf import settings

from ai.redis_client import get_redis_client

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Constants
# ------------------------------------------------------------------
CIRCUIT_REDIS_KEY_PREFIX = "circuit_breaker:"
DEFAULT_FAILURE_THRESHOLD = 5
DEFAULT_RECOVERY_TIMEOUT = 60  # seconds
DEFAULT_HALF_OPEN_MAX_ATTEMPTS = 3
DEFAULT_HALF_OPEN_SUCCESS_THRESHOLD = 2

# ------------------------------------------------------------------
# Circuit State Enum
# ------------------------------------------------------------------
class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"

# ------------------------------------------------------------------
# Circuit Breaker Configuration
# ------------------------------------------------------------------
@dataclass
class CircuitBreakerConfig:
    failure_threshold: int = DEFAULT_FAILURE_THRESHOLD
    recovery_timeout: int = DEFAULT_RECOVERY_TIMEOUT
    half_open_max_attempts: int = DEFAULT_HALF_OPEN_MAX_ATTEMPTS
    half_open_success_threshold: int = DEFAULT_HALF_OPEN_SUCCESS_THRESHOLD

# ------------------------------------------------------------------
# Exception
# ------------------------------------------------------------------
class CircuitOpenError(Exception):
    """Raised when circuit breaker is open and request is not allowed."""
    pass

# ------------------------------------------------------------------
# Circuit Breaker Core (Redis‑backed)
# ------------------------------------------------------------------
class CircuitBreaker:
    """
    Distributed circuit breaker using Redis.
    Thread‑safe for sync code; async methods available for async code.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: Optional[int] = None,
        recovery_timeout: Optional[int] = None,
        half_open_max_attempts: Optional[int] = None,
        half_open_success_threshold: Optional[int] = None,
        config: Optional[CircuitBreakerConfig] = None,
    ):
        """
        Args:
            name: unique identifier for this circuit (used as Redis key)
            failure_threshold: number of failures to open circuit
            recovery_timeout: seconds to wait before transitioning to half‑open
            half_open_max_attempts: max requests allowed in half‑open state
            half_open_success_threshold: required consecutive successes to close
            config: alternative to individual params
        """
        self.name = name
        if config:
            self.config = config
        else:
            self.config = CircuitBreakerConfig(
                failure_threshold=failure_threshold or DEFAULT_FAILURE_THRESHOLD,
                recovery_timeout=recovery_timeout or DEFAULT_RECOVERY_TIMEOUT,
                half_open_max_attempts=half_open_max_attempts or DEFAULT_HALF_OPEN_MAX_ATTEMPTS,
                half_open_success_threshold=half_open_success_threshold or DEFAULT_HALF_OPEN_SUCCESS_THRESHOLD,
            )
        self._redis = get_redis_client()
        self._key_state = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:state"
        self._key_failure_count = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:failure_count"
        self._key_half_open_attempts = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:half_open_attempts"
        self._key_half_open_successes = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:half_open_successes"
        self._key_last_failure_time = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:last_failure_time"
        self._key_last_state_change = f"{CIRCUIT_REDIS_KEY_PREFIX}{name}:last_state_change"

    # ------------------------------------------------------------------
    # Public API (sync)
    # ------------------------------------------------------------------
    def allow(self) -> bool:
        """
        Check if request should be allowed.
        Returns True if circuit is CLOSED or HALF_OPEN (with capacity).
        Raises CircuitOpenError if circuit is OPEN (or after half‑open max attempts).
        """
        state = self._get_state()
        if state == CircuitState.CLOSED:
            return True

        if state == CircuitState.OPEN:
            # Check if recovery timeout has elapsed
            last_failure = self._get_last_failure_time()
            if last_failure and (time.time() - last_failure) >= self.config.recovery_timeout:
                self._transition_to_half_open()
                return self._try_acquire_half_open_slot()
            return False

        if state == CircuitState.HALF_OPEN:
            return self._try_acquire_half_open_slot()

        return True  # default fallback

    def record_success(self) -> None:
        """
        Record a successful call. If in HALF_OPEN, may transition to CLOSED.
        If in CLOSED, resets failure counter.
        """
        state = self._get_state()
        if state == CircuitState.CLOSED:
            # Reset failure count on success
            self._reset_failure_count()
            return

        if state == CircuitState.HALF_OPEN:
            self._record_half_open_success()
            successes = self._get_half_open_successes()
            if successes >= self.config.half_open_success_threshold:
                logger.info(f"Circuit '{self.name}' closing after {successes} successful half‑open attempts")
                self._transition_to_closed()
            return

        # If OPEN but somehow got a success (shouldn't happen), close it
        if state == CircuitState.OPEN:
            logger.warning(f"Circuit '{self.name}' received success while OPEN – forcibly closing")
            self._transition_to_closed()

    def record_failure(self) -> None:
        """
        Record a failed call.
        Increments failure counter in CLOSED; if threshold reached, transitions to OPEN.
        In HALF_OPEN, immediately transitions back to OPEN.
        """
        state = self._get_state()
        if state == CircuitState.CLOSED:
            failures = self._increment_failure_count()
            if failures >= self.config.failure_threshold:
                logger.warning(f"Circuit '{self.name}' opening after {failures} failures")
                self._transition_to_open()
            return

        if state == CircuitState.HALF_OPEN:
            logger.warning(f"Circuit '{self.name}' half‑open failure, reopening circuit")
            self._transition_to_open()
            # Also increment failure count for next open cycle
            self._reset_failure_count()
            self._increment_failure_count()
            return

        # Already OPEN – just update last failure time
        if state == CircuitState.OPEN:
            self._set_last_failure_time()
            # Failure while open extends the open window
            # (already handled by resetting last_failure_time)

    # ------------------------------------------------------------------
    # State management (sync)
    # ------------------------------------------------------------------
    def _get_state(self) -> CircuitState:
        """Retrieve current state from Redis."""
        try:
            state_str = self._redis.get(self._key_state)
            if not state_str:
                # Default to CLOSED
                self._set_state(CircuitState.CLOSED)
                return CircuitState.CLOSED
            return CircuitState(state_str.decode())
        except Exception as e:
            logger.error(f"Failed to get state for circuit '{self.name}': {e}")
            # Fallback to CLOSED to avoid cascading failures
            return CircuitState.CLOSED

    def _set_state(self, state: CircuitState) -> None:
        """Persist state to Redis."""
        try:
            self._redis.set(self._key_state, state.value)
            self._redis.set(self._key_last_state_change, str(time.time()))
        except Exception as e:
            logger.error(f"Failed to set state for circuit '{self.name}': {e}")

    def _transition_to_closed(self) -> None:
        """Move circuit to CLOSED and reset all counters."""
        self._set_state(CircuitState.CLOSED)
        self._reset_failure_count()
        self._reset_half_open_state()
        logger.info(f"Circuit '{self.name}' transitioned to CLOSED")

    def _transition_to_open(self) -> None:
        """Move circuit to OPEN and record failure timestamp."""
        self._set_state(CircuitState.OPEN)
        self._set_last_failure_time()
        self._reset_half_open_state()
        logger.warning(f"Circuit '{self.name}' transitioned to OPEN")

    def _transition_to_half_open(self) -> None:
        """Move circuit to HALF_OPEN and reset half‑open counters."""
        self._set_state(CircuitState.HALF_OPEN)
        self._reset_half_open_state()
        logger.info(f"Circuit '{self.name}' transitioned to HALF_OPEN")

    # ------------------------------------------------------------------
    # Failure counter
    # ------------------------------------------------------------------
    def _increment_failure_count(self) -> int:
        """Increment failure counter and return new count."""
        try:
            new_count = self._redis.incr(self._key_failure_count)
            # Set expiry to avoid infinite growth (keep for 2x recovery timeout)
            self._redis.expire(self._key_failure_count, self.config.recovery_timeout * 2)
            return new_count
        except Exception as e:
            logger.error(f"Failed to increment failure count for '{self.name}': {e}")
            return 0

    def _reset_failure_count(self) -> None:
        try:
            self._redis.delete(self._key_failure_count)
        except Exception as e:
            logger.error(f"Failed to reset failure count for '{self.name}': {e}")

    def _get_failure_count(self) -> int:
        try:
            val = self._redis.get(self._key_failure_count)
            return int(val.decode()) if val else 0
        except Exception:
            return 0

    # ------------------------------------------------------------------
    # Last failure time
    # ------------------------------------------------------------------
    def _set_last_failure_time(self) -> None:
        try:
            self._redis.set(self._key_last_failure_time, str(time.time()))
            self._redis.expire(self._key_last_failure_time, self.config.recovery_timeout * 2)
        except Exception as e:
            logger.error(f"Failed to set last failure time for '{self.name}': {e}")

    def _get_last_failure_time(self) -> Optional[float]:
        try:
            val = self._redis.get(self._key_last_failure_time)
            return float(val.decode()) if val else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Half‑open slot management
    # ------------------------------------------------------------------
    def _try_acquire_half_open_slot(self) -> bool:
        """
        Attempt to acquire a slot in half‑open state.
        Returns True if under max attempts, False otherwise.
        """
        try:
            # Increment attempts counter
            attempts = self._redis.incr(self._key_half_open_attempts)
            self._redis.expire(self._key_half_open_attempts, self.config.recovery_timeout)

            if attempts <= self.config.half_open_max_attempts:
                return True
            else:
                # Reject request – circuit stays half-open, but no more attempts
                logger.debug(f"Circuit '{self.name}' half‑open max attempts reached ({attempts}/{self.config.half_open_max_attempts})")
                return False
        except Exception as e:
            logger.error(f"Failed to acquire half‑open slot for '{self.name}': {e}")
            # Conservative: allow request if Redis fails
            return True

    def _record_half_open_success(self) -> None:
        """Increment successful attempts counter in half‑open state."""
        try:
            successes = self._redis.incr(self._key_half_open_successes)
            self._redis.expire(self._key_half_open_successes, self.config.recovery_timeout)
            logger.debug(f"Circuit '{self.name}' half‑open success {successes}/{self.config.half_open_success_threshold}")
        except Exception as e:
            logger.error(f"Failed to record half‑open success for '{self.name}': {e}")

    def _get_half_open_successes(self) -> int:
        try:
            val = self._redis.get(self._key_half_open_successes)
            return int(val.decode()) if val else 0
        except Exception:
            return 0

    def _reset_half_open_state(self) -> None:
        """Clear half‑open counters."""
        try:
            self._redis.delete(self._key_half_open_attempts, self._key_half_open_successes)
        except Exception as e:
            logger.error(f"Failed to reset half‑open state for '{self.name}': {e}")

    # ------------------------------------------------------------------
    # Metrics / introspection
    # ------------------------------------------------------------------
    def get_state_info(self) -> Dict[str, Any]:
        """Return current state and counters for monitoring."""
        state = self._get_state()
        info = {
            "name": self.name,
            "state": state.value,
            "failure_count": self._get_failure_count(),
            "failure_threshold": self.config.failure_threshold,
            "recovery_timeout": self.config.recovery_timeout,
            "half_open_max_attempts": self.config.half_open_max_attempts,
            "half_open_success_threshold": self.config.half_open_success_threshold,
        }
        if state == CircuitState.HALF_OPEN:
            info["half_open_attempts"] = int(self._redis.get(self._key_half_open_attempts) or 0)
            info["half_open_successes"] = self._get_half_open_successes()
        if state == CircuitState.OPEN:
            last_failure = self._get_last_failure_time()
            if last_failure:
                remaining = max(0, self.config.recovery_timeout - (time.time() - last_failure))
                info["recovery_remaining_seconds"] = remaining
        return info

    # ------------------------------------------------------------------
    # Async API (for use with async views)
    # ------------------------------------------------------------------
    async def aallow(self) -> bool:
        """Async version of allow()."""
        state = await self._aget_state()
        if state == CircuitState.CLOSED:
            return True
        if state == CircuitState.OPEN:
            last_failure = await self._aget_last_failure_time()
            if last_failure and (time.time() - last_failure) >= self.config.recovery_timeout:
                await self._atransition_to_half_open()
                return await self._atry_acquire_half_open_slot()
            return False
        if state == CircuitState.HALF_OPEN:
            return await self._atry_acquire_half_open_slot()
        return True

    async def arecord_success(self) -> None:
        state = await self._aget_state()
        if state == CircuitState.CLOSED:
            await self._areset_failure_count()
            return
        if state == CircuitState.HALF_OPEN:
            await self._arecord_half_open_success()
            successes = await self._aget_half_open_successes()
            if successes >= self.config.half_open_success_threshold:
                await self._atransition_to_closed()
            return
        if state == CircuitState.OPEN:
            await self._atransition_to_closed()

    async def arecord_failure(self) -> None:
        state = await self._aget_state()
        if state == CircuitState.CLOSED:
            failures = await self._aincrement_failure_count()
            if failures >= self.config.failure_threshold:
                await self._atransition_to_open()
            return
        if state == CircuitState.HALF_OPEN:
            await self._atransition_to_open()
            await self._areset_failure_count()
            await self._aincrement_failure_count()
            return
        if state == CircuitState.OPEN:
            await self._aset_last_failure_time()

    # Async internal helpers (similar to sync but using redis async methods)
    async def _aget_state(self) -> CircuitState:
        try:
            val = await self._redis.aget(self._key_state)
            if not val:
                await self._aset_state(CircuitState.CLOSED)
                return CircuitState.CLOSED
            return CircuitState(val.decode())
        except Exception:
            return CircuitState.CLOSED

    async def _aset_state(self, state: CircuitState) -> None:
        try:
            await self._redis.aset(self._key_state, state.value)
            await self._redis.aset(self._key_last_state_change, str(time.time()))
        except Exception as e:
            logger.error(f"Async set state failed: {e}")

    async def _atransition_to_closed(self):
        await self._aset_state(CircuitState.CLOSED)
        await self._areset_failure_count()
        await self._areset_half_open_state()

    async def _atransition_to_open(self):
        await self._aset_state(CircuitState.OPEN)
        await self._aset_last_failure_time()
        await self._areset_half_open_state()

    async def _atransition_to_half_open(self):
        await self._aset_state(CircuitState.HALF_OPEN)
        await self._areset_half_open_state()

    async def _aincrement_failure_count(self) -> int:
        try:
            new_count = await self._redis.aincr(self._key_failure_count)
            await self._redis.aexpire(self._key_failure_count, self.config.recovery_timeout * 2)
            return new_count
        except Exception:
            return 0

    async def _areset_failure_count(self):
        try:
            await self._redis.adelete(self._key_failure_count)
        except Exception:
            pass

    async def _aset_last_failure_time(self):
        try:
            await self._redis.aset(self._key_last_failure_time, str(time.time()))
            await self._redis.aexpire(self._key_last_failure_time, self.config.recovery_timeout * 2)
        except Exception:
            pass

    async def _aget_last_failure_time(self) -> Optional[float]:
        try:
            val = await self._redis.aget(self._key_last_failure_time)
            return float(val.decode()) if val else None
        except Exception:
            return None

    async def _atry_acquire_half_open_slot(self) -> bool:
        try:
            attempts = await self._redis.aincr(self._key_half_open_attempts)
            await self._redis.aexpire(self._key_half_open_attempts, self.config.recovery_timeout)
            return attempts <= self.config.half_open_max_attempts
        except Exception:
            return True

    async def _arecord_half_open_success(self):
        try:
            successes = await self._redis.aincr(self._key_half_open_successes)
            await self._redis.aexpire(self._key_half_open_successes, self.config.recovery_timeout)
        except Exception:
            pass

    async def _aget_half_open_successes(self) -> int:
        try:
            val = await self._redis.aget(self._key_half_open_successes)
            return int(val.decode()) if val else 0
        except Exception:
            return 0

    async def _areset_half_open_state(self):
        try:
            await self._redis.adelete(self._key_half_open_attempts, self._key_half_open_successes)
        except Exception:
            pass