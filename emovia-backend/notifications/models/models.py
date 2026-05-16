"""
notifications/models.py

Notification persistence layer for the Emovia platform.

Architecture
------------
  Notifications are created by platform events (match found, message received,
  session reminders) and delivered via two channels:

    1. In-app  — written to this table; polled or pushed via WebSocket.
    2. Email   — rendered from templates and dispatched by Celery tasks.
    3. Push    — FCM/APNS payloads dispatched by Celery tasks (future).

  Delivery state is tracked per-channel so a notification can be in-app
  delivered but email-pending independently.

Models
------
  NotificationPreference  — per-user opt-in/opt-out per notification type
                            and per channel (in-app, email, push).
  Notification            — one row per notification event per user.
  NotificationDelivery    — per-channel delivery record for each Notification.
  PushToken               — FCM / APNS device tokens for push delivery.

Design principles
-----------------
  - Notifications are NEVER hard-deleted; the user can archive/dismiss them.
  - UUIDs as PKs — no sequential ID leakage.
  - All notification types live in NotificationType.choices so preferences
    can be managed without schema changes.
  - channel_data JSONField carries type-specific routing info (room_id,
    session_id, peer_id, etc.) for deep-linking on the frontend.
  - Email / push dispatch is always async (Celery). In-app is sync
    (written inline in the service that raises the event).
"""
from __future__ import annotations

import uuid
from typing import Any

from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Notification type registry
# ---------------------------------------------------------------------------

class NotificationType(models.TextChoices):
    # ── Matching ──────────────────────────────────────────────────────
    MATCH_FOUND          = "match_found",          _("Match found")
    MATCH_ACCEPTED       = "match_accepted",        _("Peer accepted your request")
    MATCH_DECLINED       = "match_declined",        _("Peer declined — searching again")
    MATCH_EXPIRED        = "match_expired",         _("Match request expired")
    MATCH_QUEUED         = "match_queued",          _("Added to queue")

    # ── Sessions ──────────────────────────────────────────────────────
    SESSION_STARTING     = "session_starting",     _("Session is starting")
    SESSION_REMINDER     = "session_reminder",     _("Upcoming session reminder")
    SESSION_COMPLETED    = "session_completed",    _("Session completed")
    SESSION_CANCELLED    = "session_cancelled",    _("Session cancelled")

    # ── Messages ──────────────────────────────────────────────────────
    NEW_MESSAGE          = "new_message",          _("New message received")
    UNREAD_MESSAGES      = "unread_messages",      _("Unread messages digest")

    # ── Calls ─────────────────────────────────────────────────────────
    CALL_INCOMING        = "call_incoming",        _("Incoming call")
    CALL_MISSED          = "call_missed",          _("Missed call")

    # ── Peer pipeline ─────────────────────────────────────────────────
    APPLICATION_RECEIVED = "application_received", _("Application received")
    VETTING_UPDATE       = "vetting_update",       _("Vetting status update")
    TRAINING_ASSIGNED    = "training_assigned",    _("Training module assigned")
    TRAINING_COMPLETE    = "training_complete",    _("Training completed — pending review")
    PEER_ACTIVATED       = "peer_activated",       _("Your account is now active")
    PEER_SUSPENDED       = "peer_suspended",       _("Account suspended")

    # ── Account ───────────────────────────────────────────────────────
    EMAIL_VERIFIED       = "email_verified",       _("Email address verified")
    PASSWORD_CHANGED     = "password_changed",     _("Password changed")
    ACCOUNT_DELETED      = "account_deleted",      _("Account deleted")
    RECONSENT_REQUIRED   = "reconsent_required",   _("Updated terms — please re-consent")

    # ── Feedback ──────────────────────────────────────────────────────
    FEEDBACK_RECEIVED    = "feedback_received",    _("Session feedback received")
    FEEDBACK_REMINDER    = "feedback_reminder",    _("Leave feedback for your session")


class NotificationChannel(models.TextChoices):
    IN_APP = "in_app", _("In-app")
    EMAIL  = "email",  _("Email")
    PUSH   = "push",   _("Push notification")


class NotificationPriority(models.TextChoices):
    LOW    = "low",    _("Low")
    NORMAL = "normal", _("Normal")
    HIGH   = "high",   _("High — delivered immediately")
    URGENT = "urgent", _("Urgent — bypasses quiet hours")


# ---------------------------------------------------------------------------
# Notification preference
# ---------------------------------------------------------------------------

