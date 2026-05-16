"""
notifications/services/notification_service.py

Core notification dispatch service.

Public API (everything else is internal)
-----------------------------------------
  notify(recipient, notification_type, title, body, channel_data, priority, scheduled_for)
      → Notification

  mark_read(notification_id, user)          → None
  mark_all_read(user)                       → int   (count updated)
  archive(notification_id, user)            → None
  get_unread_count(user)                    → int
  get_preferences(user)                     → dict
  update_preference(user, type, channel, enabled, quiet_start, quiet_end)

  register_push_token(user, token, platform, device_name, app_version)
  remove_push_token(user, token)

Dispatch flow
-------------
  1. notify() is called by a service (matching, rooms, etc.) on an event.
  2. We check the user's preference for each active channel.
  3. Notification row is created unconditionally (in-app always records).
  4. NotificationDelivery rows are created per channel that passed preference check.
  5. In-app: pushed via WebSocket channel layer immediately.
  6. Email / Push: dispatched to Celery tasks for async delivery.

The caller never blocks on email or push delivery — only on the DB write
(Notification + Delivery rows) and the channel-layer group_send (fire-and-forget).

Quiet hours
-----------
Non-urgent notifications scheduled outside quiet_hours_start/end are
held. The Celery task `deliver_pending_notifications` sweeps them when
the quiet window closes.
Urgent priority bypasses quiet hours unconditionally.

Preference defaults
-------------------
Absence of a NotificationPreference row means "opted in with defaults".
We only create rows for explicit overrides. This keeps the preference table
small and avoids seeding every user with O(N×M) rows on registration.
"""
from __future__ import annotations

import logging
from datetime import datetime, time
from typing import Any, Optional

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from notifications.models import (
    DeliveryStatus,
    Notification,
    NotificationChannel,
    NotificationDelivery,
    NotificationPreference,
    NotificationPriority,
    NotificationType,
    PushPlatform,
    PushToken,
)

User = get_user_model()
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Channel defaults — which channels are active by default per type
# ---------------------------------------------------------------------------

# Maps NotificationType → frozenset of channels enabled by default.
# If a type is not listed, it defaults to IN_APP only.
_DEFAULT_CHANNELS: dict[str, frozenset] = {
    NotificationType.MATCH_FOUND:          frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),
    NotificationType.MATCH_ACCEPTED:       frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH, NotificationChannel.EMAIL}),
    NotificationType.MATCH_EXPIRED:        frozenset({NotificationChannel.IN_APP}),
    NotificationType.MATCH_QUEUED:         frozenset({NotificationChannel.IN_APP}),
    NotificationType.MATCH_DECLINED:       frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),

    NotificationType.SESSION_STARTING:     frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),
    NotificationType.SESSION_REMINDER:     frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.SESSION_COMPLETED:    frozenset({NotificationChannel.IN_APP}),
    NotificationType.SESSION_CANCELLED:    frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),

    NotificationType.NEW_MESSAGE:          frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),
    NotificationType.UNREAD_MESSAGES:      frozenset({NotificationChannel.EMAIL}),

    NotificationType.CALL_INCOMING:        frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),
    NotificationType.CALL_MISSED:          frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),

    NotificationType.APPLICATION_RECEIVED: frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.VETTING_UPDATE:       frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.TRAINING_ASSIGNED:    frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.TRAINING_COMPLETE:    frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.PEER_ACTIVATED:       frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.PUSH}),
    NotificationType.PEER_SUSPENDED:       frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),

    NotificationType.EMAIL_VERIFIED:       frozenset({NotificationChannel.IN_APP}),
    NotificationType.PASSWORD_CHANGED:     frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),
    NotificationType.RECONSENT_REQUIRED:   frozenset({NotificationChannel.IN_APP, NotificationChannel.EMAIL}),

    NotificationType.FEEDBACK_RECEIVED:    frozenset({NotificationChannel.IN_APP}),
    NotificationType.FEEDBACK_REMINDER:    frozenset({NotificationChannel.IN_APP, NotificationChannel.PUSH}),
}


def _default_channels(notification_type: str) -> frozenset:
    return _DEFAULT_CHANNELS.get(notification_type, frozenset({NotificationChannel.IN_APP}))


# ---------------------------------------------------------------------------
# Preference checks
# ---------------------------------------------------------------------------

def _is_channel_enabled(user, notification_type: str, channel: str) -> bool:
    """
    True if the user has not explicitly disabled this type × channel.
    Absence of a preference row means "default on".
    """
    try:
        pref = NotificationPreference.objects.get(
            user              = user,
            notification_type = notification_type,
            channel           = channel,
        )
        return pref.enabled
    except NotificationPreference.DoesNotExist:
        return True   # default: enabled


