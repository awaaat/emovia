"""
triage/models/safety.py

Crisis events and safety plans.

CrisisEvent is an immutable audit record of a crisis incident.
SafetyPlan and SafetyPlanVersion store personalised safety plans,
versioned for full history.
"""
from __future__ import annotations
from .assessment import RiskLevel
import uuid
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class CrisisEvent(models.Model):
    """
    Immutable record of a crisis incident.
    Once created, fields are never updated.
    """

    class EventType(models.TextChoices):
        CRISIS_DETECTED = "crisis_detected", _("Crisis detected")
        SELF_HARM_RISK = "self_harm_risk", _("Self‑harm risk")
        SUICIDE_RISK = "suicide_risk", _("Suicide risk")
        EMERGENCY_CONTACTED = "emergency_contacted", _("External help contacted")
        SAFETY_PLAN_ACTIVATED = "safety_plan_activated", _("Safety plan activated")
        USER_PANIC = "user_panic", _("Panic button pressed")
        MODERATOR_ESCALATED = "moderator_escalated", _("Escalated to moderator")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="crisis_events",
    )
    assessment = models.ForeignKey(
        "TriageAssessment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crisis_events",
    )
    event_type = models.CharField(max_length=30, choices=EventType.choices)
    risk_level_at_time = models.CharField(max_length=15, choices=RiskLevel.choices)

    description = models.TextField(
        help_text=_("Human‑readable summary – never raw user content.")
    )
    action_taken = models.TextField(blank=True)
    external_ref = models.CharField(
        max_length=200,
        blank=True,
        help_text=_("Case number or reference from external services."),
    )

    # Chain of corrections
    supersedes = models.OneToOneField(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="superseded_by",
    )

    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("crisis event")
        verbose_name_plural = _("crisis events")
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["user", "occurred_at"]),
            models.Index(fields=["assessment"]),
            models.Index(fields=["event_type", "occurred_at"]),
        ]

    def __str__(self):
        return f"CrisisEvent {self.id} – {self.event_type} for {self.user_id}"


class SafetyPlan(models.Model):
    """
    A personalised safety plan for a user.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="safety_plans"
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="created_safety_plans",
    )
    active_version = models.OneToOneField(
        "SafetyPlanVersion",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="active_for_plan",
    )
    is_archived = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("safety plan")
        verbose_name_plural = _("safety plans")
        ordering = ["-created_at"]

    def __str__(self):
        return f"SafetyPlan {self.id} for {self.user_id}"


class SafetyPlanVersion(models.Model):
    """
    Immutable version of a safety plan.
    """

    plan = models.ForeignKey(
        SafetyPlan, on_delete=models.CASCADE, related_name="versions"
    )
    version_number = models.PositiveIntegerField()
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="safety_plan_versions_created",
    )

    warning_signs = models.TextField(blank=True)
    coping_strategies = models.TextField(blank=True)
    people_places = models.TextField(blank=True)
    professionals = models.TextField(blank=True)
    environment_safety = models.TextField(blank=True)
    reasons_to_live = models.TextField(blank=True)

    approved = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("safety plan version")
        verbose_name_plural = _("safety plan versions")
        unique_together = [("plan", "version_number")]
        ordering = ["plan", "-version_number"]

    def __str__(self):
        return f"SafetyPlanVersion v{self.version_number} for plan {self.plan_id}"
class EmergencyContact(models.Model):
    """
    Emergency contact information for a user.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="emergency_contacts",
    )
    name = models.CharField(max_length=255)
    phone = models.CharField(max_length=20)
    relationship = models.CharField(max_length=100)
    is_primary = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.relationship}) for {self.user_id}"