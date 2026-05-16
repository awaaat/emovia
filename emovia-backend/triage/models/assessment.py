"""
triage/models/assessment.py

Risk assessment and severity scoring.

A TriageAssessment is created whenever the system needs to evaluate a user's
emotional state. It can be triggered automatically (journal, session flags,
time‑based check‑ins) or manually by moderators.

The core output is a risk level and a severity score, but also includes
contextual information used for routing and recommendations.
"""
from __future__ import annotations

import uuid
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class RiskLevel(models.TextChoices):
    NONE = "none", _("No risk")
    LOW = "low", _("Low risk")
    MODERATE = "moderate", _("Moderate risk")
    HIGH = "high", _("High risk")
    CRITICAL = "critical", _("Critical – immediate intervention required")
    
    @classmethod
    def values(cls):
        return [choice[0] for choice in cls.choices]


class SeverityScale(models.TextChoices):
    MILD = "mild", _("Mild distress")
    MODERATE = "moderate", _("Moderate distress")
    SEVERE = "severe", _("Severe distress")
    EXTREME = "extreme", _("Extreme distress – potential crisis")
    
    @classmethod
    def values(cls):
        return [choice[0] for choice in cls.choices]


class TriggerSource(models.TextChoices):
    JOURNAL = "journal", _("Journal entry flagged")
    SESSION_FLAG = "session_flag", _("Flagged during a session")
    SELF_CHECK = "self_check", _("User self‑check‑in")
    MODERATOR = "moderator", _("Moderator initiated")
    PEER_REPORT = "peer_report", _("Peer reported concern")
    SYSTEM = "system", _("Automated system sweep (daily wellbeing check)")
    MOOD_LOG = "mood_log", _("Mood check-in submission")


class TriageAssessment(models.Model):
    """
    Single risk assessment instance.

    One user may have many assessments over time. The output of this assessment
    is used by the RoutingEngine to decide whether the user needs a peer,
    a professional, or immediate crisis intervention.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Who & context
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="triage_assessments",
        db_index=True,
    )
    trigger_source = models.CharField(
        max_length=20, choices=TriggerSource.choices, db_index=True
    )
    trigger_event_id = models.CharField(
        max_length=255,
        blank=True,
        help_text=_("UUID of the triggering event (journal entry, session, etc.)"),
    )
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triages_triggered",
    )

    # Input data (anonymised snippets, never full raw messages)
    text_snippet = models.TextField(
        blank=True,
        help_text=_("Anonymised text snippet used for analysis. Max 1000 chars."),
    )
    mood_score = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        help_text=_("1–10 mood score if provided (from journal mood log)."),
    )
    energy_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )

    # Algorithmic results
    algorithmic_risk = models.CharField(
        max_length=15, choices=RiskLevel.choices, default=RiskLevel.NONE, db_index=True
    )
    algorithmic_severity = models.CharField(
        max_length=15, choices=SeverityScale.choices, null=True, blank=True
    )
    confidence_score = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
        help_text=_("Overall confidence of the algorithmic assessment (0‑1)."),
    )
    risk_factors = models.JSONField(
        default=list,
        help_text=_("List of identified risk factors, e.g. suicidal_ideation, self_harm."),
    )

    # Human override
    override_risk = models.CharField(
        max_length=15, choices=RiskLevel.choices, null=True, blank=True
    )
    override_severity = models.CharField(
        max_length=15, choices=SeverityScale.choices, null=True, blank=True
    )
    override_reason = models.TextField(blank=True)
    overridden_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triage_overrides",
    )
    overridden_at = models.DateTimeField(null=True, blank=True)

    # Resolution
    resolution_status = models.CharField(
        max_length=20,
        choices=[
            ("open", "Open"),
            ("escalated", "Escalated"),
            ("routed", "Routed to support"),
            ("resolved", "Resolved"),
        ],
        default="open",
        db_index=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    soft_deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("triage assessment")
        verbose_name_plural = _("triage assessments")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["resolution_status", "created_at"]),
            models.Index(fields=["algorithmic_risk"]),
            models.Index(fields=["trigger_source", "created_at"]),
        ]

    def __str__(self):
        risk = self.override_risk or self.algorithmic_risk
        return f"Assessment {self.id} – {risk} [{self.resolution_status}]"

    @property
    def effective_risk(self) -> str:
        return self.override_risk or self.algorithmic_risk

    @property
    def effective_severity(self) -> str:
        return self.override_severity or self.algorithmic_severity

    @property
    def is_critical(self) -> bool:
        return self.effective_risk == RiskLevel.CRITICAL

    def clean(self):
        if self.text_snippet and len(self.text_snippet) > 1000:
            from django.core.exceptions import ValidationError
            raise ValidationError("Text snippet must be ≤ 1000 characters.")
        if self.override_risk and not self.overridden_by:
            from django.core.exceptions import ValidationError
            raise ValidationError("Override requires a moderator.")

    def resolve(self, status: str = "resolved") -> None:
        allowed = {"routed", "resolved"}
        if status not in allowed:
            raise ValueError(f"Invalid resolution status: {status}")
        self.resolution_status = status
        self.resolved_at = timezone.now()
        self.save(update_fields=["resolution_status", "resolved_at", "updated_at"])

    def escalate(self) -> None:
        self.resolution_status = "escalated"
        self.save(update_fields=["resolution_status", "updated_at"])

    def soft_delete(self) -> None:
        self.soft_deleted_at = timezone.now()
        self.save(update_fields=["soft_deleted_at", "updated_at"])