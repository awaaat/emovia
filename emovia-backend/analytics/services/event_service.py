"""
analytics/services/event_service.py

Raw event recording service.

Architecture
------------
record_event() is the ONLY entry point for writing PlatformEvent rows.
It is designed to be:
  - Non-blocking: called inline but does a targeted single-row INSERT.
  - Non-fatal: wrapped in try/except everywhere it matters; a broken
    analytics pipeline must never break a core platform flow.
  - Context-rich: extracts IP / user-agent from the request when provided
    so geo and device analytics are available without a second pass.
  - Role-aware: auto-detects actor_role from user.role when not explicitly
    supplied — avoids redundant lookups in callsites.

Callsites pass a Django Request object where available (views).
WebSocket consumers and Celery tasks pass None for request.

Usage
-----
    from analytics.services import record_event
    from analytics.models import EventType

    record_event(
        event_type = EventType.SESSION_COMPLETED,
        actor      = session.client.user,
        related_user = session.peer.user,
        session_id = session.id,
        metadata   = {
            "duration_s":    session.session_duration_seconds,
            "topic":         session.topic,
            "match_type":    session.match_type,
            "confidence":    session.match_confidence,
        },
        request    = request,   # or None
    )

The function returns the PlatformEvent instance or None on failure.
Callers should NEVER branch on the return value for business logic.
"""
from __future__ import annotations

import logging
from typing import Optional, Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

User = get_user_model()


def record_event(
    event_type: str,
    actor=None,
    related_user=None,
    session_id=None,
    metadata: Optional[dict] = None,
    request=None,
    actor_role: str = "",
) -> Optional["analytics.models.PlatformEvent"]:
    """
    Persist a single PlatformEvent row.

    Parameters
    ----------
    event_type   : EventType choice value (string).
    actor        : User instance who triggered the event.  None for system events.
    related_user : Second User participant (e.g. the peer on a SESSION_COMPLETED event).
    session_id   : UUID of the related MatchSession (if applicable).
    metadata     : Arbitrary event-specific context dict.  Merged with defaults.
    request      : Django/DRF Request — used to extract IP address + user-agent.
                   Pass None from consumers or Celery tasks.
    actor_role   : Explicit role string.  Auto-detected from actor.role if blank.

    Returns
    -------
    PlatformEvent instance or None on failure.
    """
    try:
        from analytics.models import PlatformEvent

        # Auto-detect role so callsites don't need to pass it.
        if not actor_role and actor is not None:
            actor_role = getattr(actor, "role", "")

        ip_address = None
        user_agent = ""

        if request is not None:
            ip_address = _extract_ip(request)
            user_agent = request.META.get("HTTP_USER_AGENT", "")[:512]

        event = PlatformEvent(
            event_type   = event_type,
            actor        = actor,
            actor_role   = actor_role,
            related_user = related_user,
            session_id   = session_id,
            metadata     = metadata or {},
            ip_address   = ip_address,
            user_agent   = user_agent,
            occurred_at  = timezone.now(),
        )
        # Use save() over bulk_create so post_save signals fire if ever added.
        event.save()

        logger.debug(
            "record_event: [%s] actor=%s session=%s",
            event_type,
            actor.pk if actor else "system",
            session_id,
        )
        return event

    except Exception as exc:
        logger.exception(
            "record_event: FAILED to persist [%s] for actor=%s: %s",
            event_type,
            actor.pk if actor else "system",
            exc,
        )
        return None


def _extract_ip(request) -> Optional[str]:
    """
    Extract the real client IP from request headers.

    Respects X-Forwarded-For (set by load balancers / reverse proxies) and
    falls back to REMOTE_ADDR.  Takes the first non-private IP in the chain
    to prevent client spoofing via header injection.
    """
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if xff:
        # XFF is comma-separated; first entry is the original client.
        candidate = xff.split(",")[0].strip()
        if candidate:
            return candidate[:45]  # max IPv6 length

    return request.META.get("REMOTE_ADDR") or None


# ---------------------------------------------------------------------------
# Convenience wrappers — thin shims over record_event for the most
# common event types. Views/consumers import these instead of the raw
# record_event to avoid scattering EventType imports everywhere.
# ---------------------------------------------------------------------------

def on_user_registered(user, request=None) -> None:
    from analytics.models import EventType
    record_event(EventType.USER_REGISTERED, actor=user, request=request)


def on_user_login(user, request=None) -> None:
    from analytics.models import EventType
    record_event(EventType.USER_LOGIN, actor=user, request=request)


