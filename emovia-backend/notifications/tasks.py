"""
notifications/tasks.py

Celery tasks for asynchronous notification delivery.

Task inventory
--------------
  send_email_notification(notification_id, delivery_id)
      Render the type-appropriate email template and dispatch via SMTP.
      Retries with exponential back-off up to 3 times.

  send_push_notification(notification_id, delivery_id)
      Send FCM / APNS push to all active device tokens for the recipient.
      Invalidates stale tokens on delivery failure.

  deliver_pending_notifications()
      Periodic sweep: pick up PENDING deliveries that were held for quiet
      hours and are now due. Runs every 5 minutes via Celery Beat.

  send_unread_messages_digest()
      Daily digest: send a single email to users with unread messages.
      Scheduled at 09:00 recipient local time (approximated by UTC for now).
      Runs every 24 hours via Celery Beat.

  expire_stale_pending_deliveries()
      Housekeeping: mark PENDING deliveries older than 24 hours as FAILED
      if they haven't been picked up. Prevents notification queue drift.

Retry strategy
--------------
  Email:  max_retries=3, countdown doubles: 60s → 120s → 240s.
  Push:   max_retries=2, countdown: 30s → 60s.
          Invalid token errors are NOT retried (mark delivery SKIPPED instead).

Email templates
---------------
  All email templates live in templates/notifications/emails/<type>.html.
  Plain-text fallbacks are auto-derived by strip_tags.
  The email body is role-aware: peer notifications include pipeline state,
  client notifications are warmer/simpler.
"""
from __future__ import annotations

import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Email delivery
# ---------------------------------------------------------------------------

@shared_task(
    bind            = True,
    max_retries     = 3,
    default_retry_delay = 60,
    name            = "notifications.send_email_notification",
)
def send_email_notification(self, notification_id: str, delivery_id: str) -> None:
    """
    Render and dispatch an email for a single NotificationDelivery row.

    Retry on transient SMTP errors. Give up after 3 attempts and mark
    the delivery as FAILED so ops can inspect it.
    """
    from notifications.models import Notification, NotificationDelivery, DeliveryStatus

    try:
        delivery     = NotificationDelivery.objects.select_related(
            "notification__recipient"
        ).get(id=delivery_id)
        notification = delivery.notification
    except NotificationDelivery.DoesNotExist:
        logger.warning("send_email_notification: delivery %s not found.", delivery_id)
        return

    if delivery.status in (DeliveryStatus.DELIVERED, DeliveryStatus.SKIPPED):
        logger.debug("send_email_notification: delivery %s already done — skip.", delivery_id)
        return

    # Check if notification is due (scheduled_for may have been set)
    if not notification.is_due:
        logger.debug(
            "send_email_notification: notification %s not yet due — requeue.",
            notification_id,
        )
        raise self.retry(countdown=60)

    recipient = notification.recipient
    if not recipient.is_active or recipient.deleted_at:
        delivery.mark_skipped("Recipient inactive or deleted")
        return

    # Build email context
    context = _build_email_context(notification)
    template = _email_template_for_type(notification.notification_type)

    try:
        msg_id = _dispatch_email(
            to       = recipient.email,
            subject  = notification.title,
            template = template,
            context  = context,
        )
        delivery.mark_sent(provider_message_id=msg_id or "")
        # For email we consider "sent" == "delivered" (no delivery receipt from SMTP)
        delivery.mark_delivered()
        logger.info(
            "send_email_notification: email sent to %s for notification %s",
            recipient.email, notification_id,
        )

    except Exception as exc:
        logger.warning(
            "send_email_notification: failed for delivery %s attempt %s: %s",
            delivery_id, self.request.retries + 1, exc,
        )
        if self.request.retries >= self.max_retries:
            delivery.mark_failed(reason=str(exc)[:500])
            logger.error(
                "send_email_notification: giving up on delivery %s after %s retries.",
                delivery_id, self.max_retries,
            )
        else:
            # Exponential back-off: 60s, 120s, 240s
            backoff = 60 * (2 ** self.request.retries)
            raise self.retry(exc=exc, countdown=backoff)


def _build_email_context(notification) -> dict:
    """Merge notification fields with settings for template rendering."""
    return {
        "notification":    notification,
        "recipient":       notification.recipient,
        "title":           notification.title,
        "body":            notification.body,
        "channel_data":    notification.channel_data,
        "frontend_url":    getattr(settings, "FRONTEND_BASE_URL", "https://app.emovia.io"),
        "support_email":   getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@emovia.io"),
    }


