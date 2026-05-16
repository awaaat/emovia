"""
notifications/services/events.py

High-level event emitters — one function per platform event.

These are the only entry points that other apps should call.
They own the title/body copy and channel_data schema for each event.

Import pattern (other apps call these, never the raw notify() directly):
  from notifications.services import on_match_found, on_match_accepted, ...

Every function is:
  - Idempotent-safe: creates a new Notification row each time it's called.
    Callers are responsible for not calling twice for the same event.
  - Non-blocking: email/push dispatch is async (Celery).
  - Safe: never raises — logs exceptions and returns None on failure so
    that a notification bug never breaks a core platform flow.
  - Role-aware: client events go to the client, peer events go to the peer.

Naming convention:
  on_<event>(session=..., peer=..., client=..., ...)
  Parameters use domain model instances, not raw IDs, so the functions can
  extract all needed data without extra queries.
"""
from __future__ import annotations

import logging
from typing import Optional

from notifications.models import NotificationPriority, NotificationType
from notifications.services.notification_service import notify

logger = logging.getLogger(__name__)


def _safe_notify(fn_name: str, *args, **kwargs):
    """Wrapper that catches all exceptions so notification bugs don't surface to callers."""
    try:
        return notify(*args, **kwargs)
    except Exception as exc:
        logger.exception("notifications.events.%s failed: %s", fn_name, exc)
        return None


# ===========================================================================
# Matching events
# ===========================================================================

def on_match_found(session) -> None:
    """
    Notify the PEER that a client is waiting for them.

    Called by: matching.views.MatchView after session is created and a peer
    is selected (status → MATCHED).
    """
    if not session.peer:
        return
    peer_user = session.peer.user
    client_name = session.client.display_name or "Someone"

    _safe_notify(
        "on_match_found",
        recipient         = peer_user,
        notification_type = NotificationType.MATCH_FOUND,
        priority          = NotificationPriority.HIGH,
        title             = "A client needs you",
        body              = (
            f"{client_name} is looking for support with '{session.topic}'. "
            f"You have 2 minutes to accept."
        ),
        channel_data = {
            "session_id":  str(session.id),
            "client_name": client_name,
            "topic":       session.topic,
            "match_type":  session.match_type,
            "expires_at":  session.expires_at.isoformat(),
        },
    )


def on_match_accepted(session) -> None:
    """
    Notify the CLIENT that a peer has accepted their request.

    Called by: matching.views.AcceptMatchView after session.accept().
    """
    client_user = session.client.user
    peer_name   = session.peer.display_name if session.peer else "Your peer"

    _safe_notify(
        "on_match_accepted",
        recipient         = client_user,
        notification_type = NotificationType.MATCH_ACCEPTED,
        priority          = NotificationPriority.HIGH,
        title             = f"{peer_name} is ready",
        body              = (
            f"{peer_name} has accepted your request. "
            "Join the room to start your session."
        ),
        channel_data = {
            "session_id":  str(session.id),
            "room_id":     str(session.room_id),
            "peer_id":     str(session.peer.user.id),
            "peer_name":   peer_name,
            "topic":       session.topic,
        },
    )


def on_match_declined(session) -> None:
    """
    Notify the CLIENT that the peer declined — system is searching again.

    Called by: future DeclineMatchView or a Celery timeout task.
    """
    client_user = session.client.user

    _safe_notify(
        "on_match_declined",
        recipient         = client_user,
        notification_type = NotificationType.MATCH_DECLINED,
        priority          = NotificationPriority.NORMAL,
        title             = "Still searching…",
        body              = (
            "The peer wasn't available right now. "
            "We're looking for another match for you."
        ),
        channel_data = {
            "session_id": str(session.id),
            "topic":      session.topic,
        },
    )


def on_match_expired(session) -> None:
    """
    Notify the CLIENT that no peer responded in time.

    Called by: matching.views.SessionStatusView (auto-expire on poll)
    or a Celery expiry sweep task.
    """
    client_user = session.client.user

    _safe_notify(
        "on_match_expired",
        recipient         = client_user,
        notification_type = NotificationType.MATCH_EXPIRED,
        priority          = NotificationPriority.NORMAL,
        title             = "No peers available right now",
        body              = (
            "Your match request expired before a peer could respond. "
            "You've been added to the queue — we'll alert you as soon as someone is available."
        ),
        channel_data = {
            "session_id": str(session.id),
            "topic":      session.topic,
        },
    )