def _in_quiet_hours(user, channel: str, priority: str) -> bool:
    """
    True if the current time falls within the user's quiet window for this
    channel. Urgent priority bypasses quiet hours.
    """
    if priority == NotificationPriority.URGENT:
        return False

    try:
        pref = NotificationPreference.objects.get(
            user    = user,
            channel = channel,
        )
        if pref.quiet_hours_start and pref.quiet_hours_end:
            now_local = timezone.localtime().time()
            start = pref.quiet_hours_start
            end   = pref.quiet_hours_end
            if start <= end:
                return start <= now_local < end
            else:
                # Wraps midnight, e.g. 22:00 – 08:00
                return now_local >= start or now_local < end
    except NotificationPreference.DoesNotExist:
        pass
    return False


# ---------------------------------------------------------------------------
# WebSocket push (in-app real-time)
# ---------------------------------------------------------------------------

def _push_in_app(notification: Notification) -> None:
    """
    Push the notification to the recipient's personal WebSocket channel.
    No-op if channels is not configured — the frontend polls as fallback.
    """
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if not layer:
            return
        async_to_sync(layer.group_send)(
            f"user_{notification.recipient_id}",
            {
                "type":              "notification.new",
                "notification_id":   str(notification.id),
                "notification_type": notification.notification_type,
                "priority":          notification.priority,
                "title":             notification.title,
                "body":              notification.body,
                "channel_data":      notification.channel_data,
                "created_at":        notification.created_at.isoformat(),
            },
        )
    except Exception as exc:
        logger.debug(
            "_push_in_app: WebSocket group_send no-op for user %s: %s",
            notification.recipient_id, exc,
        )


# ---------------------------------------------------------------------------
# Core notify()
# ---------------------------------------------------------------------------

def notify(
    recipient,
    notification_type: str,
    title: str,
    body: str,
    channel_data: Optional[dict] = None,
    priority: str = NotificationPriority.NORMAL,
    scheduled_for: Optional[datetime] = None,
) -> Notification:
    """
    Create and dispatch a notification to a single recipient.

    Parameters
    ----------
    recipient        : User instance or PK.
    notification_type: NotificationType choice value.
    title            : Short heading (≤120 chars). Used in push/in-app banner.
    body             : Longer description (≤500 chars). Used in email body.
    channel_data     : Dict of deep-link data (session_id, peer_id, etc.).
    priority         : NotificationPriority choice. Default NORMAL.
    scheduled_for    : When to deliver. None = immediately.

    Returns
    -------
    Notification — the persisted row.

    Side effects
    ------------
    - Creates NotificationDelivery rows per active channel.
    - Fires in-app WebSocket push synchronously.
    - Enqueues email / push Celery tasks asynchronously.
    """
    if channel_data is None:
        channel_data = {}

    with transaction.atomic():
        notification = Notification.objects.create(
            recipient         = recipient,
            notification_type = notification_type,
            priority          = priority,
            title             = title,
            body              = body,
            channel_data      = channel_data,
            scheduled_for     = scheduled_for,
        )

        # Determine which channels to create deliveries for
        active_channels = _default_channels(notification_type)
        delivery_rows = []

        for channel in active_channels:
            # Preference check
            if not _is_channel_enabled(recipient, notification_type, channel):
                # Create a SKIPPED record so we don't lose the audit trail
                delivery_rows.append(NotificationDelivery(
                    notification = notification,
                    channel      = channel,
                    status       = DeliveryStatus.SKIPPED,
                    failure_reason = "User preference: disabled",
                ))
                continue

            # Quiet-hours check (non-urgent only; deferred to Celery for scheduled)
            if scheduled_for is None and _in_quiet_hours(recipient, channel, priority):
                # Re-schedule for end of quiet window — handled by the sweep task.
                # For now, create as PENDING; the sweep will pick it up.
                delivery_rows.append(NotificationDelivery(
                    notification   = notification,
                    channel        = channel,
                    status         = DeliveryStatus.PENDING,
                    failure_reason = "Held: quiet hours",
                ))
                continue

            delivery_rows.append(NotificationDelivery(
                notification = notification,
                channel      = channel,
                status       = DeliveryStatus.PENDING,
            ))

        if delivery_rows:
            NotificationDelivery.objects.bulk_create(delivery_rows)

    # ── In-app: push via WebSocket immediately (outside transaction) ──
    in_app_delivery = next(
        (d for d in delivery_rows
         if d.channel == NotificationChannel.IN_APP
         and d.status == DeliveryStatus.PENDING),
        None,
    )
    if in_app_delivery:
        _push_in_app(notification)
        # Mark in-app as SENT — no async step needed (WS is fire-and-forget)
        in_app_delivery.mark_sent()

    # ── Email / Push: enqueue Celery tasks ───────────────────────────
    for delivery in delivery_rows:
        if delivery.status != DeliveryStatus.PENDING:
            continue
        if delivery.channel == NotificationChannel.IN_APP:
            continue  # already handled above

        _enqueue_delivery(notification, delivery)

    logger.debug(
        "notify: created notification %s [%s] for user %s (%d deliveries)",
        notification.id, notification_type, recipient.pk if hasattr(recipient, "pk") else recipient,
        len(delivery_rows),
    )
    return notification


