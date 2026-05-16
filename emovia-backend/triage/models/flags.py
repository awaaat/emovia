"""
triage/models/flags.py

Conversation safety flags raised by peers or automatically.
"""
from __future__ import annotations

import uuid
from django.contrib.auth import get_user_model
from django.db import models
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class ConversationFlag(models.Model):
    """
    A flag on a specific conversation (room) indicating concern.
    """

    class FlagReason(models.TextChoices):
        CRISIS_LANGUAGE = "crisis_language", _("Crisis language detected")
        SELF_HARM = "self_harm", _("Self‑harm mentioned")
        SUICIDE = "suicide", _("Suicide mentioned")
        ABUSIVE = "abusive", _("Abusive or harmful behaviour")
        OTHER = "other", _("Other concern")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room_id = models.UUIDField(db_index=True)
    raised_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="flags_raised",
    )
    reason = models.CharField(max_length=30, choices=FlagReason.choices)
    description = models.TextField(blank=True)
    is_resolved = models.BooleanField(default=False, db_index=True)
    resolved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="flags_resolved",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("conversation flag")
        verbose_name_plural = _("conversation flags")
        ordering = ["-created_at"]

    def __str__(self):
        return f"Flag {self.id} room={self.room_id} reason={self.reason}"