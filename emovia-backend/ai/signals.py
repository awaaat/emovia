"""
ai/signals.py

Django signals to automatically trigger AI analysis when relevant content is created or updated.

Supported content types:
    - Journal entries (journal_entry)
    - Chat messages (chat_message)
    - Session transcripts (session)

Triggers:
    - post_save on each content type
    - Optional: post_save on update (if content changed significantly)

Features:
    - Idempotency via AIProcessingTask (unique constraint on source_type+source_id)
    - Async task submission (Celery) with fallback to sync processing
    - Configurable for which content types trigger analysis
    - Delay debouncing (optional) – prevent rapid repeated analysis
    - Logging, error handling, and metrics
"""

import logging
from typing import Type, Any

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.core.cache import cache

from ai.models import AIProcessingTask
from ai.metrics import track_async_task

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Configuration (from Django settings with defaults)
# ------------------------------------------------------------------
AI_AUTO_ANALYZE_ENABLED = getattr(settings, "AI_AUTO_ANALYZE_ENABLED", True)
AI_ANALYZE_MODELS = getattr(settings, "AI_ANALYZE_MODELS", {
    "journal_entry": "journal.JournalEntry",
    "chat_message": "chat.Message",
    "session": "chat.Session",
})
AI_TRIGGER_ON_UPDATE = getattr(settings, "AI_TRIGGER_ON_UPDATE", False)
AI_DEBOUNCE_SECONDS = getattr(settings, "AI_DEBOUNCE_SECONDS", 5)  # ignore duplicates within 5s
AI_ASYNC_ALWAYS = getattr(settings, "AI_ASYNC_ALWAYS", True)  # use Celery; else sync

# ------------------------------------------------------------------
# Helper: Get content type key from model
# ------------------------------------------------------------------
def _get_content_type(model) -> str | None:
    """Map a model class to the source_type used in AIProcessingTask."""
    for source_type, app_label_model in AI_ANALYZE_MODELS.items():
        if app_label_model == f"{model._meta.app_label}.{model.__name__}":
            return source_type
    return None

# ------------------------------------------------------------------
# Signal handlers (for each content type)
# ------------------------------------------------------------------
def _trigger_ai_analysis(sender, instance, created: bool, **kwargs):
    """
    Generic signal handler called after save of any monitored model.
    """
    if not AI_AUTO_ANALYZE_ENABLED:
        return

    # Skip updates unless explicitly configured
    if not created and not AI_TRIGGER_ON_UPDATE:
        return

    # Determine content type
    source_type = _get_content_type(sender)
    if not source_type:
        return  # model not configured for AI analysis

    source_id = str(instance.pk)

    # Debounce: avoid processing the same content multiple times in rapid succession
    if AI_DEBOUNCE_SECONDS > 0:
        debounce_key = f"ai:debounce:{source_type}:{source_id}"
        if cache.get(debounce_key):
            logger.debug(f"Skipping AI analysis for {source_type}:{source_id} – within debounce window")
            return
        cache.set(debounce_key, True, AI_DEBOUNCE_SECONDS)

    # Get or create processing task (idempotency)
    try:
        task = AIProcessingTask.enqueue(
            source_type=source_type,
            source_id=source_id,
            user=getattr(instance, 'user', None) or getattr(instance, 'author', None)
        )
    except Exception as e:
        logger.error(f"Failed to enqueue AI processing task for {source_type}:{source_id}: {e}")
        return

    # If task already existed and is not in failed/queued state, skip
    if task.status not in (AIProcessingTask.QUEUED, AIProcessingTask.FAILED):
        logger.debug(f"Task {task.id} already {task.status} – skipping")
        return

    # Submit to Celery (async) or run sync
    if AI_ASYNC_ALWAYS:
        try:
            from ai.tasks import process_triage_pipeline_async
            # Transaction‑aware: delay task until after commit to avoid race conditions
            from django.db.transaction import on_commit
            on_commit(lambda: process_triage_pipeline_async.delay(
                user_id=task.user_id,
                transcript=_get_content_text(instance),
                idempotency_key=str(task.id),
                request_id=None,
            ))
            logger.info(f"Submitted async AI analysis for {source_type}:{source_id} (task {task.id})")
            track_async_task("triage_pipeline", 0, status="queued")
        except Exception as e:
            logger.error(f"Failed to submit Celery task for {source_type}:{source_id}: {e}")
    else:
        # Sync fallback (not recommended in production)
        from ai.services.triage_pipeline import TriagePipeline
        pipeline = TriagePipeline()
        user = getattr(instance, 'user', None) or getattr(instance, 'author', None)
        text = _get_content_text(instance)
        try:
            result = pipeline.run(user, text)
            task.status = AIProcessingTask.COMPLETED
            task.save(update_fields=['status'])
            logger.info(f"Sync AI analysis completed for {source_type}:{source_id}")
        except Exception as e:
            task.status = AIProcessingTask.FAILED
            task.error_message = str(e)
            task.save(update_fields=['status', 'error_message'])
            logger.exception(f"Sync AI analysis failed for {source_type}:{source_id}")