def on_match_queued(session, queue_position: int = 0) -> None:
    """
    Notify the CLIENT they've been added to the waiting queue.

    Called by: matching.views.MatchView when no peers are available.
    """
    client_user = session.client.user

    _safe_notify(
        "on_match_queued",
        recipient         = client_user,
        notification_type = NotificationType.MATCH_QUEUED,
        priority          = NotificationPriority.NORMAL,
        title             = "You're in the queue",
        body              = (
            f"No peers are available right now. "
            f"Queue position: {queue_position}. "
            "We'll notify you the moment a peer is ready."
        ),
        channel_data = {
            "session_id":     str(session.id),
            "topic":          session.topic,
            "queue_position": queue_position,
        },
    )


# ===========================================================================
# Session events
# ===========================================================================

def on_session_starting(session) -> None:
    """
    Notify BOTH participants when the room becomes active (first join).

    Called by: matching.views.JoinSessionView when session.start() is called.
    """
    peer_name   = session.peer.display_name if session.peer else "Your peer"
    client_name = session.client.display_name or "Your client"

    # Notify client
    _safe_notify(
        "on_session_starting[client]",
        recipient         = session.client.user,
        notification_type = NotificationType.SESSION_STARTING,
        priority          = NotificationPriority.HIGH,
        title             = "Session started",
        body              = f"Your session with {peer_name} has started.",
        channel_data = {
            "session_id": str(session.id),
            "room_id":    str(session.room_id),
            "peer_name":  peer_name,
            "topic":      session.topic,
        },
    )

    if session.peer:
        # Notify peer
        _safe_notify(
            "on_session_starting[peer]",
            recipient         = session.peer.user,
            notification_type = NotificationType.SESSION_STARTING,
            priority          = NotificationPriority.HIGH,
            title             = "Session started",
            body              = f"Your session with {client_name} has started.",
            channel_data = {
                "session_id":  str(session.id),
                "room_id":     str(session.room_id),
                "client_name": client_name,
                "topic":       session.topic,
            },
        )


def on_session_completed(session) -> None:
    """
    Notify BOTH participants after a session ends. Includes feedback reminder.

    Called by: rooms.views.RoomCloseView after session.complete().
    """
    peer_name   = session.peer.display_name if session.peer else "your peer"
    client_name = session.client.display_name or "your client"
    duration    = session.duration_minutes

    _safe_notify(
        "on_session_completed[client]",
        recipient         = session.client.user,
        notification_type = NotificationType.SESSION_COMPLETED,
        priority          = NotificationPriority.NORMAL,
        title             = "Session complete",
        body              = (
            f"Your {duration}-minute session with {peer_name} has ended. "
            "How did it go? Leave feedback to help us improve."
        ),
        channel_data = {
            "session_id":        str(session.id),
            "peer_name":         peer_name,
            "duration_minutes":  duration,
            "feedback_pending":  True,
        },
    )

    if session.peer:
        _safe_notify(
            "on_session_completed[peer]",
            recipient         = session.peer.user,
            notification_type = NotificationType.SESSION_COMPLETED,
            priority          = NotificationPriority.NORMAL,
            title             = "Session complete",
            body              = (
                f"Your {duration}-minute session with {client_name} has ended. "
                "Thank you for your support."
            ),
            channel_data = {
                "session_id":        str(session.id),
                "client_name":       client_name,
                "duration_minutes":  duration,
                "feedback_pending":  True,
            },
        )


