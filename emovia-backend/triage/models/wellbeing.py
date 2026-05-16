"""
triage/models/wellbeing.py

Ongoing wellbeing state tracking.

A WellbeingProfile is a denormalised snapshot of the user's current emotional
state, updated periodically and after each assessment or journal entry.
"""
from __future__ import annotations
from django.core.validators import MinValueValidator, MaxValueValidator
from .assessment import RiskLevel
import uuid
from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class WellbeingProfile(models.Model):
    """
    Denormalised wellbeing state for a user.
    One per user, updated automatically by signals/tasks.
    """

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="wellbeing_profile",
        primary_key=True,
    )

    current_mood_score = models.FloatField(
        null=True, blank=True, validators=[MinValueValidator(1.0), MaxValueValidator(10.0)]
    )
    mood_trend = models.CharField(
        max_length=20,
        choices=[
            ("improving", "Improving"),
            ("stable", "Stable"),
            ("declining", "Declining"),
        ],
        null=True,
        blank=True,
    )
    average_sleep_hours = models.FloatField(null=True, blank=True)
    energy_level = models.IntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(10)])
    stress_level = models.IntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(10)])

    risk_level = models.CharField(
        max_length=15,
        choices=RiskLevel.choices,
        default=RiskLevel.NONE,
        db_index=True,
    )

    last_assessment_at = models.DateTimeField(null=True, blank=True)
    last_journal_entry_at = models.DateTimeField(null=True, blank=True)
    last_session_at = models.DateTimeField(null=True, blank=True)

    crisis_count_7d = models.PositiveIntegerField(default=0)
    crisis_count_30d = models.PositiveIntegerField(default=0)

    needs_reassessment = models.BooleanField(default=False, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("wellbeing profile")
        verbose_name_plural = _("wellbeing profiles")

    def __str__(self):
        return f"Wellbeing of {self.user_id}: mood={self.current_mood_score}, risk={self.risk_level}"