class NotificationPreference(models.Model):
    """
    Per-user preference for each notification type × channel combination.

    Created lazily on first notification — do NOT create rows for every
    type/channel combination up front; only store explicit opt-outs (or
    opt-ins where default is off).

    The `enabled` flag defaults to True so the absence of a row means
    "default enabled" and the service layer should treat it as opted in.
    Explicitly setting enabled=False creates a row that suppresses delivery.

    quiet_hours_start / quiet_hours_end  — local time boundaries (HH:MM) during
    which non-urgent notifications are held. Null = no quiet hours set.
    """

    id      = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user    = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "notification_preferences",
        db_index     = True,
    )
    notification_type = models.CharField(
        max_length = 30,
        choices    = NotificationType.choices,
        db_index   = True,
    )
    channel = models.CharField(
        max_length = 10,
        choices    = NotificationChannel.choices,
        default    = NotificationChannel.IN_APP,
    )
    enabled = models.BooleanField(default=True)

    # Quiet hours (stored as "HH:MM" strings; null = disabled)
    quiet_hours_start = models.TimeField(null=True, blank=True)
    quiet_hours_end   = models.TimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("notification preference")
        verbose_name_plural = _("notification preferences")
        unique_together     = [("user", "notification_type", "channel")]
        indexes = [
            models.Index(fields=["user", "channel"]),
            models.Index(fields=["user", "notification_type"]),
        ]

    def __str__(self) -> str:
        state = "ON" if self.enabled else "OFF"
        return (
            f"{self.user_id} | {self.notification_type} | "
            f"{self.channel} → {state}"
        )


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

class Notification(models.Model):
    """
    A single notification event directed at one user.

    One Notification may produce multiple NotificationDelivery rows (one per
    active channel). The Notification itself tracks the user-facing read state;
    DeliveryStatus tracks transport-layer state.

    channel_data
    ------------
    Free-form JSON for frontend deep-linking and email template context.
    Convention (add fields as needed):
      {
        "session_id":  "uuid",
        "room_id":     "uuid",
        "peer_id":     "uuid",
        "peer_name":   "string",
        "client_id":   "uuid",
        "client_name": "string",
        "topic":       "string",
        "message_preview": "string",  // truncated, never full content
        "call_id":     "uuid",
        "call_type":   "audio|video",
      }
    """

    id        = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "notifications",
        db_index     = True,
    )

    notification_type = models.CharField(
        max_length = 30,
        choices    = NotificationType.choices,
        db_index   = True,
    )
    priority = models.CharField(
        max_length = 10,
        choices    = NotificationPriority.choices,
        default    = NotificationPriority.NORMAL,
        db_index   = True,
    )

    # Human-readable content — kept short for push / in-app banners.
    title   = models.CharField(max_length=120)
    body    = models.TextField(max_length=500)

    # Structured payload for deep-linking and template rendering.
    channel_data = models.JSONField(default=dict, blank=True)

    # User-facing state
    is_read    = models.BooleanField(default=False, db_index=True)
    read_at    = models.DateTimeField(null=True, blank=True)
    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    # When to deliver — allows scheduled / deferred notifications.
    scheduled_for = models.DateTimeField(
        null=True, blank=True, db_index=True,
        help_text=_(
            "Null = deliver immediately. "
            "Celery tasks respect quiet hours unless priority=urgent."
        ),
    )

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("notification")
        verbose_name_plural = _("notifications")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read",    "created_at"]),
            models.Index(fields=["recipient", "is_archived","created_at"]),
            models.Index(fields=["recipient", "notification_type", "created_at"]),
            models.Index(fields=["scheduled_for"]),
        ]

    def __str__(self) -> str:
        return f"[{self.notification_type}] → {self.recipient_id} | {self.title[:40]}"

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def mark_read(self) -> None:
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at", "updated_at"])

    def mark_archived(self) -> None:
        if not self.is_archived:
            self.is_archived  = True
            self.archived_at  = timezone.now()
            self.is_read      = True
            self.read_at      = self.read_at or self.archived_at
            self.save(update_fields=[
                "is_archived", "archived_at", "is_read", "read_at", "updated_at",
            ])

    @property
    def is_due(self) -> bool:
        """True if the notification is due for delivery right now."""
        return self.scheduled_for is None or self.scheduled_for <= timezone.now()


# ---------------------------------------------------------------------------
# Notification delivery
# ---------------------------------------------------------------------------

class DeliveryStatus(models.TextChoices):
    PENDING   = "pending",   _("Pending")
    SENT      = "sent",      _("Sent")
    DELIVERED = "delivered", _("Delivered")
    FAILED    = "failed",    _("Failed — will retry")
    SKIPPED   = "skipped",   _("Skipped — user opted out or quiet hours")


