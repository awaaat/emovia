"""
triage/models/moderation.py

Moderation escalations, follow-up tasks, and audit logs.
"""
from __future__ import annotations

import uuid
from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class ModerationEscalation(models.Model):

    class EscalationStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        ACKNOWLEDGED = "acknowledged", _("Acknowledged")
        RESOLVED = "resolved", _("Resolved")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assessment = models.ForeignKey(
        "TriageAssessment",
        on_delete=models.CASCADE,
        related_name="escalations",
    )
    crisis_event = models.ForeignKey(
        "CrisisEvent",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="escalations",
    )
    moderator = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_escalations",
    )
    status = models.CharField(
        max_length=20,
        choices=EscalationStatus.choices,
        default=EscalationStatus.PENDING,
        db_index=True,
    )
    notes = models.TextField(blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("moderation escalation")
        verbose_name_plural = _("moderation escalations")
        ordering = ["-created_at"]

    def __str__(self):
        return f"Escalation {self.id} – {self.status}"

    def acknowledge(self, moderator):
        self.moderator = moderator
        self.status = self.EscalationStatus.ACKNOWLEDGED
        self.acknowledged_at = timezone.now()
        self.save(update_fields=["moderator", "status", "acknowledged_at"])

    def resolve(self, notes=""):
        self.status = self.EscalationStatus.RESOLVED
        self.notes = notes
        self.resolved_at = timezone.now()
        self.save(update_fields=["status", "notes", "resolved_at"])


class FollowUpTask(models.Model):

    class FollowUpStatus(models.TextChoices):
        PENDING = "pending", _("Pending")
        IN_PROGRESS = "in_progress", _("In progress")
        COMPLETED = "completed", _("Completed")
        CANCELLED = "cancelled", _("Cancelled")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="follow_up_tasks",
    )
    assessment = models.ForeignKey(
        "TriageAssessment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="follow_up_tasks",
    )
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_follow_up_tasks",
    )
    status = models.CharField(
        max_length=20,
        choices=FollowUpStatus.choices,
        default=FollowUpStatus.PENDING,
        db_index=True,
    )
    notes = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("follow-up task")
        verbose_name_plural = _("follow-up tasks")
        ordering = ["due_at"]

    def __str__(self):
        return f"FollowUpTask {self.id} – {self.status}"

    def complete(self, notes=""):
        self.status = self.FollowUpStatus.COMPLETED
        self.notes = notes
        self.completed_at = timezone.now()
        self.save(update_fields=["status", "notes", "completed_at", "updated_at"])


class TriageAuditLog(models.Model):

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="triage_audit_logs",
    )
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=100)
    target_id = models.CharField(max_length=255)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("triage audit log")
        verbose_name_plural = _("triage audit logs")
        ordering = ["-created_at"]

    def __str__(self):
        return f"AuditLog {self.id} – {self.action} on {self.target_type}:{self.target_id}"