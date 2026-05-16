"""
moderation/models/models.py

Safety enforcement layer for user content and behaviour.

Design philosophy
-----------------
- Distinguish from triage: triage = risk to self; moderation = harm to others.
- Automated flagging + user reports + admin actions.
- Content is never deleted permanently (soft‑delete + hashed blocking).
- Repeat offenders tracked via UserModerationHistory.
- All actions audited in ModerationActionLog.

Models
------
  ContentReport         – user‑submitted report (message, user, session)
  ModerationFlag        – automated flag from AI or heuristics
  UserModerationHistory – warnings, bans, appeals (per user)
  BlockedContentHash    – salted hash of known harmful content (for future matching)
  ModerationActionLog   – audit trail of all moderator actions
  ModerationRule        – configurable rule for automatic actions (optional)

All models use UUID PKs and soft‑delete where appropriate.
Foreign keys to User use SET_NULL to survive account deletion.
"""

from __future__ import annotations

import uuid
from typing import Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class ReportCategory(models.TextChoices):
    HARASSMENT = "harassment", _("Harassment or bullying")
    ABUSE      = "abuse",      _("Abusive language")
    SPAM       = "spam",        _("Spam or promotional content")
    SEXUAL     = "sexual",      _("Sexual harassment or exploitation")
    HATE_SPEECH = "hate_speech", _("Hate speech")
    IMPERSONATION = "impersonation", _("Impersonation")
    OTHER      = "other",       _("Other")


class FlagSeverity(models.TextChoices):
    LOW    = "low",     _("Low – informational only")
    MEDIUM = "medium",  _("Medium – review suggested")
    HIGH   = "high",    _("High – auto‑hide message")
    CRITICAL = "critical", _("Critical – immediate block & notify admin")


class ModerationActionType(models.TextChoices):
    WARN = "warn",           _("Warning issued")
    MUTE = "mute",           _("Temporary mute (cannot send messages)")
    BAN = "ban",             _("Temporary ban (cannot use platform)")
    PERMANENT_BAN = "permanent_ban", _("Permanent ban")
    DISMISS = "dismiss",     _("Report/flag dismissed")
    ESCALATE = "escalate",   _("Escalated to human admin")
    BLOCK_CONTENT = "block_content", _("Blocked specific content hash")


class ReportStatus(models.TextChoices):
    PENDING   = "pending",    _("Awaiting review")
    IN_REVIEW = "in_review",  _("Being reviewed")
    RESOLVED  = "resolved",   _("Action taken")
    DISMISSED = "dismissed",  _("No action needed")
    ESCALATED = "escalated",  _("Forwarded to senior admin")


# ---------------------------------------------------------------------------
# 1. User‑submitted report
# ---------------------------------------------------------------------------