def on_session_cancelled(session, cancelled_by: str = "system") -> None:
    """
    Notify both participants when a session is cancelled.

    cancelled_by: "client" | "peer" | "system"
    """
    peer_name   = session.peer.display_name if session.peer else "the peer"
    client_name = session.client.display_name or "the client"

    client_body = {
        "peer":   f"{peer_name} had to cancel the session.",
        "system": "The session was cancelled due to a technical issue.",
    }.get(cancelled_by, "The session was cancelled.")

    _safe_notify(
        "on_session_cancelled[client]",
        recipient         = session.client.user,
        notification_type = NotificationType.SESSION_CANCELLED,
        priority          = NotificationPriority.NORMAL,
        title             = "Session cancelled",
        body              = client_body,
        channel_data = {
            "session_id":    str(session.id),
            "cancelled_by":  cancelled_by,
        },
    )

    if session.peer:
        peer_body = {
            "client": f"{client_name} cancelled the session.",
            "system": "The session was cancelled due to a technical issue.",
        }.get(cancelled_by, "The session was cancelled.")

        _safe_notify(
            "on_session_cancelled[peer]",
            recipient         = session.peer.user,
            notification_type = NotificationType.SESSION_CANCELLED,
            priority          = NotificationPriority.NORMAL,
            title             = "Session cancelled",
            body              = peer_body,
            channel_data = {
                "session_id":   str(session.id),
                "cancelled_by": cancelled_by,
            },
        )


# ===========================================================================
# Message events
# ===========================================================================

def on_new_message(message, room) -> None:
    """
    Notify the OTHER participant in a room of a new message.
    Skipped for system messages (sender=None).

    Called by: rooms.consumers.ChatConsumer after a message is persisted.

    Note: we do NOT send push for every single message — only when the
    recipient is NOT connected to the room WebSocket. The consumer handles
    in-room real-time delivery. This notification is a background-push
    fallback for offline recipients.
    """
    if message.sender is None:
        return  # system message

    # Determine the OTHER participant
    sender_id  = message.sender_id
    client_id  = room.client_id
    peer_id    = room.peer_id
    recipient_id = peer_id if sender_id == client_id else client_id

    if not recipient_id:
        return

    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        recipient = User.objects.get(pk=recipient_id, is_active=True, deleted_at__isnull=True)
    except Exception:
        return

    sender_name = message.sender.get_full_name() or "Someone"
    preview     = (message.content[:60] + "…") if len(message.content) > 60 else message.content
    if not preview and message.media_mime:
        preview = f"Sent a {message.media_mime.split('/')[0] or 'file'}"

    _safe_notify(
        "on_new_message",
        recipient         = recipient,
        notification_type = NotificationType.NEW_MESSAGE,
        priority          = NotificationPriority.NORMAL,
        title             = f"New message from {sender_name}",
        body              = preview,
        channel_data = {
            "room_id":       str(room.room_id),
            "message_id":    str(message.id),
            "sender_id":     str(sender_id),
            "sender_name":   sender_name,
            "message_preview": preview,
        },
    )


# ===========================================================================
# Call events
# ===========================================================================

def on_call_incoming(call, room) -> None:
    """
    Notify the non-initiating participant of an incoming call.

    Called by: rooms.consumers.ChatConsumer._handle_call_initiate.
    """
    initiator_id = call.initiator_id
    recipient_id = room.peer_id if initiator_id == room.client_id else room.client_id

    if not recipient_id:
        return

    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        recipient = User.objects.get(pk=recipient_id, is_active=True, deleted_at__isnull=True)
    except Exception:
        return

    initiator_name = call.initiator.get_full_name() if call.initiator else "Someone"
    call_type_label = "Video" if call.call_type == "video" else "Audio"

    _safe_notify(
        "on_call_incoming",
        recipient         = recipient,
        notification_type = NotificationType.CALL_INCOMING,
        priority          = NotificationPriority.URGENT,
        title             = f"Incoming {call_type_label.lower()} call",
        body              = f"{initiator_name} is calling you.",
        channel_data = {
            "call_id":      str(call.id),
            "call_type":    call.call_type,
            "room_id":      str(room.room_id),
            "initiator_id": str(initiator_id),
            "initiator_name": initiator_name,
        },
    )


def on_call_missed(call, room) -> None:
    """
    Notify the initiator that their call was not answered.

    Called by: rooms.consumers.ChatConsumer._handle_call_end
    when status = MISSED.
    """
    if not call.initiator:
        return

    other_id    = room.peer_id if call.initiator_id == room.client_id else room.client_id
    other_name  = "The other participant"
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        other = User.objects.get(pk=other_id)
        other_name = other.get_full_name() or other_name
    except Exception:
        pass

    _safe_notify(
        "on_call_missed",
        recipient         = call.initiator,
        notification_type = NotificationType.CALL_MISSED,
        priority          = NotificationPriority.NORMAL,
        title             = "Missed call",
        body              = f"{other_name} didn't answer your {call.call_type} call.",
        channel_data = {
            "call_id":   str(call.id),
            "call_type": call.call_type,
            "room_id":   str(room.room_id),
        },
    )


