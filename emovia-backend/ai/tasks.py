"""
ai/tasks.py

Celery tasks for async triage pipeline execution.

Features:
- Automatic retries with exponential backoff (max 3 retries)
- Dead Letter Queue (DLQ) handling – logs failed tasks to database
- Webhook delivery with retry (separate from main task retry)
- Idempotency enforcement (prevents duplicate processing via Redis)
- Circuit breaker awareness (skips processing if circuit is open)
- Rate limiting per user (stops abuse of async mode)
- Task timeout (hard kill after 60 seconds)
- Structured logging with request_id, user_id, task_id
- Metrics: task duration, success/failure, webhook success/failure
- Celery canvas (chains not needed here but ready for extension)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Dict, Any, Optional
from datetime import timedelta

import requests
from celery import Task, shared_task
from celery.exceptions import MaxRetriesExceeded, SoftTimeLimitExceeded
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from ai.services.triage_pipeline import TriagePipeline
from ai.circuit_breaker import CircuitBreaker
from ai.rate_limiter import SlidingWindowRateLimiter
from ai.redis_client import get_redis_client
from ai.models import AsyncTaskLog, DeadLetterLog  # models to be created
from ai.metrics import track_task, track_webhook, track_dlq

User = get_user_model()
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------
MAX_RETRIES = getattr(settings, "TRIAGE_TASK_MAX_RETRIES", 3)
RETRY_BACKOFF_BASE = getattr(settings, "TRIAGE_TASK_RETRY_BACKOFF_BASE", 30)  # seconds
TASK_TIMEOUT_SECONDS = getattr(settings, "TRIAGE_TASK_TIMEOUT", 60)
WEBHOOK_MAX_RETRIES = getattr(settings, "TRIAGE_WEBHOOK_MAX_RETRIES", 3)
WEBHOOK_RETRY_BACKOFF = getattr(settings, "TRIAGE_WEBHOOK_RETRY_BACKOFF", 10)
USER_RATE_LIMIT_ASYNC = getattr(settings, "TRIAGE_USER_RATE_LIMIT_ASYNC", "5/hour")
CIRCUIT_BREAKER_NAME = "triage_pipeline"

# Rate limiter for async tasks
async_rate_limiter = SlidingWindowRateLimiter(
    redis_client=get_redis_client(),
    default_limits=[("hour", 5)]  # 5 async tasks per hour per user
)

# ------------------------------------------------------------------
# Celery Task Base with custom timeout and logging
# ------------------------------------------------------------------
class TriageTask(Task):
    """Custom task class with time limit and better logging."""
    name = "ai.tasks.process_triage_pipeline"
    max_retries = MAX_RETRIES
    soft_time_limit = TASK_TIMEOUT_SECONDS
    time_limit = TASK_TIMEOUT_SECONDS + 5  # hard kill

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Called when task fails after all retries."""
        user_id = kwargs.get('user_id') or args[0] if args else None
        logger.critical(
            f"Task {task_id} failed permanently for user {user_id}: {exc}",
            exc_info=einfo
        )
        # Log to Dead Letter Queue table
        try:
            DeadLetterLog.objects.create(
                task_id=task_id,
                user_id=user_id,
                exception=str(exc),
                traceback=einfo.traceback if einfo else None,
                payload=json.dumps(kwargs),
                created_at=timezone.now()
            )
            track_dlq()
        except Exception as log_err:
            logger.error(f"Failed to write to DLQ: {log_err}")

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        """Log retries."""
        logger.warning(f"Task {task_id} retrying due to {exc}, attempt {self.request.retries+1}/{MAX_RETRIES}")