# ------------------------------------------------------------------
# Helper: extract text content from different model types
# ------------------------------------------------------------------
def _get_content_text(instance) -> str:
    """Extract the main text field from the instance (polymorphic)."""
    # Try common field names
    for field_name in ['text', 'content', 'body', 'message', 'transcript']:
        if hasattr(instance, field_name):
            val = getattr(instance, field_name)
            if isinstance(val, str):
                return val
            if callable(val):
                return val()
    # Fallback: try to get string representation
    return str(instance)

# ------------------------------------------------------------------
# Dynamically register signals for all configured models
# ------------------------------------------------------------------
def register_signals():
    """Register post_save signals for all models defined in AI_ANALYZE_MODELS."""
    from django.apps import apps
    for source_type, model_path in AI_ANALYZE_MODELS.items():
        try:
            app_label, model_name = model_path.split('.')
            model = apps.get_model(app_label, model_name)
            post_save.connect(_trigger_ai_analysis, sender=model, weak=False)
            logger.info(f"Registered AI signal for {model_path} (source_type={source_type})")
        except Exception as e:
            logger.error(f"Failed to register AI signal for {model_path}: {e}")

# ------------------------------------------------------------------
# Exported signal receivers (for explicit connection in apps.py)
# ------------------------------------------------------------------
# Instead of using @receiver decorator on each model, we register dynamically.
# This list is empty but kept for consistency.
signal_receivers = []


# ------------------------------------------------------------------
# Manual trigger function for calling from other parts of the system
# ------------------------------------------------------------------
def trigger_ai_analysis(source_type: str, source_id: str, user, text: str):
    """
    Programmatically trigger AI analysis for arbitrary content.
    Useful for bulk imports or manual reprocessing.

    Args:
        source_type: one of 'journal_entry', 'chat_message', 'session'
        source_id: string UUID of the source object
        user: User instance
        text: the content text to analyze
    """
    if not AI_AUTO_ANALYZE_ENABLED:
        logger.warning("AI analysis disabled – trigger ignored")
        return

    # Create or get task
    task, created = AIProcessingTask.objects.get_or_create(
        source_type=source_type,
        source_id=source_id,
        defaults={'user': user}
    )
    if not created and task.status != AIProcessingTask.FAILED:
        logger.debug(f"Task {task.id} already exists with status {task.status} – not retriggering")
        return

    # Submit async
    if AI_ASYNC_ALWAYS:
        from ai.tasks import process_triage_pipeline_async
        from django.db.transaction import on_commit
        on_commit(lambda: process_triage_pipeline_async.delay(
            user_id=user.id if user else None,
            transcript=text,
            idempotency_key=str(task.id),
            request_id=None,
        ))
        logger.info(f"Manual AI trigger submitted for {source_type}:{source_id}")
    else:
        # Sync fallback
        from ai.services.triage_pipeline import TriagePipeline
        pipeline = TriagePipeline()
        result = pipeline.run(user, text)
        return result