# ===========================================================================
# Peer pipeline events
# ===========================================================================

def on_application_received(user, profile) -> None:
    """Confirm to the peer that their application was received."""
    _safe_notify(
        "on_application_received",
        recipient         = user,
        notification_type = NotificationType.APPLICATION_RECEIVED,
        priority          = NotificationPriority.NORMAL,
        title             = "Application received",
        body              = (
            "Thank you for applying to be a peer supporter on Emovia. "
            "We'll be in touch once your email is verified and vetting begins."
        ),
        channel_data = {},
    )


def on_vetting_update(user, new_status: str, message: str = "") -> None:
    """Notify a peer of a change in their vetting pipeline status."""
    status_labels = {
        "screening": "Your application is now in screening",
        "training":  "You've been approved for training",
        "active":    "Congratulations — your account is now active",
        "suspended": "Your account has been suspended",
        "retired":   "Your peer account has been retired",
    }
    title = status_labels.get(new_status, "Application status update")
    body  = message or title

    priority = (
        NotificationPriority.HIGH
        if new_status in ("active", "suspended")
        else NotificationPriority.NORMAL
    )
    notification_type = (
        NotificationType.PEER_ACTIVATED   if new_status == "active"
        else NotificationType.PEER_SUSPENDED if new_status == "suspended"
        else NotificationType.VETTING_UPDATE
    )

    _safe_notify(
        "on_vetting_update",
        recipient         = user,
        notification_type = notification_type,
        priority          = priority,
        title             = title,
        body              = body,
        channel_data = {"new_status": new_status},
    )


def on_training_assigned(user, module_name: str = "") -> None:
    """Notify a peer that a training module has been assigned."""
    _safe_notify(
        "on_training_assigned",
        recipient         = user,
        notification_type = NotificationType.TRAINING_ASSIGNED,
        priority          = NotificationPriority.NORMAL,
        title             = "Training module assigned",
        body              = (
            f"A new training module{f': {module_name}' if module_name else ''} "
            "has been assigned to you. Complete it to progress in the vetting pipeline."
        ),
        channel_data = {"module_name": module_name},
    )


# ===========================================================================
# Account events
# ===========================================================================

def on_reconsent_required(user, document: str) -> None:
    """
    Notify a user that they need to re-consent to an updated document.

    document: "terms" | "privacy" | "code_of_conduct"
    """
    labels = {
        "terms":            "Terms of Service",
        "privacy":          "Privacy Policy",
        "code_of_conduct":  "Peer Code of Conduct",
    }
    doc_label = labels.get(document, document)

    _safe_notify(
        "on_reconsent_required",
        recipient         = user,
        notification_type = NotificationType.RECONSENT_REQUIRED,
        priority          = NotificationPriority.HIGH,
        title             = f"Updated {doc_label}",
        body              = (
            f"We've updated our {doc_label}. "
            "Please review and accept the new version to continue using Emovia."
        ),
        channel_data = {"document": document, "doc_label": doc_label},
    )


# ===========================================================================
# Feedback events
# ===========================================================================

def on_feedback_reminder(session, for_user) -> None:
    """
    Remind a participant to leave feedback for a completed session.
    Typically scheduled 30 minutes after session end.

    for_user: the User who hasn't left feedback yet.
    """
    other_name = (
        session.peer.display_name if for_user == session.client.user
        else (session.client.display_name or "your client")
    )

    _safe_notify(
        "on_feedback_reminder",
        recipient         = for_user,
        notification_type = NotificationType.FEEDBACK_REMINDER,
        priority          = NotificationPriority.LOW,
        title             = "How was your session?",
        body              = (
            f"Your session with {other_name} is complete. "
            "Take a moment to share your experience."
        ),
        channel_data = {
            "session_id": str(session.id),
            "other_name": other_name,
        },
    )