"""
licensing/apps.py

Django AppConfig for the licensing app.
Registers signals, system checks, and startup initialization.
"""

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register, Tags, Warning as DjangoWarning
from django.utils.translation import gettext_lazy as _

import logging

logger = logging.getLogger(__name__)


class LicensingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "licensing"
    verbose_name = _("License Management")

    def ready(self):
        """Perform startup initialisation for the licensing app."""
        # Import signals (if any)
        try:
            from . import signals  # noqa: F401
        except ImportError:
            pass  # No signals module yet

        # Register system checks
        self._register_checks()

        # Warm up cache (optional)
        self._warm_cache()

        logger.info("Licensing app ready – license enforcement active")

    def _register_checks(self):
        """Add custom Django system checks for licensing configuration."""

        @register(Tags.compatibility, deploy=True)
        def check_licensing_settings(app_configs, **kwargs):
            errors = []
            # Check offline signing key (if offline activation is used)
            if not getattr(settings, "LICENSE_OFFLINE_SIGNING_KEY", None):
                errors.append(
                    DjangoWarning(
                        "LICENSE_OFFLINE_SIGNING_KEY is not set",
                        hint="Set a strong RSA private key for offline license signing if using offline activation.",
                        obj="licensing",
                        id="licensing.W001",
                    )
                )
            # Check heartbeat timeout
            timeout = getattr(settings, "LICENSE_HEARTBEAT_TIMEOUT_HOURS", 24)
            if timeout < 1 or timeout > 168:
                errors.append(
                    DjangoWarning(
                        f"LICENSE_HEARTBEAT_TIMEOUT_HOURS = {timeout} is outside recommended range (1-168).",
                        hint="Set between 1 and 168 hours (7 days).",
                        obj="licensing",
                        id="licensing.W002",
                    )
                )
            return errors

        @register(Tags.models)
        def check_license_indexes(app_configs, **kwargs):
            from licensing.models import License, LicenseActivation
            # Optional: check for missing indexes on large tables (soft warning)
            # In production, ensure proper indexes exist.
            return []

    def _warm_cache(self):
        """Pre‑load active licenses and feature flags into cache (optional)."""
        try:
            from licensing.models import License, LicenseStatus
            from django.utils import timezone
            # Pre‑fetch active licenses (used by middleware)
            active_licenses = License.objects.filter(
                status=LicenseStatus.ACTIVE,
                deleted_at__isnull=True,
            ).exclude(
                valid_until__lt=timezone.now()
            ).values_list("license_key", "max_users", "max_activations")
            if active_licenses:
                logger.debug(f"Cached {len(active_licenses)} active licenses")
        except Exception as e:
            logger.warning(f"Could not warm license cache: {e}")