class ContentReport(models.Model):
    """
    A user reports inappropriate content (message, user profile, session).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    reporter = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_reports_made",
        help_text=_("User who filed the report. Null if anonymous or deleted."),
    )

    # Reported entity – polymorphic via content_type + object_id
    reported_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_reports_received",
        help_text=_("User being reported (if reporting a user)."),
    )
    reported_message_id = models.UUIDField(
        null=True, blank=True,
        help_text=_("UUID of the Message that was reported."),
        db_index=True,
    )
    reported_session_id = models.UUIDField(
        null=True, blank=True,
        help_text=_("UUID of the MatchSession where the incident occurred."),
        db_index=True,
    )

    category = models.CharField(
        max_length=20,
        choices=ReportCategory.choices,
        db_index=True,
    )
    description = models.TextField(
        blank=True,
        help_text=_("Additional context from the reporter (max 500 characters)."),
    )
    snippet = models.TextField(
        blank=True,
        help_text=_("A copy of the reported message content (for evidence, anonymised)."),
    )

    status = models.CharField(
        max_length=15,
        choices=ReportStatus.choices,
        default=ReportStatus.PENDING,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_reviews_done",
        help_text=_("Moderator who resolved this report."),
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True)

    # For duplicate detection – hash of (reporter, reported_user, snippet, created_within 24h)
    duplicate_hash = models.CharField(
        max_length=64, blank=True, db_index=True,
        help_text=_("SHA256 hash to detect duplicate reports."),
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("content report")
        verbose_name_plural = _("content reports")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["reporter", "status"]),
            models.Index(fields=["reported_user", "status"]),
            models.Index(fields=["reported_message_id"]),
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self):
        return f"Report {self.id} – {self.category} by {self.reporter_id}"


# ---------------------------------------------------------------------------
# 2. Automated flag (AI or heuristics)
# ---------------------------------------------------------------------------

class ModerationFlag(models.Model):
    """
    Automated flag raised by AI or keyword scanning.
    May automatically hide content depending on severity.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Source of the flag
    source = models.CharField(
        max_length=20,
        choices=[
            ("ai_model", "AI Model"),
            ("keyword", "Keyword Filter"),
            ("heuristic", "Rate/Pattern Heuristic"),
            ("user_report", "User Report (converted to flag)"),
        ],
        db_index=True,
    )

    severity = models.CharField(
        max_length=10,
        choices=FlagSeverity.choices,
        default=FlagSeverity.MEDIUM,
        db_index=True,
    )

    # Content being flagged
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_flags_received",
    )
    message_id = models.UUIDField(
        null=True, blank=True, db_index=True,
        help_text=_("Message that triggered the flag."),
    )
    session_id = models.UUIDField(null=True, blank=True, db_index=True)

    # Details
    rule_name = models.CharField(
        max_length=100, blank=True,
        help_text=_("Name of the rule that triggered (e.g. 'harassment_keywords')."),
    )
    confidence = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
        null=True, blank=True,
        help_text=_("AI confidence score if applicable."),
    )
    matched_terms = models.JSONField(
        default=list,
        help_text=_("List of keywords or patterns matched."),
    )
    metadata = models.JSONField(default=dict, blank=True)

    # Action taken automatically
    auto_hidden = models.BooleanField(default=False, help_text=_("Message automatically hidden by this flag."))
    auto_notified_moderator = models.BooleanField(default=False)

    resolved = models.BooleanField(default=False, db_index=True)
    resolved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_flags_resolved",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("moderation flag")
        verbose_name_plural = _("moderation flags")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "severity"]),
            models.Index(fields=["message_id"]),
            models.Index(fields=["resolved", "created_at"]),
        ]

    def __str__(self):
        return f"Flag {self.source}/{self.severity} for user {self.user_id}"


# ---------------------------------------------------------------------------
# 3. User moderation history (warnings, bans, appeals)
# ---------------------------------------------------------------------------

