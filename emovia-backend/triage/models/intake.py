"""
triage/models/intake.py

Intake assessments conducted when a user first joins or during re‑evaluation.
Collects self‑reported emotional state, risk factors, and support needs.
"""
from __future__ import annotations

import uuid
from django.contrib.auth import get_user_model
from django.db import models
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class IntakeAssessment(models.Model):
    """
    A structured intake form filled by the user (or moderator during onboarding).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="intake_assessments"
    )
    conducted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="intake_conducted",
    )

    # Self‑reported feelings
    feeling_anxious = models.BooleanField(default=False)
    feeling_depressed = models.BooleanField(default=False)
    feeling_stressed = models.BooleanField(default=False)
    feeling_lonely = models.BooleanField(default=False)
    feeling_hopeless = models.BooleanField(default=False)
    feeling_angry = models.BooleanField(default=False)

    # Risk indicators
    thoughts_self_harm = models.BooleanField(default=False)
    thoughts_suicide = models.BooleanField(default=False)
    has_plan = models.BooleanField(default=False)
    has_means = models.BooleanField(default=False)

    # Support needs
    wants_peer_support = models.BooleanField(default=False)
    wants_professional_support = models.BooleanField(default=False)
    wants_crisis_resources = models.BooleanField(default=False)

    # Current coping
    has_support_network = models.BooleanField(default=False)
    has_safety_plan = models.BooleanField(default=False)

    notes = models.TextField(blank=True)

    completed_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("intake assessment")
        verbose_name_plural = _("intake assessments")
        ordering = ["-completed_at"]

    def __str__(self):
        return f"Intake for {self.user_id} at {self.completed_at}"