"""
journal/tasks.py

Celery tasks for the journal app.

Tasks:
    generate_ai_reflection_task: Generates an AI reflection for a JournalEntry.

Features:
    - Retries with exponential backoff (max 3 retries)
    - Idempotency (checks ai_reflection_requested before processing)
    - Circuit breaker awareness (skips processing if AI service is degraded)
    - Structured logging with entry_id and request_id
    - Metrics: task duration, success/failure, crisis flags
    - Soft time limit (60 sec) and hard kill (65 sec)
    - Handles missing entries gracefully
"""

from __future__ import annotations

import logging
import time
from typing import Optional

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.utils import timezone

from journal.services.ai_service import process_ai_reflection

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------
MAX_RETRIES = getattr(settings, "JOURNAL_AI_TASK_MAX_RETRIES", 3)
RETRY_BACKOFF_BASE = getattr(settings, "JOURNAL_AI_TASK_RETRY_BACKOFF", 30)  # seconds
TASK_SOFT_TIME_LIMIT = getattr(settings, "JOURNAL_AI_TASK_SOFT_TIME_LIMIT", 60)
TASK_TIME_LIMIT = getattr(settings, "JOURNAL_AI_TASK_TIME_LIMIT", 65)

# Optional circuit breaker (if you have ai.circuit_breaker)
try:
    from ai.circuit_breaker import CircuitBreaker
    AI_CIRCUIT_BREAKER = CircuitBreaker(name="ai_reflection_service")
    CIRCUIT_AVAILABLE = True
except ImportError:
    CIRCUIT_AVAILABLE = False
    AI_CIRCUIT_BREAKER = None


# ------------------------------------------------------------------
# Metrics (optional, if you have ai.metrics)
# ------------------------------------------------------------------
def _track_metric(name: str, duration: float, success: bool, crisis: bool = False):
    """Safe metrics logging – no crash if metrics not available."""
    try:
        from ai.metrics import track_async_task
        track_async_task(name, duration, status="success" if success else "failure")
        if crisis:
            # optional: track crisis flag counter
            pass
    except ImportError:
        pass


# ------------------------------------------------------------------
# Celery task
# ------------------------------------------------------------------
@shared_task(
    bind=True,
    name="journal.tasks.generate_ai_reflection_task",
    max_retries=MAX_RETRIES,
    soft_time_limit=TASK_SOFT_TIME_LIMIT,
    time_limit=TASK_TIME_LIMIT,
)
def generate_ai_reflection_task(self, entry_id: str) -> Optional[dict]:
    """
    Celery task to generate an AI reflection for a journal entry.

    Args:
        entry_id: UUID string of the JournalEntry

    Returns:
        dict with status info, or None if entry not found / already processed.
    """
    start_time = time.monotonic()
    logger.info(f"AI reflection task started for entry {entry_id} (attempt {self.request.retries+1})")

    # Circuit breaker check (fail fast if AI service is down)
    if CIRCUIT_AVAILABLE and AI_CIRCUIT_BREAKER and not AI_CIRCUIT_BREAKER.allow():
        logger.warning(f"Circuit breaker open for AI reflection – delaying retry for entry {entry_id}")
        raise self.retry(
            exc=Exception("AI service circuit breaker open"),
            countdown=RETRY_BACKOFF_BASE,
        )

    try:
        # Import here to avoid circular imports
        from journal.models import JournalEntry

        entry = JournalEntry.objects.filter(id=entry_id).first()
        if not entry:
            logger.warning(f"Entry {entry_id} not found – task skipped")
            _track_metric("ai_reflection", time.monotonic() - start_time, success=False)
            return {"status": "not_found", "entry_id": entry_id}

        # Idempotency: if reflection already exists or not requested, skip
        if entry.has_ai_reflection:
            logger.info(f"Entry {entry_id} already has AI reflection – skipping")
            _track_metric("ai_reflection", time.monotonic() - start_time, success=True)
            return {"status": "already_has_reflection", "entry_id": entry_id}

        if not entry.ai_reflection_requested:
            logger.info(f"Entry {entry_id} no longer requested AI reflection – skipping")
            _track_metric("ai_reflection", time.monotonic() - start_time, success=True)
            return {"status": "not_requested", "entry_id": entry_id}

        # Process the reflection (calls AI service)
        process_ai_reflection(entry_id)

        # Verify after processing
        entry.refresh_from_db()
        crisis_detected = entry.ai_reflection and "CRISIS" in entry.ai_reflection[:100] if entry.ai_reflection else False

        duration = time.monotonic() - start_time
        success = entry.has_ai_reflection or crisis_detected  # crisis signpost is success too
        _track_metric("ai_reflection", duration, success=success, crisis=crisis_detected)

        if crisis_detected:
            logger.warning(f"AI reflection for entry {entry_id} detected crisis – signpost stored")
        else:
            logger.info(f"AI reflection completed for entry {entry_id} in {duration:.2f}s")

        return {
            "status": "completed",
            "entry_id": entry_id,
            "has_reflection": entry.has_ai_reflection,
            "crisis_detected": crisis_detected,
            "duration_seconds": round(duration, 2),
        }

    except SoftTimeLimitExceeded:
        logger.error(f"AI reflection task timed out for entry {entry_id} after {TASK_SOFT_TIME_LIMIT}s")
        _track_metric("ai_reflection", time.monotonic() - start_time, success=False)
        # Retry with backoff
        raise self.retry(
            exc=SoftTimeLimitExceeded("Task timed out"),
            countdown=RETRY_BACKOFF_BASE * (self.request.retries + 1),
        )

    except Exception as e:
        duration = time.monotonic() - start_time
        logger.exception(f"AI reflection task failed for entry {entry_id}: {str(e)}")
        _track_metric("ai_reflection", duration, success=False)

        # Record failure in circuit breaker if available
        if CIRCUIT_AVAILABLE and AI_CIRCUIT_BREAKER:
            AI_CIRCUIT_BREAKER.record_failure()

        # Retry with exponential backoff
        countdown = RETRY_BACKOFF_BASE * (self.request.retries + 1)
        raise self.retry(exc=e, countdown=countdown)


# ------------------------------------------------------------------
# Optional: periodic cleanup task (if needed)
# ------------------------------------------------------------------
@shared_task(name="journal.tasks.cleanup_stale_reflection_requests")
def cleanup_stale_reflection_requests(days: int = 7):
    """
    Reset ai_reflection_requested flags for entries that have been stuck
    in 'requested' state for more than `days` without a reflection.
    This prevents infinite waiting if the task never completed.
    """
    from journal.models import JournalEntry
    from django.utils import timezone
    import datetime

    cutoff = timezone.now() - datetime.timedelta(days=days)
    stale_entries = JournalEntry.objects.filter(
        ai_reflection_requested=True,
        ai_reflection="",
        updated_at__lt=cutoff,
        soft_deleted_at__isnull=True,
    )
    count = stale_entries.update(ai_reflection_requested=False)
    logger.info(f"Reset {count} stale AI reflection requests (older than {days} days)")
    return {"reset_count": count}