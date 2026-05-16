"""
triage/models/safety_check.py

Real‑time conversation safety checks.

These are triggered during chat sessions to detect risk language
and automatically warn participants or escalate.
"""
from __future__ import annotations
from .assessment import RiskLevel
import uuid
from django.contrib.auth import get_user_model
from django.db import models
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class SafetyCheck(models.Model):
    """
    A single safety check on a message (or set of messages) within a room.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room_id = models.UUIDField(db_index=True, help_text=_("The room where the message was sent."))
    message_id = models.UUIDField(null=True, blank=True, db_index=True)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="safety_checks",
    )
    text_checked = models.TextField(help_text=_("The snippet that was analysed."))

    risk_level = models.CharField(max_length=15, choices=RiskLevel.choices, db_index=True)
    risk_score = models.FloatField(default=0.0)
    risk_factors = models.JSONField(default=list)

    action_taken = models.CharField(
        max_length=50,
        choices=[
            ("none", "No action"),
            ("warn_peer", "Warned peer"),
            ("warn_client", "Warned client"),
            ("escalate_moderator", "Escalated to moderator"),
            ("block_session", "Session blocked temporarily"),
            ("end_session", "Session ended"),
        ],
        default="none",
    )
    escalated = models.BooleanField(default=False, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("safety check")
        verbose_name_plural = _("safety checks")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["room_id", "created_at"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def __str__(self):
        return f"SafetyCheck {self.id} room={self.room_id} risk={self.risk_level}"