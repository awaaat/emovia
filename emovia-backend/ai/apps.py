"""
ai/apps.py

Django AppConfig for the Silent AI Intelligence Layer.
Handles startup initialization, signal registration, and health checks.
"""

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register, Tags, Warning as DjangoWarning
import logging

logger = logging.getLogger(__name__)


class AIConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ai"
    verbose_name = "Silent AI Intelligence Layer"

    def ready(self):
        """Run startup initialisation for the AI app."""
        # Import signals only when the app is ready (prevents circular imports)
        from . import signals  # noqa: F401

        # Optional: warm up the Redis connection pool
        self._warm_redis_pool()

        # Optional: verify Celery is configured if async mode is enabled
        self._check_celery()

        # Register Django system checks
        self._register_checks()

        logger.info("AI app ready – signal handlers registered and resources warmed")

    def _warm_redis_pool(self):
        """Pre‑warm Redis connection to avoid first‑request latency."""
        try:
            from .redis_client import get_redis_client
            client = get_redis_client()
            client.ping()
            logger.debug("Redis connection pool warmed up")
        except Exception as e:
            logger.warning(f"Redis warm‑up failed (non‑critical): {e}")

    def _check_celery(self):
        """Verify Celery is properly configured when using async tasks."""
        if getattr(settings, "CELERY_BROKER_URL", None):
            try:
                from .celery import check_broker_connection
                if not check_broker_connection():
                    logger.error("Celery broker connection failed – async tasks will not work")
            except ImportError:
                logger.warning("Celery not installed – async tasks unavailable")
            except Exception as e:
                logger.error(f"Celery broker check error: {e}")

    def _register_checks(self):
        """Add custom Django system checks for the AI app."""
        @register(Tags.compatibility, deploy=True)
        def check_ai_requirements(app_configs, **kwargs):
            errors = []
            # Check for minimum required environment variables
            required_env = ["SECRET_KEY"]  # plus others if needed
            for env_var in required_env:
                if not getattr(settings, env_var, None) and not getattr(settings, env_var, ""):
                    errors.append(
                        DjangoWarning(
                            f"{env_var} is not set",
                            hint="Set this in environment or settings",
                            obj="ai",
                            id="ai.E001",
                        )
                    )
            # Check that required models have been migrated
            try:
                from django.apps import apps
                models = [
                    "AIProcessingTask", "AIEmotionDetection", "AIIntentDetection",
                    "AIRiskFlag", "AsyncTaskLog", "DeadLetterLog"
                ]
                for model_name in models:
                    apps.get_model("ai", model_name)
            except LookupError:
                errors.append(
                    DjangoWarning(
                        "AI models missing – run migrations",
                        hint="Execute: python manage.py migrate ai",
                        obj="ai",
                        id="ai.E002",
                    )
                )
            return errors

        # Register check for Celery integration (if used)
        if getattr(settings, "CELERY_BROKER_URL", None):
            @register(Tags.compatibility, deploy=True)
            def check_celery_integration(app_configs, **kwargs):
                from .celery import check_broker_connection
                if not check_broker_connection():
                    return [
                        DjangoWarning(
                            "Celery broker is not reachable",
                            hint="Check CELERY_BROKER_URL and Redis/RabbitMQ service",
                            obj="ai",
                            id="ai.E003",
                        )
                    ]
                return []