def _email_template_for_type(notification_type: str) -> str:
    """
    Map notification type to an email template path.
    Falls back to a generic template if no specific one is found.
    """
    # Type-specific templates
    specific_map = {
        "match_found":          "notifications/emails/match_found.html",
        "match_accepted":       "notifications/emails/match_accepted.html",
        "match_declined":       "notifications/emails/match_declined.html",
        "match_expired":        "notifications/emails/match_expired.html",
        "session_completed":    "notifications/emails/session_completed.html",
        "session_cancelled":    "notifications/emails/session_cancelled.html",
        "new_message":          "notifications/emails/new_message.html",
        "unread_messages":      "notifications/emails/unread_digest.html",
        "feedback_reminder":    "notifications/emails/feedback_reminder.html",
        "application_received": "notifications/emails/application_received.html",
        "vetting_update":       "notifications/emails/vetting_update.html",
        "peer_activated":       "notifications/emails/peer_activated.html",
        "peer_suspended":       "notifications/emails/peer_suspended.html",
        "training_assigned":    "notifications/emails/training_assigned.html",
        "reconsent_required":   "notifications/emails/reconsent_required.html",
        "password_changed":     "notifications/emails/password_changed.html",
    }
    return specific_map.get(notification_type, "notifications/emails/generic.html")


def _dispatch_email(to: str, subject: str, template: str, context: dict) -> str:
    """
    Render template and send via Django's email backend.
    Returns the provider message ID (empty string for console backend).
    """
    from django.core.mail import send_mail
    from django.template.loader import render_to_string
    from django.utils.html import strip_tags

    html_body  = render_to_string(template, context)
    plain_body = strip_tags(html_body)

    send_mail(
        subject        = subject,
        message        = plain_body,
        from_email     = settings.DEFAULT_FROM_EMAIL,
        recipient_list = [to],
        html_message   = html_body,
        fail_silently  = False,
    )
    return ""   # Django SMTP backend doesn't return a message ID


# ---------------------------------------------------------------------------
# Push delivery
# ---------------------------------------------------------------------------

@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 30,
    name                = "notifications.send_push_notification",
)
def send_push_notification(self, notification_id: str, delivery_id: str) -> None:
    """
    Send a push notification to all active device tokens for the recipient.

    Individual token failures are handled gracefully:
      - INVALID_REGISTRATION / NOT_REGISTERED → token.invalidate()
      - Other errors → logged; overall delivery status determined by aggregate
    """
    from notifications.models import (
        Notification, NotificationDelivery, DeliveryStatus, PushToken,
    )

    try:
        delivery     = NotificationDelivery.objects.select_related(
            "notification__recipient"
        ).get(id=delivery_id)
        notification = delivery.notification
    except NotificationDelivery.DoesNotExist:
        logger.warning("send_push_notification: delivery %s not found.", delivery_id)
        return

    if delivery.status in (DeliveryStatus.DELIVERED, DeliveryStatus.SKIPPED):
        return

    recipient = notification.recipient
    if not recipient.is_active or recipient.deleted_at:
        delivery.mark_skipped("Recipient inactive or deleted")
        return

    tokens = PushToken.objects.filter(user=recipient, is_active=True)
    if not tokens.exists():
        delivery.mark_skipped("No active push tokens registered")
        return

    payload = _build_push_payload(notification)
    success_count = 0
    fail_count    = 0

    for token in tokens:
        try:
            _send_fcm(token, payload)
            token.last_used_at = timezone.now()
            token.save(update_fields=["last_used_at"])
            success_count += 1
        except InvalidPushTokenError:
            logger.info(
                "send_push_notification: invalidating stale token %s for user %s",
                token.id, recipient.pk,
            )
            token.invalidate()
            fail_count += 1
        except Exception as exc:
            logger.warning(
                "send_push_notification: token %s failed: %s",
                token.id, exc,
            )
            fail_count += 1

    if success_count > 0:
        delivery.mark_sent()
        delivery.mark_delivered()
    elif fail_count > 0 and success_count == 0:
        if self.request.retries >= self.max_retries:
            delivery.mark_failed(reason="All push tokens failed")
        else:
            raise self.retry(countdown=30 * (2 ** self.request.retries))


def _build_push_payload(notification) -> dict:
    return {
        "notification": {
            "title": notification.title,
            "body":  notification.body,
        },
        "data": {
            "notification_id":   str(notification.id),
            "notification_type": notification.notification_type,
            "priority":          notification.priority,
            **{k: str(v) for k, v in notification.channel_data.items()},
        },
    }


class InvalidPushTokenError(Exception):
    """Raised when FCM/APNS indicates the token is permanently invalid."""


def _send_fcm(token, payload: dict) -> None:
    """
    Send a push notification via FCM.

    Stub implementation — replace with firebase_admin SDK in production:
      from firebase_admin import messaging
      message = messaging.Message(
          notification = messaging.Notification(**payload["notification"]),
          data         = payload["data"],
          token        = token.token,
      )
      messaging.send(message)

    Raises InvalidPushTokenError for permanently-invalid tokens.
    """
    import os
    FCM_KEY = os.environ.get("FCM_SERVER_KEY", "")

    if not FCM_KEY:
        logger.debug("_send_fcm: FCM_SERVER_KEY not set — skipping push (dev mode).")
        return

    # Production: import firebase_admin and call messaging.send().
    # Stub intentionally left here so the task wires up correctly in tests.
    logger.debug("_send_fcm: would send push to token %s", token.id)