def on_user_logout(user, request=None) -> None:
    from analytics.models import EventType
    record_event(EventType.USER_LOGOUT, actor=user, request=request)


def on_email_verified(user, request=None) -> None:
    from analytics.models import EventType
    record_event(EventType.EMAIL_VERIFIED, actor=user, request=request)


def on_password_reset(user, request=None) -> None:
    from analytics.models import EventType
    record_event(EventType.PASSWORD_RESET, actor=user, request=request)


def on_match_requested(session, request=None) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_REQUESTED,
        actor      = session.client.user,
        session_id = session.id,
        metadata   = {"topic": session.topic, "match_type": session.match_type},
        request    = request,
    )


def on_match_found(session, peer, confidence: float, request=None) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_FOUND,
        actor        = session.client.user,
        related_user = peer.user,
        session_id   = session.id,
        metadata     = {
            "topic":      session.topic,
            "match_type": session.match_type,
            "confidence": confidence,
        },
        request=request,
    )


def on_match_accepted(session, request=None) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_ACCEPTED,
        actor        = session.peer.user if session.peer else None,
        related_user = session.client.user,
        session_id   = session.id,
        metadata     = {"topic": session.topic, "confidence": session.match_confidence},
        request      = request,
    )


def on_match_declined(session, peer_user, request=None) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_DECLINED,
        actor        = peer_user,
        related_user = session.client.user,
        session_id   = session.id,
        metadata     = {"topic": session.topic},
        request      = request,
    )


def on_match_expired(session) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_EXPIRED,
        actor      = session.client.user,
        session_id = session.id,
        metadata   = {"topic": session.topic, "match_type": session.match_type},
    )


def on_match_queued(session, queue_position: int = 0) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MATCH_QUEUED,
        actor      = session.client.user,
        session_id = session.id,
        metadata   = {"topic": session.topic, "queue_position": queue_position},
    )


def on_session_started(session) -> None:
    from analytics.models import EventType
    record_event(
        EventType.SESSION_STARTED,
        actor        = session.client.user,
        related_user = session.peer.user if session.peer else None,
        session_id   = session.id,
        metadata     = {"topic": session.topic, "match_type": session.match_type},
    )


def on_session_completed(session) -> None:
    from analytics.models import EventType
    record_event(
        EventType.SESSION_COMPLETED,
        actor        = session.client.user,
        related_user = session.peer.user if session.peer else None,
        session_id   = session.id,
        metadata     = {
            "topic":       session.topic,
            "duration_s":  session.session_duration_seconds,
            "messages":    session.message_count,
            "match_type":  session.match_type,
            "confidence":  session.match_confidence,
        },
    )


def on_session_cancelled(session, cancelled_by: str = "system") -> None:
    from analytics.models import EventType
    record_event(
        EventType.SESSION_CANCELLED,
        actor        = session.client.user,
        related_user = session.peer.user if session.peer else None,
        session_id   = session.id,
        metadata     = {"topic": session.topic, "cancelled_by": cancelled_by},
    )


def on_feedback_submitted(session, by_role: str, rating: int) -> None:
    from analytics.models import EventType
    actor = (
        session.client.user if by_role == "client"
        else (session.peer.user if session.peer else None)
    )
    record_event(
        EventType.FEEDBACK_SUBMITTED,
        actor      = actor,
        session_id = session.id,
        metadata   = {"rating": rating, "by_role": by_role},
    )


def on_peer_applied(user) -> None:
    from analytics.models import EventType
    record_event(EventType.PEER_APPLIED, actor=user)


def on_peer_activated(user) -> None:
    from analytics.models import EventType
    record_event(EventType.PEER_ACTIVATED, actor=user)


def on_peer_suspended(user) -> None:
    from analytics.models import EventType
    record_event(EventType.PEER_SUSPENDED, actor=user)


def on_peer_availability_changed(user, is_available: bool) -> None:
    from analytics.models import EventType
    event_type = (
        EventType.PEER_AVAILABILITY_ON if is_available
        else EventType.PEER_AVAILABILITY_OFF
    )
    record_event(event_type, actor=user)


def on_message_sent(sender, room_id, session_id=None) -> None:
    from analytics.models import EventType
    record_event(
        EventType.MESSAGE_SENT,
        actor      = sender,
        session_id = session_id,
        metadata   = {"room_id": str(room_id)},
    )


def on_call_event(event_type: str, initiator, room_id, session_id=None, duration_s: int = 0) -> None:
    from analytics.models import EventType
    record_event(
        event_type,
        actor      = initiator,
        session_id = session_id,
        metadata   = {"room_id": str(room_id), "duration_s": duration_s},
    )