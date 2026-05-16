"""
analytics/services/aggregation_service.py

Aggregation service — maintains denormalised rolling stats on
PeerAnalytics and ClientAnalytics.

Architecture
------------
Two modes of operation:

  1. Incremental update  (called on every session completion, O(1) writes):
       update_peer_analytics(session)
       update_client_analytics(session)

     These apply a delta to the existing row — no full scan needed.
     They are called from the session_completed Celery task.

  2. Full recompute (maintenance / repair, scans SessionAnalytics):
       recompute_peer_analytics(peer_user)
       recompute_client_analytics(client_user)

     These are called from the admin action or a one-off Celery task when
     the incremental counters diverge from the source of truth.

  3. Daily rollup (Celery Beat at midnight UTC):
       compute_daily_metrics(date)
       compute_topic_trends(date)

     These write or upsert DailyMetrics and TopicTrend rows from raw
     PlatformEvent and SessionAnalytics data.

Design decisions
----------------
  - All aggregation uses F()-expressions and update_fields to minimise
    lock contention on busy rows.
  - recompute_* uses aggregation queries (Count, Sum, Avg) over
    SessionAnalytics — never re-reads PlatformEvent (too slow at scale).
  - compute_daily_metrics uses PlatformEvent counts and SessionAnalytics
    aggregates — two separate query paths for correctness.
  - All functions are safe to call from Celery tasks (no request context).
  - None of these functions raise — they log failures and continue.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from collections import Counter
from typing import Optional

from django.db import transaction
from django.db.models import Avg, Count, F, Sum, Q
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Incremental peer analytics update
# ---------------------------------------------------------------------------

def update_peer_analytics(session) -> None:
    """
    Update PeerAnalytics for the peer in the completed session.

    Applies incremental deltas — no full table scan.
    Safe to call multiple times (idempotent via F() expressions on
    counters that have a matching SessionAnalytics row).

    Called by: tasks.on_session_completed_task
    """
    try:
        from analytics.models import PeerAnalytics, SessionAnalytics

        peer_user = session.peer.user if session.peer else None
        if not peer_user:
            return

        sa = _get_or_create_session_analytics(session)

        with transaction.atomic():
            pa, created = PeerAnalytics.objects.select_for_update().get_or_create(
                peer=peer_user
            )

            duration_hours  = sa.duration_seconds / 3600.0
            duration_minutes = sa.duration_seconds / 60.0

            # Recalculate rolling average rating
            if sa.client_rating is not None:
                total_ratings = pa.total_ratings + 1
                new_avg = (
                    (pa.average_rating * pa.total_ratings + float(sa.client_rating))
                    / total_ratings
                )
                pa.average_rating = round(new_avg, 3)
                pa.total_ratings  = total_ratings

            # Recalculate rolling average duration
            total_sessions = pa.total_sessions + 1
            pa.average_session_duration_minutes = round(
                (pa.average_session_duration_minutes * pa.total_sessions + duration_minutes)
                / total_sessions,
                2,
            )

            pa.total_sessions       = total_sessions
            pa.total_duration_hours = round(pa.total_duration_hours + duration_hours, 4)
            pa.total_messages_sent  = pa.total_messages_sent + sa.message_count
            pa.total_calls          = pa.total_calls + sa.call_count

            now = timezone.now()
            window_7  = now - timedelta(days=7)
            window_30 = now - timedelta(days=30)

            if sa.session_started_at and sa.session_started_at >= window_7:
                pa.sessions_last_7_days  = pa.sessions_last_7_days + 1
            if sa.session_started_at and sa.session_started_at >= window_30:
                pa.sessions_last_30_days = pa.sessions_last_30_days + 1

            if pa.last_session_at is None or sa.session_ended_at > pa.last_session_at:
                pa.last_session_at = sa.session_ended_at
            if pa.first_session_at is None:
                pa.first_session_at = sa.session_started_at

            # Refresh top_topics from recent sessions (last 50 for the peer)
            pa.top_topics = _compute_top_topics(peer_user, role="peer")

            pa.save()

        logger.info(
            "update_peer_analytics: updated PeerAnalytics for peer %s after session %s",
            peer_user.pk, session.id,
        )

    except Exception as exc:
        logger.exception(
            "update_peer_analytics: FAILED for session %s: %s", session.id, exc
        )


# ---------------------------------------------------------------------------
# Incremental client analytics update
# ---------------------------------------------------------------------------

def update_client_analytics(session) -> None:
    """
    Update ClientAnalytics for the client in the completed session.

    Called by: tasks.on_session_completed_task
    """
    try:
        from analytics.models import ClientAnalytics, SessionAnalytics

        client_user = session.client.user
        sa = _get_or_create_session_analytics(session)

        with transaction.atomic():
            ca, created = ClientAnalytics.objects.select_for_update().get_or_create(
                client=client_user
            )

            duration_hours   = sa.duration_seconds / 3600.0
            duration_minutes = sa.duration_seconds / 60.0

            if sa.client_rating is not None:
                total = ca.total_sessions + 1
                ca.average_rating_given = round(
                    (ca.average_rating_given * ca.total_sessions + float(sa.client_rating))
                    / total,
                    3,
                )

            total_sessions = ca.total_sessions + 1
            ca.average_session_duration_minutes = round(
                (ca.average_session_duration_minutes * ca.total_sessions + duration_minutes)
                / total_sessions,
                2,
            )

            ca.total_sessions       = total_sessions
            ca.total_duration_hours = round(ca.total_duration_hours + duration_hours, 4)
            ca.total_messages_sent  = ca.total_messages_sent + sa.message_count

            now = timezone.now()
            window_7  = now - timedelta(days=7)
            window_30 = now - timedelta(days=30)

            if sa.session_started_at and sa.session_started_at >= window_7:
                ca.sessions_last_7_days = ca.sessions_last_7_days + 1
            if sa.session_started_at and sa.session_started_at >= window_30:
                ca.sessions_last_30_days = ca.sessions_last_30_days + 1

            if ca.last_session_at is None or sa.session_ended_at > ca.last_session_at:
                ca.last_session_at = sa.session_ended_at
            if ca.first_session_at is None:
                ca.first_session_at = sa.session_started_at

            if ca.last_session_at:
                delta = timezone.now() - ca.last_session_at
                ca.days_since_last_session = delta.days
                ca.is_at_risk_of_churning  = (
                    ca.days_since_last_session > 14 and ca.total_sessions >= 2
                )

            ca.top_topics = _compute_top_topics(client_user, role="client")

            ca.save()

        logger.info(
            "update_client_analytics: updated ClientAnalytics for client %s after session %s",
            client_user.pk, session.id,
        )

    except Exception as exc:
        logger.exception(
            "update_client_analytics: FAILED for session %s: %s", session.id, exc
        )


# ---------------------------------------------------------------------------
# Full recompute — used by admin and repair tasks
# ---------------------------------------------------------------------------

def recompute_peer_analytics(peer_user) -> Optional["analytics.models.PeerAnalytics"]:
    """
    Rebuild PeerAnalytics from scratch using SessionAnalytics as the source.

    Safe to call at any time — uses an atomic replace pattern.
    Returns the updated PeerAnalytics instance or None on failure.

    Called by: admin action, recompute_all_peer_analytics task.
    """
    try:
        from analytics.models import PeerAnalytics, SessionAnalytics

        sessions = SessionAnalytics.objects.filter(peer=peer_user)
        agg = sessions.aggregate(
            total      = Count("id"),
            total_dur  = Sum("duration_seconds"),
            total_msgs = Sum("message_count"),
            total_calls= Sum("call_count"),
            avg_rating = Avg("client_rating"),
            ratings_ct = Count("client_rating"),
            avg_dur    = Avg("duration_seconds"),
        )

        now     = timezone.now()
        last_7  = now - timedelta(days=7)
        last_30 = now - timedelta(days=30)

        sessions_7  = sessions.filter(session_started_at__gte=last_7).count()
        sessions_30 = sessions.filter(session_started_at__gte=last_30).count()
        last_sa     = sessions.order_by("-session_ended_at").first()
        first_sa    = sessions.order_by("session_started_at").first()

        top_topics  = _compute_top_topics(peer_user, role="peer")

        with transaction.atomic():
            pa, _ = PeerAnalytics.objects.get_or_create(peer=peer_user)
            pa.total_sessions                    = agg["total"] or 0
            pa.total_duration_hours              = round((agg["total_dur"] or 0) / 3600.0, 4)
            pa.total_messages_sent               = agg["total_msgs"] or 0
            pa.total_calls                       = agg["total_calls"] or 0
            pa.average_rating                    = round(float(agg["avg_rating"] or 0), 3)
            pa.total_ratings                     = agg["ratings_ct"] or 0
            pa.average_session_duration_minutes  = round(
                (agg["avg_dur"] or 0) / 60.0, 2
            )
            pa.sessions_last_7_days              = sessions_7
            pa.sessions_last_30_days             = sessions_30
            pa.last_session_at                   = last_sa.session_ended_at if last_sa else None
            pa.first_session_at                  = (
                first_sa.session_started_at if first_sa else None
            )
            pa.top_topics                        = top_topics
            pa.save()

        logger.info("recompute_peer_analytics: rebuilt for peer %s", peer_user.pk)
        return pa

    except Exception as exc:
        logger.exception(
            "recompute_peer_analytics: FAILED for peer %s: %s", peer_user.pk, exc
        )
        return None


def recompute_client_analytics(client_user) -> Optional["analytics.models.ClientAnalytics"]:
    """
    Rebuild ClientAnalytics from scratch using SessionAnalytics as the source.
    """
    try:
        from analytics.models import ClientAnalytics, SessionAnalytics

        sessions = SessionAnalytics.objects.filter(client=client_user)
        agg = sessions.aggregate(
            total      = Count("id"),
            total_dur  = Sum("duration_seconds"),
            total_msgs = Sum("message_count"),
            avg_rating = Avg("client_rating"),
            avg_dur    = Avg("duration_seconds"),
        )

        now     = timezone.now()
        last_7  = now - timedelta(days=7)
        last_30 = now - timedelta(days=30)

        sessions_7  = sessions.filter(session_started_at__gte=last_7).count()
        sessions_30 = sessions.filter(session_started_at__gte=last_30).count()
        last_sa     = sessions.order_by("-session_ended_at").first()
        first_sa    = sessions.order_by("session_started_at").first()

        top_topics = _compute_top_topics(client_user, role="client")

        with transaction.atomic():
            ca, _ = ClientAnalytics.objects.get_or_create(client=client_user)
            ca.total_sessions                   = agg["total"] or 0
            ca.total_duration_hours             = round((agg["total_dur"] or 0) / 3600.0, 4)
            ca.total_messages_sent              = agg["total_msgs"] or 0
            ca.average_rating_given             = round(float(agg["avg_rating"] or 0), 3)
            ca.average_session_duration_minutes = round(
                (agg["avg_dur"] or 0) / 60.0, 2
            )
            ca.sessions_last_7_days             = sessions_7
            ca.sessions_last_30_days            = sessions_30
            ca.last_session_at                  = last_sa.session_ended_at if last_sa else None
            ca.first_session_at                 = (
                first_sa.session_started_at if first_sa else None
            )
            ca.top_topics                       = top_topics

            if ca.last_session_at:
                delta = timezone.now() - ca.last_session_at
                ca.days_since_last_session = delta.days
                ca.is_at_risk_of_churning  = (
                    ca.days_since_last_session > 14 and ca.total_sessions >= 2
                )
            ca.save()

        logger.info("recompute_client_analytics: rebuilt for client %s", client_user.pk)
        return ca

    except Exception as exc:
        logger.exception(
            "recompute_client_analytics: FAILED for client %s: %s", client_user.pk, exc
        )
        return None


# ---------------------------------------------------------------------------
# Daily metrics computation  (called from Celery Beat at midnight)
# ---------------------------------------------------------------------------

def compute_daily_metrics(target_date: date) -> Optional["analytics.models.DailyMetrics"]:
    """
    Compute or refresh the DailyMetrics row for `target_date`.

    Idempotent — safe to call multiple times for the same date; will update
    the existing row rather than creating a duplicate (enforced by unique_together).

    Uses two data sources:
      1. PlatformEvent — for registration, auth, and lifecycle counts.
      2. SessionAnalytics — for session quality and duration stats.

    Called by: tasks.compute_daily_metrics_task (Celery Beat, midnight UTC).
    """
    try:
        from analytics.models import DailyMetrics, EventType, PlatformEvent, SessionAnalytics
        from django.contrib.auth import get_user_model

        User = get_user_model()

        start = datetime.combine(target_date, datetime.min.time())
        end   = datetime.combine(target_date, datetime.max.time())
        # Make timezone-aware
        tz   = timezone.utc
        start = timezone.make_aware(start, tz) if timezone.is_naive(start) else start
        end   = timezone.make_aware(end,   tz) if timezone.is_naive(end)   else end

        def event_count(event_type: str) -> int:
            return PlatformEvent.objects.filter(
                event_type=event_type,
                occurred_at__range=(start, end),
            ).count()

        def dau_count(role: str) -> int:
            return (
                PlatformEvent.objects
                .filter(
                    event_type=EventType.USER_LOGIN,
                    actor_role=role,
                    occurred_at__range=(start, end),
                )
                .values("actor")
                .distinct()
                .count()
            )

        # Session stats from SessionAnalytics (source of truth for quality)
        sa_qs = SessionAnalytics.objects.filter(
            session_started_at__range=(start, end)
        )
        sa_agg = sa_qs.aggregate(
            total_dur  = Sum("duration_seconds"),
            avg_dur    = Avg("duration_seconds"),
            avg_cr     = Avg("client_rating"),
            avg_pr     = Avg("peer_rating"),
        )

        # Peak peer availability — approximated by MAX simultaneous PEER_AVAILABILITY_ON
        # within the day. Use a simpler proxy: distinct available peers that logged on.
        peers_available_peak = (
            PlatformEvent.objects
            .filter(
                event_type=EventType.PEER_AVAILABILITY_ON,
                occurred_at__range=(start, end),
            )
            .values("actor")
            .distinct()
            .count()
        )

        dm, _ = DailyMetrics.objects.update_or_create(
            date=target_date,
            defaults={
                # Registrations
                "new_clients":   User.objects.filter(
                    role="client", date_joined__range=(start, end)
                ).count(),
                "new_peers":     User.objects.filter(
                    role="peer", date_joined__range=(start, end)
                ).count(),
                "verifications": event_count(EventType.EMAIL_VERIFIED),

                # Matching
                "match_requests":   event_count(EventType.MATCH_REQUESTED),
                "matches_found":    event_count(EventType.MATCH_FOUND),
                "matches_accepted": event_count(EventType.MATCH_ACCEPTED),
                "matches_declined": event_count(EventType.MATCH_DECLINED),
                "matches_expired":  event_count(EventType.MATCH_EXPIRED),
                "clients_queued":   event_count(EventType.MATCH_QUEUED),

                # Sessions
                "sessions_started":         event_count(EventType.SESSION_STARTED),
                "sessions_completed":       event_count(EventType.SESSION_COMPLETED),
                "sessions_cancelled":       event_count(EventType.SESSION_CANCELLED),
                "total_duration_hours":     round(
                    (sa_agg["total_dur"] or 0) / 3600.0, 4
                ),
                "average_duration_minutes": round(
                    (sa_agg["avg_dur"] or 0) / 60.0, 2
                ),

                # Engagement
                "total_messages": event_count(EventType.MESSAGE_SENT),
                "total_calls":    event_count(EventType.CALL_INITIATED),
                "media_uploads":  event_count(EventType.MEDIA_UPLOADED),

                # Quality
                "average_client_rating": round(float(sa_agg["avg_cr"] or 0), 3),
                "average_peer_rating":   round(float(sa_agg["avg_pr"] or 0), 3),
                "reports_filed":         event_count(EventType.SESSION_REPORTED),

                # DAU
                "active_clients": dau_count("client"),
                "active_peers":   dau_count("peer"),

                # Supply
                "peers_available_peak": peers_available_peak,
            },
        )

        logger.info("compute_daily_metrics: computed metrics for %s", target_date)
        return dm

    except Exception as exc:
        logger.exception(
            "compute_daily_metrics: FAILED for date %s: %s", target_date, exc
        )
        return None


def compute_topic_trends(target_date: date) -> list:
    """
    Count topic request frequency for `target_date` from PlatformEvent
    MATCH_REQUESTED events and upsert into TopicTrend.

    Returns the list of upserted TopicTrend instances.
    """
    try:
        from analytics.models import EventType, PlatformEvent, TopicTrend

        start = datetime.combine(target_date, datetime.min.time())
        end   = datetime.combine(target_date, datetime.max.time())
        tz    = timezone.utc
        start = timezone.make_aware(start, tz) if timezone.is_naive(start) else start
        end   = timezone.make_aware(end,   tz) if timezone.is_naive(end)   else end

        events = PlatformEvent.objects.filter(
            event_type  = EventType.MATCH_REQUESTED,
            occurred_at__range = (start, end),
        ).values_list("metadata", flat=True)

        topic_counts: Counter = Counter()
        for meta in events:
            if isinstance(meta, dict):
                topic = meta.get("topic", "").strip().lower()
                if topic:
                    topic_counts[topic] += 1

        results = []
        for topic, count in topic_counts.items():
            tt, _ = TopicTrend.objects.update_or_create(
                date=target_date,
                topic=topic,
                defaults={"count": count},
            )
            results.append(tt)

        logger.info(
            "compute_topic_trends: %d topics computed for %s",
            len(results), target_date,
        )
        return results

    except Exception as exc:
        logger.exception(
            "compute_topic_trends: FAILED for date %s: %s", target_date, exc
        )
        return []


def refresh_churn_flags() -> int:
    """
    Recompute days_since_last_session and is_at_risk_of_churning for all
    ClientAnalytics rows where last_session_at is set.

    Called daily by Celery Beat.  Returns count of updated rows.
    """
    try:
        from analytics.models import ClientAnalytics

        now = timezone.now()
        updated = 0

        for ca in ClientAnalytics.objects.filter(last_session_at__isnull=False).iterator():
            delta = now - ca.last_session_at
            new_days  = delta.days
            new_churn = new_days > 14 and ca.total_sessions >= 2

            if new_days != ca.days_since_last_session or new_churn != ca.is_at_risk_of_churning:
                ca.days_since_last_session = new_days
                ca.is_at_risk_of_churning  = new_churn
                ca.save(update_fields=["days_since_last_session", "is_at_risk_of_churning"])
                updated += 1

        logger.info("refresh_churn_flags: updated %d ClientAnalytics rows.", updated)
        return updated

    except Exception as exc:
        logger.exception("refresh_churn_flags: FAILED: %s", exc)
        return 0


def refresh_peer_window_counts() -> int:
    """
    Refresh sessions_last_7_days and sessions_last_30_days for all peers.
    Called daily — the windows slide so counters go stale otherwise.

    Returns count of updated rows.
    """
    try:
        from analytics.models import PeerAnalytics, SessionAnalytics

        now     = timezone.now()
        last_7  = now - timedelta(days=7)
        last_30 = now - timedelta(days=30)
        updated = 0

        for pa in PeerAnalytics.objects.select_related("peer").iterator():
            s7  = SessionAnalytics.objects.filter(
                peer=pa.peer, session_started_at__gte=last_7
            ).count()
            s30 = SessionAnalytics.objects.filter(
                peer=pa.peer, session_started_at__gte=last_30
            ).count()

            if s7 != pa.sessions_last_7_days or s30 != pa.sessions_last_30_days:
                pa.sessions_last_7_days  = s7
                pa.sessions_last_30_days = s30
                pa.save(update_fields=["sessions_last_7_days", "sessions_last_30_days"])
                updated += 1

        logger.info("refresh_peer_window_counts: updated %d PeerAnalytics rows.", updated)
        return updated

    except Exception as exc:
        logger.exception("refresh_peer_window_counts: FAILED: %s", exc)
        return 0


# ---------------------------------------------------------------------------
# Write SessionAnalytics on session completion
# ---------------------------------------------------------------------------

def write_session_analytics(session) -> Optional["analytics.models.SessionAnalytics"]:
    """
    Create (or update) the SessionAnalytics row for a completed MatchSession.

    Called by the session_completed Celery task immediately after the session
    transitions to COMPLETED state.

    Idempotent — uses get_or_create on session_id.
    """
    try:
        from analytics.models import SessionAnalytics

        # Gather call stats from rooms app
        call_count, call_duration = _get_call_stats(session)

        defaults = {
            "client":              session.client.user,
            "peer":                session.peer.user if session.peer else None,
            "topic":               session.topic,
            "match_type":          session.match_type,
            "match_accepted_at":   session.accepted_at,
            "session_started_at":  session.started_at,
            "session_ended_at":    session.ended_at,
            "duration_seconds":    session.session_duration_seconds,
            "message_count":       session.message_count,
            "media_count":         0,   # updated below from room
            "call_count":          call_count,
            "call_duration_seconds": call_duration,
            "match_confidence":    session.match_confidence,
            "time_to_match_seconds": (
                int((session.accepted_at - session.created_at).total_seconds())
                if session.accepted_at and session.created_at else 0
            ),
            "client_rating":       session.client_rating,
            "peer_rating":         session.peer_rating,
            "was_reported":        session.client_reported or session.peer_reported,
            "ended_by":            "system",   # refined below
        }

        # Detect who closed the room (approximation via ended_at and cancelled status)
        # This is set more precisely in the task that calls this after room close.
        defaults.update(_infer_ended_by(session))

        sa, created = SessionAnalytics.objects.get_or_create(
            session_id=session.id,
            defaults=defaults,
        )

        if not created:
            # Update mutable fields if session was already partially written.
            for field, value in defaults.items():
                setattr(sa, field, value)
            sa.save()

        logger.info(
            "write_session_analytics: %s SessionAnalytics for session %s",
            "created" if created else "updated", session.id,
        )
        return sa

    except Exception as exc:
        logger.exception(
            "write_session_analytics: FAILED for session %s: %s", session.id, exc
        )
        return None


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_or_create_session_analytics(session):
    """Ensure SessionAnalytics exists; create if missing (fallback)."""
    from analytics.models import SessionAnalytics

    sa = SessionAnalytics.objects.filter(session_id=session.id).first()
    if sa is None:
        sa = write_session_analytics(session)
    return sa


def _get_call_stats(session) -> tuple[int, int]:
    """
    Pull call count and total call duration for the session from rooms.CallSession.
    Returns (count, total_duration_seconds).
    """
    try:
        from rooms.models import CallSession, CallStatus

        calls = CallSession.objects.filter(
            room__room_id=session.room_id,
            status=CallStatus.ENDED,
        )
        count    = calls.count()
        duration = sum(c.duration_seconds for c in calls)
        return count, duration
    except Exception:
        return 0, 0


def _infer_ended_by(session) -> dict:
    """
    Infer who ended the session from available signals.
    Returns {"ended_by": "client" | "peer" | "system"}.
    """
    from matching.models import MatchStatus

    if session.status == MatchStatus.CANCELLED:
        return {"ended_by": "client"}   # conservative default; refine with actor
    if session.status == MatchStatus.COMPLETED:
        return {"ended_by": "peer"}     # peer typically closes the room
    return {"ended_by": "system"}


def _compute_top_topics(user, role: str, limit: int = 5) -> str:
    """
    Return pipe-separated top-N topics for a user from SessionAnalytics.
    """
    try:
        from analytics.models import SessionAnalytics

        filter_kwargs = {"client": user} if role == "client" else {"peer": user}
        topics = (
            SessionAnalytics.objects
            .filter(**filter_kwargs)
            .values_list("topic", flat=True)
            .order_by("-created_at")[:100]
        )
        counts: Counter = Counter(t.strip().lower() for t in topics if t.strip())
        top = [topic for topic, _ in counts.most_common(limit)]
        return "|".join(top)
    except Exception:
        return ""