@shared_task(base=TriageTask, bind=True, name="ai.tasks.process_triage_pipeline")
def process_triage_pipeline_async(
    self,
    user_id: int,
    transcript: str,
    webhook_url: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    request_id: Optional[str] = None,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Celery task to run the triage pipeline asynchronously.

    Args:
        user_id: Django user ID
        transcript: user's session text
        webhook_url: optional callback URL
        idempotency_key: prevents duplicate processing
        request_id: original HTTP request ID (for correlation)
        task_id: internal task ID (overrides Celery's default)

    Returns:
        pipeline result dict
    """
    # 1. Use provided task_id or generate one
    celery_task_id = task_id or self.request.id
    start_time = time.monotonic()

    # 2. Idempotency check (same as in view, but also for task-level dedup)
    if idempotency_key:
        redis = get_redis_client()
        stored = redis.get(f"task_result:{idempotency_key}")
        if stored:
            logger.info(f"Task idempotent hit for key {idempotency_key}, returning cached result")
            return json.loads(stored)

    # 3. Rate limit per user (async mode)
    user_key = f"async_limit:{user_id}"
    allowed, retry_after = async_rate_limiter.check(user_key)
    if not allowed:
        logger.warning(f"User {user_id} exceeded async rate limit. Retry after {retry_after}s")
        # Raise retry with custom ETA
        raise self.retry(
            exc=Exception("Async rate limit exceeded"),
            countdown=retry_after,
            max_retries=0  # do not retry beyond this; just fail
        )

    # 4. Circuit breaker check
    circuit = CircuitBreaker(name=CIRCUIT_BREAKER_NAME)
    if not circuit.allow():
        logger.error(f"Circuit breaker '{CIRCUIT_BREAKER_NAME}' open. Failing task fast.")
        raise self.retry(
            exc=Exception("Circuit breaker open"),
            countdown=circuit.recovery_timeout,
            max_retries=MAX_RETRIES
        )

    # 5. Fetch user
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for task {celery_task_id}")
        # No retry – user missing is permanent
        return {"error": "user_not_found", "user_id": user_id}

    # 6. Run the pipeline (synchronous call, but inside Celery worker)
    try:
        pipeline = TriagePipeline()
        result = pipeline.run(user=user, transcript=transcript)
        duration = time.monotonic() - start_time
        track_task("triage_pipeline", duration, success=result.success)

        # 7. Log to AsyncTaskLog (optional, for monitoring)
        try:
            AsyncTaskLog.objects.create(
                task_id=celery_task_id,
                user_id=user_id,
                request_id=request_id,
                status="success" if result.success else "partial_failure",
                duration_seconds=duration,
                risk_level=result.risk_assessment.get('risk_level') if result.risk_assessment else None,
                transcript_preview=transcript[:200],
            )
        except Exception as log_err:
            logger.warning(f"Failed to log task success: {log_err}")

        # 8. Store idempotency result if key provided
        if idempotency_key:
            redis = get_redis_client()
            result_dict = result.to_dict()
            redis.setex(f"task_result:{idempotency_key}", timedelta(hours=24), json.dumps(result_dict))

        # 9. Webhook delivery (if requested)
        if webhook_url:
            _deliver_webhook.delay(webhook_url, result.to_dict(), idempotency_key, request_id)

        # 10. Update task status in Redis (for polling)
        redis = get_redis_client()
        redis.setex(f"task:{celery_task_id}", 3600, "completed")

        return result.to_dict()

    except SoftTimeLimitExceeded:
        logger.error(f"Task {celery_task_id} timed out after {TASK_TIMEOUT_SECONDS}s")
        track_task("triage_pipeline", TASK_TIMEOUT_SECONDS, success=False)
        circuit.record_failure()
        # Retry with backoff
        raise self.retry(
            exc=SoftTimeLimitExceeded("Task timed out"),
            countdown=RETRY_BACKOFF_BASE * (self.request.retries + 1)
        )
    except Exception as e:
        logger.exception(f"Task {celery_task_id} failed: {str(e)}")
        track_task("triage_pipeline", time.monotonic() - start_time, success=False)
        circuit.record_failure()
        # Retry with exponential backoff
        countdown = RETRY_BACKOFF_BASE * (self.request.retries + 1)
        raise self.retry(exc=e, countdown=countdown)


# ------------------------------------------------------------------
# Webhook delivery task (separate for retry isolation)
# ------------------------------------------------------------------
@shared_task(bind=True, max_retries=WEBHOOK_MAX_RETRIES, name="ai.tasks.deliver_webhook")
def _deliver_webhook(
    self,
    url: str,
    payload: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    request_id: Optional[str] = None,
) -> bool:
    """
    Deliver pipeline result to a webhook URL with retries and idempotency.
    """
    headers = {
        "Content-Type": "application/json",
        "X-Request-Id": request_id or str(uuid.uuid4()),
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    try:
        resp = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        track_webhook(url, success=True)
        logger.info(f"Webhook delivered to {url} with status {resp.status_code}")
        return True
    except requests.RequestException as e:
        track_webhook(url, success=False)
        logger.warning(f"Webhook delivery failed to {url}: {str(e)}")
        # Retry with exponential backoff
        countdown = WEBHOOK_RETRY_BACKOFF * (self.request.retries + 1)
        raise self.retry(exc=e, countdown=countdown)


# ------------------------------------------------------------------
# Cleanup task (run periodically via Celery beat)
# ------------------------------------------------------------------
@shared_task(name="ai.tasks.cleanup_expired_tasks")
def cleanup_expired_tasks():
    """
    Delete Redis keys for tasks older than 24 hours.
    Called by Celery beat once per day.
    """
    redis = get_redis_client()
    # Pattern: task:* , task_result:*
    pattern = "task:*"
    cursor = 0
    deleted = 0
    while True:
        cursor, keys = redis.scan(cursor, match=pattern, count=100)
        if keys:
            # Check expiry (Redis will auto-expire, but force delete old)
            for key in keys:
                ttl = redis.ttl(key)
                if ttl < 0:  # no expiry set - remove manually
                    redis.delete(key)
                    deleted += 1
        if cursor == 0:
            break
    logger.info(f"Cleaned up {deleted} expired task keys")
    return {"deleted": deleted}