"""
triage/models/routing.py

Routing decisions and escalation rules.

A RoutingDecision is the outcome of a triage assessment: where should the user
be directed? (peer, professional, crisis line, etc.)

EscalationRule defines conditions under which an automatic escalation should occur.
"""
from __future__ import annotations
from .assessment import RiskLevel, SeverityScale
import uuid
from django.db import models
from django.utils.translation import gettext_lazy as _


class SupportRoute(models.TextChoices):
    PEER = "peer", _("Peer support")
    PROFESSIONAL = "professional", _("Professional therapist/counsellor")
    CRISIS_LINE = "crisis_line", _("Immediate crisis line")
    SELF_HELP = "self_help", _("Self‑help resources")
    MODERATOR = "moderator", _("Escalate to human moderator")


class RoutingDecision(models.Model):
    """
    The decision made by the triage engine about where to route the user.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assessment = models.OneToOneField(
        "TriageAssessment",
        on_delete=models.CASCADE,
        related_name="routing_decision",
    )
    route = models.CharField(
        max_length=20, choices=SupportRoute.choices, db_index=True
    )
    reason = models.TextField(help_text=_("Explanation of why this route was chosen."))
    confidence = models.FloatField(default=0.0)
    is_automatic = models.BooleanField(
        default=True,
        help_text=_("Whether this decision was made automatically or after moderator review."),
    )

    # If routed to a peer, we might store the recommended peer profile
    recommended_peer = models.ForeignKey(
        "users.PeerProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="routing_recommendations",
    )
    # If routed to professional, store a reference to the referral
    referral_info = models.JSONField(
        null=True, blank=True,
        help_text=_("Details about the professional referral (e.g., provider name, contact)."),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("routing decision")
        verbose_name_plural = _("routing decisions")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["assessment", "route"]),
        ]

    def __str__(self):
        return f"Route for assessment {self.assessment_id}: {self.route}"


class EscalationRule(models.Model):
    """
    A configurable rule that triggers an automatic escalation when certain
    risk factors or scores are met.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    risk_level = models.CharField(
        max_length=15,
        choices=RiskLevel.choices,
        help_text=_("Minimum risk level to trigger this rule."),
    )
    severity = models.CharField(
        max_length=15,
        choices=SeverityScale.choices,
        null=True,
        blank=True,
        help_text=_("Minimum severity to trigger, if any."),
    )
    require_peer_report = models.BooleanField(default=False)
    require_self_harm_signal = models.BooleanField(default=False)
    require_suicide_signal = models.BooleanField(default=False)

    # Action to take
    route_to = models.CharField(
        max_length=20, choices=SupportRoute.choices, default=SupportRoute.MODERATOR
    )
    create_crisis_event = models.BooleanField(default=True)
    notify_moderators = models.BooleanField(default=True)
    notify_emergency_contacts = models.BooleanField(default=False)

    is_active = models.BooleanField(default=True, db_index=True)
    priority = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("escalation rule")
        verbose_name_plural = _("escalation rules")
        ordering = ["priority"]

    def __str__(self):
        return self.name