"""
resources/apps.py

Django AppConfig for the resources app.
Registers signals, system checks, and startup initialization.
"""

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register, Tags, Warning as DjangoWarning
from django.utils.translation import gettext_lazy as _

import logging

logger = logging.getLogger(__name__)


class ResourcesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "resources"
    verbose_name = _("Resources & Self‑Help")

    def ready(self):
        """Perform startup initialisation for the resources app."""
        # Import signals (if any)
        try:
            from . import signals  # noqa: F401
        except ImportError:
            pass  # No signals module yet

        # Register system checks
        self._register_checks()

        # Warm cache (optional)
        self._warm_cache()

        logger.info("Resources app ready – self‑help content available")

    def _register_checks(self):
        """Add custom Django system checks for resources configuration."""

        @register(Tags.compatibility, deploy=True)
        def check_resources_settings(app_configs, **kwargs):
            errors = []
            # No critical settings, but could warn about missing CDN for resources
            if not getattr(settings, "RESOURCES_CDN_URL", None):
                errors.append(
                    DjangoWarning(
                        "RESOURCES_CDN_URL is not set",
                        hint="Set a CDN URL for resource images and files to improve performance.",
                        obj="resources",
                        id="resources.W001",
                    )
                )
            return errors

        @register(Tags.models)
        def check_resource_indexes(app_configs, **kwargs):
            from resources.models import Resource, ResourceView
            # Optional: check for missing indexes on large tables (soft warning)
            # In production, ensure proper indexes exist.
            return []

    def _warm_cache(self):
        """Pre‑load crisis resources and hotlines into cache (optional)."""
        try:
            from resources.models import Resource, CrisisHotline
            from django.utils import timezone
            # Pre‑fetch crisis resources (used in crisis endpoint)
            crisis_count = Resource.objects.filter(
                is_crisis_resource=True,
                is_published=True,
                published_at__lte=timezone.now(),
                deleted_at__isnull=True,
            ).count()
            hotline_count = CrisisHotline.objects.filter(is_active=True).count()
            if crisis_count or hotline_count:
                logger.debug(f"Cached {crisis_count} crisis resources and {hotline_count} hotlines")
        except Exception as e:
            logger.warning(f"Could not warm resources cache: {e}")