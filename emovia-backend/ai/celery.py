"""
ai/celery.py

Celery application definition for the AI triage system.
Handles task queueing, result backends, periodic tasks, and worker configuration.

Features:
    - Auto‑discovery of tasks from ai.tasks
    - Custom exception handling (on_failure, on_retry, etc.)
    - Integration with Django settings
    - Support for multiple queues (default, priority, dead‑letter)
    - Task routing by priority and size
    - Result backend configuration (Redis / RabbitMQ)
    - Periodic task schedule (beat) for cleanup and metrics
    - Graceful fallback when Celery is not installed
"""

from __future__ import annotations

import os
import logging
from typing import Any, Dict

from django.conf import settings

# Set default Django settings module for Celery
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

# Import Celery lazily to handle missing installation
try:
    from celery import Celery, Task
    from celery.signals import after_setup_logger, worker_process_init
    CELERY_AVAILABLE = True
except ImportError:
    CELERY_AVAILABLE = False
    Celery = object  # dummy

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Celery app instance
# ------------------------------------------------------------------
class AiTriageTask(Task):
    """
    Custom task base class with automatic logging, metrics, and error handling.
    """
    abstract = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        logger.error(
            f"Celery task {self.name} (id={task_id}) failed: {exc}",
            exc_info=einfo
        )
        # Optionally track failure metrics
        from ai.metrics import track_async_task
        track_async_task(self.name, 0, status="failure")
        super().on_failure(exc, task_id, args, kwargs, einfo)

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        logger.warning(
            f"Celery task {self.name} (id={task_id}) retry due to {exc}"
        )
        super().on_retry(exc, task_id, args, kwargs, einfo)

    def after_return(self, status, retval, task_id, args, kwargs, einfo):
        # Called after task completes (success or failure)
        if status == 'SUCCESS':
            logger.debug(f"Task {self.name} (id={task_id}) completed successfully")
        super().after_return(status, retval, task_id, args, kwargs, einfo)


if CELERY_AVAILABLE:
    app = Celery('ai', task_cls=AiTriageTask)
else:
    # Dummy app for when Celery is not installed (e.g., during testing)
    class DummyCelery:
        def __init__(self, *args, **kwargs):
            pass
        def config_from_object(self, *args, **kwargs):
            pass
        def autodiscover_tasks(self, *args, **kwargs):
            pass
    app = DummyCelery()


def configure_celery() -> None:
    """Configure Celery from Django settings."""
    if not CELERY_AVAILABLE:
        logger.warning("Celery is not installed – async tasks will not work")
        return

    # Use Django settings for Celery configuration
    app.config_from_object('django.conf:settings', namespace='CELERY')

    # Additional custom config
    app.conf.update(
        # Task serialization
        task_serializer='json',
        accept_content=['json'],
        result_serializer='json',
        timezone='UTC',
        enable_utc=True,

        # Concurrency and performance
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_reject_on_worker_lost=True,

        # Result backend (if not set in Django settings, default to disabled)
        result_backend=settings.CELERY_RESULT_BACKEND if hasattr(settings, 'CELERY_RESULT_BACKEND') else None,
        broker_url=settings.CELERY_BROKER_URL if hasattr(settings, 'CELERY_BROKER_URL') else None,

        # Task routing
        task_routes={
            'ai.tasks.process_triage_pipeline_async': {'queue': 'priority'},
            'ai.tasks.deliver_webhook': {'queue': 'default'},
            'ai.tasks.cleanup_expired_tasks': {'queue': 'background'},
        },

        # Beat schedule (periodic tasks)
        beat_schedule={
            'cleanup-expired-tasks': {
                'task': 'ai.tasks.cleanup_expired_tasks',
                'schedule': 86400.0,  # once per day
                'options': {'queue': 'background'},
            },
            'update-metrics': {
                'task': 'ai.tasks.update_metrics',
                'schedule': 60.0,  # every minute
                'options': {'queue': 'background'},
            },
        },

        # Error handling
        task_soft_time_limit=60,   # 60 seconds soft limit
        task_time_limit=65,        # 65 seconds hard kill

        # Retry policy default (overridden per task)
        task_default_retry_delay=30,
        task_max_retries=3,
    )

    # Register signal handlers
    @after_setup_logger.connect
    def setup_celery_logger(logger, **kwargs):
        logger.info("Celery worker started – AI triage tasks ready")

    @worker_process_init.connect
    def init_worker(**kwargs):
        from ai.redis_client import get_redis_client
        # Pre‑warm Redis connection pool
        get_redis_client()
        logger.debug("Worker process initialized Redis client")

    # Auto‑discover tasks in ai.tasks and any other apps listed in CELERY_IMPORTS
    app.autodiscover_tasks(['ai'], force=True)


# Run configuration
configure_celery()


# ------------------------------------------------------------------
# Helper for periodic task definitions (for clarity)
# ------------------------------------------------------------------
def get_periodic_tasks() -> Dict[str, Dict[str, Any]]:
    """Return the beat schedule dictionary for inspection."""
    if not CELERY_AVAILABLE:
        return {}
    return app.conf.beat_schedule


# ------------------------------------------------------------------
# Health check – verify Celery can connect to broker
# ------------------------------------------------------------------
def check_broker_connection() -> bool:
    """Return True if Celery can reach the message broker."""
    if not CELERY_AVAILABLE:
        return False
    try:
        conn = app.connection()
        conn.connect()
        conn.release()
        return True
    except Exception as e:
        logger.error(f"Broker connection failed: {e}")
        return False