class NotificationDelivery(models.Model):
    """
    Transport-layer delivery record for a Notification × Channel pair.

    Created by the notification service when a Notification is dispatched.
    Updated by Celery tasks as delivery progresses.

    provider_message_id
    -------------------
    Mailgun message ID, FCM registration ID response, etc.
    Stored for debugging and deduplication.

    failure_reason
    --------------
    Human-readable reason stored on FAILED status. Used for alerting
    and retry logic (e.g. "invalid device token" skips retries; "rate
    limit" triggers exponential backoff).
    """

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.ForeignKey(
        Notification,
        on_delete    = models.CASCADE,
        related_name = "deliveries",
    )
    channel = models.CharField(
        max_length = 10,
        choices    = NotificationChannel.choices,
    )
    status = models.CharField(
        max_length = 15,
        choices    = DeliveryStatus.choices,
        default    = DeliveryStatus.PENDING,
        db_index   = True,
    )

    # Transport metadata
    provider_message_id = models.CharField(max_length=255, blank=True)
    failure_reason      = models.TextField(blank=True)
    attempt_count       = models.PositiveSmallIntegerField(default=0)
    last_attempted_at   = models.DateTimeField(null=True, blank=True)
    delivered_at        = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("notification delivery")
        verbose_name_plural = _("notification deliveries")
        unique_together     = [("notification", "channel")]
        indexes = [
            models.Index(fields=["channel", "status", "created_at"]),
            models.Index(fields=["status",  "attempt_count"]),
        ]

    def __str__(self) -> str:
        return (
            f"Delivery({self.channel}) "
            f"notif={self.notification_id} "
            f"[{self.status}]"
        )

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------

    def mark_sent(self, provider_message_id: str = "") -> None:
        self.status               = DeliveryStatus.SENT
        self.last_attempted_at    = timezone.now()
        self.attempt_count       += 1
        if provider_message_id:
            self.provider_message_id = provider_message_id
        self.save(update_fields=[
            "status", "last_attempted_at", "attempt_count",
            "provider_message_id", "updated_at",
        ])

    def mark_delivered(self) -> None:
        self.status       = DeliveryStatus.DELIVERED
        self.delivered_at = timezone.now()
        self.save(update_fields=["status", "delivered_at", "updated_at"])

    def mark_failed(self, reason: str = "") -> None:
        self.status             = DeliveryStatus.FAILED
        self.failure_reason     = reason
        self.last_attempted_at  = timezone.now()
        self.attempt_count     += 1
        self.save(update_fields=[
            "status", "failure_reason", "last_attempted_at",
            "attempt_count", "updated_at",
        ])

    def mark_skipped(self, reason: str = "") -> None:
        self.status         = DeliveryStatus.SKIPPED
        self.failure_reason = reason
        self.save(update_fields=["status", "failure_reason", "updated_at"])


# ---------------------------------------------------------------------------
# Push token
# ---------------------------------------------------------------------------

class PushPlatform(models.TextChoices):
    ANDROID = "android", _("Android (FCM)")
    IOS     = "ios",     _("iOS (APNS)")
    WEB     = "web",     _("Web (FCM/VAPID)")


class PushToken(models.Model):
    """
    Device push token for a user.

    A single user may have multiple active tokens (phone + tablet + web).
    Tokens are invalidated when the provider returns an error indicating
    the token is no longer valid (e.g. FCM REGISTRATION_ID_NOT_FOUND).

    is_active = False means the token has been invalidated and should be
    excluded from dispatch without being deleted (preserves audit trail).
    """

    id       = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user     = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "push_tokens",
        db_index     = True,
    )
    token    = models.TextField(
        unique    = True,
        help_text = _("FCM registration token or APNS device token."),
    )
    platform  = models.CharField(
        max_length = 10,
        choices    = PushPlatform.choices,
        db_index   = True,
    )
    is_active = models.BooleanField(default=True, db_index=True)

    # Device metadata (informational, not used for delivery logic)
    device_name  = models.CharField(max_length=100, blank=True)
    app_version  = models.CharField(max_length=20,  blank=True)

    registered_at   = models.DateTimeField(auto_now_add=True)
    last_used_at    = models.DateTimeField(null=True, blank=True)
    invalidated_at  = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name        = _("push token")
        verbose_name_plural = _("push tokens")
        indexes = [
            models.Index(fields=["user", "is_active", "platform"]),
            models.Index(fields=["token"]),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} | {self.platform} | {'active' if self.is_active else 'invalid'}"

    def invalidate(self) -> None:
        self.is_active      = False
        self.invalidated_at = timezone.now()
        self.save(update_fields=["is_active", "invalidated_at"])