# ---------------------------------------------------------------------------
# Periodic: sweep pending / quiet-hours-held deliveries
# ---------------------------------------------------------------------------

@shared_task(name="notifications.deliver_pending_notifications")
def deliver_pending_notifications() -> None:
    """
    Sweep PENDING notification deliveries that are now due.

    Runs every 5 minutes via Celery Beat.
    Picks up deliveries that were held because:
      - Quiet hours are now over
      - scheduled_for has been reached

    Enqueues individual dispatch tasks rather than doing SMTP/push inline
    so this task stays fast and lightweight.
    """
    from notifications.models import NotificationDelivery, NotificationChannel, DeliveryStatus

    now      = timezone.now()
    due      = NotificationDelivery.objects.filter(
        status         = DeliveryStatus.PENDING,
        notification__scheduled_for__lte = now,
    ).select_related("notification__recipient")

    dispatched = 0
    for delivery in due:
        notification = delivery.notification
        if notification.scheduled_for and notification.scheduled_for > now:
            continue

        if delivery.channel == NotificationChannel.EMAIL:
            send_email_notification.delay(
                str(notification.id),
                str(delivery.id),
            )
            dispatched += 1
        elif delivery.channel == NotificationChannel.PUSH:
            send_push_notification.delay(
                str(notification.id),
                str(delivery.id),
            )
            dispatched += 1

    if dispatched:
        logger.info("deliver_pending_notifications: dispatched %d deliveries.", dispatched)


# ---------------------------------------------------------------------------
# Daily: unread messages digest
# ---------------------------------------------------------------------------

@shared_task(name="notifications.send_unread_messages_digest")
def send_unread_messages_digest() -> None:
    """
    Send a daily digest email to users who have unread messages.

    Only sent if:
      - User has unread messages
      - User hasn't logged in within the last 24 hours (already seen them)
      - User has not opted out of the UNREAD_MESSAGES/email preference

    Scheduled via Celery Beat at 09:00 UTC daily.
    """
    from django.contrib.auth import get_user_model
    from django.utils import timezone as tz
    from datetime import timedelta
    from notifications.models import (
        NotificationChannel, NotificationType, NotificationPreference,
    )
    from rooms.models import MessageReceipt, ReceiptStatus

    User       = get_user_model()
    cutoff     = tz.now() - timedelta(hours=24)

    # Users who haven't logged in for 24h and have SENT/unread receipts
    users_with_unread = (
        User.objects
        .filter(
            is_active          = True,
            deleted_at__isnull = True,
            last_login__lt     = cutoff,
        )
        .filter(
            message_receipts__status__in = [ReceiptStatus.SENT, ReceiptStatus.DELIVERED],
        )
        .distinct()
    )

    # Filter out opted-out users (explicit NotificationPreference row with enabled=False)
    opted_out = set(
        NotificationPreference.objects.filter(
            notification_type = NotificationType.UNREAD_MESSAGES,
            channel           = NotificationChannel.EMAIL,
            enabled           = False,
        ).values_list("user_id", flat=True)
    )

    sent = 0
    for user in users_with_unread:
        if user.pk in opted_out:
            continue

        unread_count = (
            user.message_receipts
            .filter(status__in=[ReceiptStatus.SENT, ReceiptStatus.DELIVERED])
            .count()
        )
        if not unread_count:
            continue

        from notifications.services.notification_service import notify
        try:
            notify(
                recipient         = user,
                notification_type = NotificationType.UNREAD_MESSAGES,
                title             = f"You have {unread_count} unread message{'s' if unread_count > 1 else ''}",
                body              = (
                    f"You have {unread_count} unread message{'s' if unread_count > 1 else ''} "
                    "waiting for you on Emovia."
                ),
                channel_data = {"unread_count": unread_count},
                priority     = "low",
            )
            sent += 1
        except Exception as exc:
            logger.warning("send_unread_messages_digest: failed for user %s: %s", user.pk, exc)

    logger.info("send_unread_messages_digest: sent digest to %d user(s).", sent)


# ---------------------------------------------------------------------------
# Housekeeping: expire stale pending deliveries
# ---------------------------------------------------------------------------

@shared_task(name="notifications.expire_stale_pending_deliveries")
def expire_stale_pending_deliveries() -> None:
    """
    Mark PENDING deliveries older than 24 hours as FAILED.
    Runs hourly via Celery Beat.
    Prevents the delivery queue from growing unboundedly on SMTP/FCM outages.
    """
    from datetime import timedelta
    from notifications.models import NotificationDelivery, DeliveryStatus

    cutoff = timezone.now() - timedelta(hours=24)
    stale  = NotificationDelivery.objects.filter(
        status     = DeliveryStatus.PENDING,
        created_at__lt = cutoff,
    )
    count = 0
    for delivery in stale:
        delivery.mark_failed(reason="Expired: no delivery attempt within 24 hours")
        count += 1

    if count:
        logger.warning(
            "expire_stale_pending_deliveries: expired %d stale delivery row(s).", count,
        )