def _enqueue_delivery(notification: Notification, delivery: NotificationDelivery) -> None:
    """
    Dispatch to the appropriate Celery task based on channel.
    Gracefully no-ops if Celery is not configured (e.g. in tests / dev).
    """
    try:
        if delivery.channel == NotificationChannel.EMAIL:
            from notifications.tasks import send_email_notification
            send_email_notification.delay(
                str(notification.id),
                str(delivery.id),
            )
        elif delivery.channel == NotificationChannel.PUSH:
            from notifications.tasks import send_push_notification
            send_push_notification.delay(
                str(notification.id),
                str(delivery.id),
            )
    except Exception as exc:
        logger.warning(
            "_enqueue_delivery: Celery task enqueue failed for delivery %s: %s",
            delivery.id, exc,
        )


# ---------------------------------------------------------------------------
# Batch helpers
# ---------------------------------------------------------------------------

def notify_many(
    recipients,
    notification_type: str,
    title: str,
    body: str,
    channel_data: Optional[dict] = None,
    priority: str = NotificationPriority.NORMAL,
) -> list[Notification]:
    """
    Create notifications for a list of recipients.
    Useful for admin broadcast events (e.g. reconsent required for all users).

    Returns list of Notification instances.
    """
    return [
        notify(
            recipient         = r,
            notification_type = notification_type,
            title             = title,
            body              = body,
            channel_data      = channel_data or {},
            priority          = priority,
        )
        for r in recipients
    ]


# ---------------------------------------------------------------------------
# User-facing read / archive helpers
# ---------------------------------------------------------------------------

def mark_read(notification_id: str, user) -> None:
    """Mark a notification as read. Silently ignores non-existent / wrong-user IDs."""
    try:
        n = Notification.objects.get(id=notification_id, recipient=user)
        n.mark_read()
    except Notification.DoesNotExist:
        pass


def mark_all_read(user) -> int:
    """Mark all unread notifications as read. Returns count updated."""
    now = timezone.now()
    count = Notification.objects.filter(
        recipient = user,
        is_read   = False,
    ).update(is_read=True, read_at=now, updated_at=now)
    return count


def archive(notification_id: str, user) -> None:
    """Archive a notification (implies read)."""
    try:
        n = Notification.objects.get(id=notification_id, recipient=user)
        n.mark_archived()
    except Notification.DoesNotExist:
        pass


def get_unread_count(user) -> int:
    return Notification.objects.filter(
        recipient   = user,
        is_read     = False,
        is_archived = False,
    ).count()


# ---------------------------------------------------------------------------
# Preference management
# ---------------------------------------------------------------------------

def get_preferences(user) -> dict:
    """
    Return a structured dict of the user's notification preferences.
    Missing rows are represented with their defaults (enabled=True).
    """
    existing = {
        (p.notification_type, p.channel): p
        for p in NotificationPreference.objects.filter(user=user)
    }

    result: dict[str, dict] = {}
    for ntype in NotificationType.values:
        result[ntype] = {}
        for channel in NotificationChannel.values:
            key  = (ntype, channel)
            pref = existing.get(key)
            is_default_channel = channel in _default_channels(ntype)
            result[ntype][channel] = {
                "enabled":           pref.enabled if pref else is_default_channel,
                "quiet_hours_start": str(pref.quiet_hours_start) if pref and pref.quiet_hours_start else None,
                "quiet_hours_end":   str(pref.quiet_hours_end)   if pref and pref.quiet_hours_end   else None,
            }
    return result


def update_preference(
    user,
    notification_type: str,
    channel: str,
    enabled: bool,
    quiet_hours_start: Optional[time] = None,
    quiet_hours_end:   Optional[time] = None,
) -> NotificationPreference:
    """
    Create or update a notification preference row.
    Returns the preference instance.
    """
    pref, _ = NotificationPreference.objects.update_or_create(
        user              = user,
        notification_type = notification_type,
        channel           = channel,
        defaults = {
            "enabled":           enabled,
            "quiet_hours_start": quiet_hours_start,
            "quiet_hours_end":   quiet_hours_end,
        },
    )
    return pref


# ---------------------------------------------------------------------------
# Push token management
# ---------------------------------------------------------------------------

def register_push_token(
    user,
    token: str,
    platform: str,
    device_name: str = "",
    app_version: str = "",
) -> PushToken:
    """
    Register or refresh a push token for a user.
    If the token already exists for another user (device re-registered),
    the old record is invalidated and a new one created for this user.
    """
    # Invalidate token if it belongs to a different user
    PushToken.objects.filter(token=token).exclude(user=user).update(
        is_active      = False,
        invalidated_at = timezone.now(),
    )

    pt, _ = PushToken.objects.update_or_create(
        token = token,
        defaults = {
            "user":        user,
            "platform":    platform,
            "is_active":   True,
            "device_name": device_name,
            "app_version": app_version,
        },
    )
    return pt


def remove_push_token(user, token: str) -> None:
    """De-register a push token (user logged out of device)."""
    PushToken.objects.filter(user=user, token=token).update(
        is_active      = False,
        invalidated_at = timezone.now(),
    )