class UserModerationHistory(models.Model):
    """
    Tracks all moderation actions taken against a user.
    One row per action – immutable (append only).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="moderation_history",
    )
    action_type = models.CharField(max_length=15, choices=ModerationActionType.choices, db_index=True)

    # Reason (short + long)
    reason_code = models.CharField(
        max_length=30,
        choices=[
            ("harassment", "Harassment"),
            ("abuse", "Abuse"),
            ("spam", "Spam"),
            ("sexual", "Sexual content"),
            ("hate_speech", "Hate speech"),
            ("ban_evasion", "Ban evasion"),
            ("repeat_offense", "Repeat offense"),
            ("other", "Other"),
        ],
        db_index=True,
    )
    reason_text = models.TextField()

    # Duration (for temporary actions)
    duration_days = models.PositiveIntegerField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Evidence links
    related_report = models.ForeignKey(
        ContentReport,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_actions",
    )
    related_flag = models.ForeignKey(
        ModerationFlag,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_actions",
    )

    # Who applied it
    issued_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_actions_issued",
        help_text=_("Moderator who issued this action."),
    )
    issued_at = models.DateTimeField(default=timezone.now, db_index=True)

    # Appeal state
    appeal_requested = models.BooleanField(default=False)
    appeal_requested_at = models.DateTimeField(null=True, blank=True)
    appeal_reason = models.TextField(blank=True)
    appeal_resolved = models.BooleanField(default=False)
    appeal_resolved_at = models.DateTimeField(null=True, blank=True)
    appeal_decision = models.TextField(blank=True)
    appeal_resolved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_appeals_resolved",
    )

    class Meta:
        verbose_name = _("user moderation history")
        verbose_name_plural = _("user moderation histories")
        ordering = ["-issued_at"]
        indexes = [
            models.Index(fields=["user", "action_type"]),
            models.Index(fields=["user", "expires_at"]),
            models.Index(fields=["appeal_requested", "appeal_resolved"]),
        ]

    def __str__(self):
        return f"{self.user_id} – {self.action_type} on {self.issued_at:%Y-%m-%d}"

    @property
    def is_active(self) -> bool:
        """True if a temporary ban/mute has not yet expired."""
        if self.expires_at is None:
            return False
        return self.expires_at > timezone.now()


# ---------------------------------------------------------------------------
# 4. Blocked content hash (for known harmful content)
# ---------------------------------------------------------------------------

class BlockedContentHash(models.Model):
    """
    Stores salted SHA‑256 hashes of known harmful content.
    Used to block repeat messages without storing raw text.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    hash_hex = models.CharField(
        max_length=64, unique=True, db_index=True,
        help_text=_("SHA‑256 hash of (salt + normalized_content)."),
    )
    salt = models.CharField(max_length=32, help_text=_("Unique salt per entry (rotated periodically)."))
    content_type = models.CharField(
        max_length=20,
        choices=[
            ("message", "Chat message"),
            ("image_hash", "Image perceptual hash"),
            ("url", "URL domain"),
        ],
        default="message",
    )
    added_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="blocked_hashes_added",
    )
    added_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    reason = models.TextField()

    class Meta:
        verbose_name = _("blocked content hash")
        verbose_name_plural = _("blocked content hashes")

    def __str__(self):
        return f"BlockedHash ({self.content_type}) – {self.hash_hex[:12]}…"


# ---------------------------------------------------------------------------
# 5. Moderation action log (audit trail)
# ---------------------------------------------------------------------------

class ModerationActionLog(models.Model):
    """
    Append‑only audit log of every moderation action (human or automated).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Actor (moderator or system)
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_actions_performed",
    )
    actor_type = models.CharField(
        max_length=10,
        choices=[("admin", "Admin"), ("system", "Automated"), ("ai", "AI")],
        default="admin",
    )

    action = models.CharField(max_length=30, choices=ModerationActionType.choices)
    target_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name="moderation_actions_targeted",
    )

    # What triggered this
    source = models.CharField(max_length=20, blank=True)  # "report/123", "flag/456", "manual"
    details = models.JSONField(default=dict)

    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("moderation action log")
        verbose_name_plural = _("moderation action logs")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["actor", "created_at"]),
            models.Index(fields=["target_user", "created_at"]),
            models.Index(fields=["action", "created_at"]),
        ]

    def __str__(self):
        return f"Action {self.action} on {self.target_user_id} by {self.actor_id or self.actor_type}"


# ---------------------------------------------------------------------------
# 6. Moderation rule (optional – configurable rules)
# ---------------------------------------------------------------------------

class ModerationRule(models.Model):
    """
    Configurable rule for automatic actions (keyword, rate, etc.).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True, db_index=True)

    # Trigger conditions
    trigger_type = models.CharField(
        max_length=20,
        choices=[
            ("keyword", "Keyword match"),
            ("rate_limit", "Rate limit exceeded"),
            ("ai_model", "AI classification"),
            ("user_report_count", "Multiple reports"),
        ],
    )
    trigger_config = models.JSONField(default=dict)  # e.g. {"keywords": ["badword1"], "severity": "high"}

    # Resulting action
    action_type = models.CharField(max_length=20, choices=ModerationActionType.choices)
    action_duration_days = models.PositiveIntegerField(null=True, blank=True)

    # Priority (lower number = higher priority)
    priority = models.PositiveSmallIntegerField(default=100)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("moderation rule")
        verbose_name_plural = _("moderation rules")
        ordering = ["priority", "name"]

    def __str__(self):
        return f"{self.name} (active={self.is_active})"