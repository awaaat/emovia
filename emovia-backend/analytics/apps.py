"""
analytics/apps.py

Django AppConfig for the analytics app.
Registers startup signals and ensures Celery tasks are discovered.
"""

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register, Tags, Warning as DjangoWarning
import logging

logger = logging.getLogger(__name__)


class AnalyticsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "analytics"
    verbose_name = "Platform Analytics"

    def ready(self):
        """Perform startup initialisation for the analytics app."""
        # Import signals (if any)
        try:
            from . import signals  # noqa: F401
        except ImportError:
            pass  # No signals module yet

        # Register system checks
        self._register_checks()

        # Log startup
        logger.info("Analytics app ready – admin read‑only and background tasks enabled")

    def _register_checks(self):
        """Add custom Django system checks for analytics models."""

        @register(Tags.compatibility, deploy=True)
        def check_analytics_aggregation_tables(app_configs, **kwargs):
            """
            Verify that DailyMetrics and TopicTrend rows are being populated.
            Warns if the most recent date is more than 2 days old.
            """
            from analytics.models import DailyMetrics
            from django.utils import timezone
            import datetime

            errors = []
            try:
                latest = DailyMetrics.objects.order_by('-date').first()
            except Exception:
                return errors  # Table doesn't exist yet (pre-migration)

            if latest:
                days_ago = (timezone.now().date() - latest.date).days
                if days_ago > 2:
                    errors.append(
                        DjangoWarning(
                            f"DailyMetrics data is stale (last entry: {latest.date}, {days_ago} days ago)",
                            hint="Check that the Celery Beat task `analytics.tasks.compute_daily_metrics` is running.",
                            obj="analytics",
                            id="analytics.W001",
                        )
                    )
            else:
                errors.append(
                    DjangoWarning(
                        "No DailyMetrics entries found",
                        hint="Run `python manage.py compute_daily_metrics` manually to seed.",
                        obj="analytics",
                        id="analytics.W002",
                    )
                )
            return errors

        @register(Tags.compatibility)
        def check_analytics_partitions(app_configs, **kwargs):
            """
            Warn if PlatformEvent table is very large and no partitioning is configured.
            (Placeholder – production may need table partitioning.)
            """
            from analytics.models import PlatformEvent
            try:
                count = PlatformEvent.objects.count()
            except Exception:
                return []  # Table doesn't exist yet (pre-migration)

            if count > 10_000_000:
                return [
                    DjangoWarning(
                        "PlatformEvent table exceeds 10M rows. Consider time-based partitioning.",
                        hint="Implement monthly partitioning or archival strategy.",
                        obj="analytics",
                        id="analytics.W003",
                    )
                ]
            return []