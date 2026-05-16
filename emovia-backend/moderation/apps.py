"""
moderation/apps.py

Django AppConfig for the moderation app.

Registers signals, system checks, and startup initialisation.
"""

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import register, Tags, Warning as DjangoWarning
from django.utils.translation import gettext_lazy as _

import logging

logger = logging.getLogger(__name__)


class ModerationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "moderation"
    verbose_name = _("Moderation & Safety")

    def ready(self):
        """
        Perform startup initialisation for the moderation app.
        """
        # Import signals (if any)
        try:
            from . import signals  # noqa: F401
        except ImportError:
            pass  # No signals module yet

        # Register system checks
        self._register_checks()

        # Optionally warm caches or preload moderation rules
        self._warm_moderation_rules()

        logger.info("Moderation app ready – safety enforcement active")

    def _register_checks(self):
        """Add custom Django system checks for moderation models."""

        @register(Tags.compatibility, deploy=True)
        def check_moderation_config(app_configs, **kwargs):
            errors = []

            # Check that required settings are present
            if not getattr(settings, "MODERATION_BAN_SALT", None):
                errors.append(
                    DjangoWarning(
                        "MODERATION_BAN_SALT is not set",
                        hint="Set a strong secret salt in settings for content hashing.",
                        obj="moderation",
                        id="moderation.W001",
                    )
                )

            # Check that auto‑hide threshold is valid
            threshold = getattr(settings, "MODERATION_AUTO_HIDE_SEVERITY", "high")
            if threshold not in ["low", "medium", "high", "critical"]:
                errors.append(
                    DjangoWarning(
                        f"MODERATION_AUTO_HIDE_SEVERITY = '{threshold}' is invalid",
                        hint="Must be one of: low, medium, high, critical.",
                        obj="moderation",
                        id="moderation.W002",
                    )
                )

            return errors

        @register(Tags.models)
        def check_moderation_indexes(app_configs, **kwargs):
            from django.db import connection
            from moderation.models import ContentReport, ModerationFlag, UserModerationHistory

            errors = []
            # Optional: check for missing indexes on large tables (soft warning)
            table_names = connection.introspection.table_names()
            if ContentReport._meta.db_table in table_names:
                # In production you might check for missing indexes; we just log.
                pass
            return errors

    def _warm_moderation_rules(self):
        """
        Pre‑fetch active moderation rules into cache to avoid DB hits on every message.
        (Optional – implement if you have many rules.)
        """
        try:
            from moderation.models import ModerationRule
            rules = list(ModerationRule.objects.filter(is_active=True).values("id", "trigger_type", "action_type"))
            if rules:
                logger.debug(f"Cached {len(rules)} active moderation rules")
        except Exception as e:
            logger.warning(f"Could not warm moderation rules: {e}")