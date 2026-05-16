"""
analytics/tasks.py

Celery tasks for the analytics app.

Task inventory
--------------

  Triggered by platform events (called from callsite integrations):
    on_session_completed_task(session_id)
        Writes SessionAnalytics, updates PeerAnalytics and ClientAnalytics.
        Retries 3× with exponential backoff.

  Periodic (Celery Beat):
    compute_daily_metrics_task()
        Runs at 00:05 UTC daily. Computes DailyMetrics + TopicTrend for yesterday.
        Idempotent — safe to rerun.

    refresh_churn_flags_task()
        Runs at 01:00 UTC daily. Updates is_at_risk_of_churning for all clients.

    refresh_peer_window_counts_task()
        Runs at 01:30 UTC daily. Slides the 7/30-day session windows for peers.

    recompute_all_peer_analytics_task()
        Runs weekly (Sunday 03:00 UTC). Full rebuild of all PeerAnalytics rows
        from SessionAnalytics source of truth.

    recompute_all_client_analytics_task()
        Runs weekly (Sunday 03:30 UTC). Full rebuild of all ClientAnalytics rows.

    purge_stale_events_task()
        Runs monthly. Hard-deletes PlatformEvent rows older than 2 years.
        Retains SessionAnalytics indefinitely (aggregated, not personal).

  On-demand (admin triggers):
    recompute_peer_analytics_task(peer_user_id)
    recompute_client_analytics_task(client_user_id)

Beat schedule additions
-----------------------
These tasks must be added to app.conf.beat_schedule in core/celery.py:

    "analytics-daily-metrics": {
        "task":     "analytics.compute_daily_metrics_task",
        "schedule": crontab(hour=0, minute=5),
        "options":  {"expires": 3600},
    },
    "analytics-churn-flags": {
        "task":     "analytics.refresh_churn_flags_task",
        "schedule": crontab(hour=1, minute=0),
        "options":  {"expires": 3600},
    },
    "analytics-peer-windows": {
        "task":     "analytics.refresh_peer_window_counts_task",
        "schedule": crontab(hour=1, minute=30),
        "options":  {"expires": 3600},
    },
    "analytics-recompute-peers": {
        "task":     "analytics.recompute_all_peer_analytics_task",
        "schedule": crontab(hour=3, minute=0, day_of_week=0),
        "options":  {"expires": 7200},
    },
    "analytics-recompute-clients": {
        "task":     "analytics.recompute_all_client_analytics_task",
        "schedule": crontab(hour=3, minute=30, day_of_week=0),
        "options":  {"expires": 7200},
    },
    "analytics-purge-events": {
        "task":     "analytics.purge_stale_events_task",
        "schedule": crontab(hour=4, minute=0, day_of_month=1),
        "options":  {"expires": 14400},
    },
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Session completion — triggered immediately after session ends
# ---------------------------------------------------------------------------

@shared_task(
    bind                = True,
    max_retries         = 3,
    default_retry_delay = 30,
    name                = "analytics.on_session_completed_task",
    acks_late           = True,
)
def on_session_completed_task(self, session_id: str) -> None:
    """
    Write SessionAnalytics + update rolling aggregates after a session completes.

    Called by: rooms.views.RoomCloseView and matching.views.SessionFeedbackView
    (after the matching session transitions to COMPLETED).

    Steps:
      1. Load the MatchSession from the DB.
      2. Write (or update) the SessionAnalytics row.
      3. Update PeerAnalytics (incremental delta).
      4. Update ClientAnalytics (incremental delta).
      5. Record completion event in PlatformEvent stream.

    All three writes are independent — a failure in step 3 does not
    block steps 4 or 5.
    """
    try:
        from matching.models import MatchSession
        session = MatchSession.objects.select_related(
            "client__user", "peer__user"
        ).get(id=session_id)
    except Exception as exc:
        logger.warning(
            "on_session_completed_task: session %s not found — %s", session_id, exc
        )
        return

    from analytics.services.aggregation_service import (
        write_session_analytics,
        update_peer_analytics,
        update_client_analytics,
    )
    from analytics.services.event_service import on_session_completed

    # Step 2 — write SessionAnalytics
    try:
        write_session_analytics(session)
    except Exception as exc:
        logger.exception(
            "on_session_completed_task: write_session_analytics failed for %s: %s",
            session_id, exc,
        )
        raise self.retry(exc=exc, countdown=30 * (2 ** self.request.retries))

    # Steps 3 & 4 — update rolling aggregates (non-fatal individually)
    update_peer_analytics(session)
    update_client_analytics(session)

    # Step 5 — event stream
    on_session_completed(session)

    logger.info(
        "on_session_completed_task: analytics written for session %s", session_id
    )


# ---------------------------------------------------------------------------
# Session feedback recorded — update ratings in SessionAnalytics
# ---------------------------------------------------------------------------

@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 10,
    name                = "analytics.on_feedback_submitted_task",
)
def on_feedback_submitted_task(
    self, session_id: str, by_role: str, rating: int
) -> None:
    """
    Update the SessionAnalytics row when a participant submits feedback.

    Ratings are written to MatchSession by the feedback view; this task
    syncs them into SessionAnalytics and triggers a lightweight
    PeerAnalytics rating refresh.
    """
    try:
        from analytics.models import SessionAnalytics
        from analytics.services.event_service import on_feedback_submitted
        from matching.models import MatchSession

        session = MatchSession.objects.select_related(
            "client__user", "peer__user"
        ).get(id=session_id)

        sa = SessionAnalytics.objects.filter(session_id=session_id).first()
        if sa is None:
            logger.warning(
                "on_feedback_submitted_task: SessionAnalytics missing for %s", session_id
            )
            return

        if by_role == "client":
            sa.client_rating = session.client_rating
            sa.save(update_fields=["client_rating"])
        elif by_role == "peer":
            sa.peer_rating = session.peer_rating
            sa.save(update_fields=["peer_rating"])

        on_feedback_submitted(session, by_role=by_role, rating=rating)

    except Exception as exc:
        logger.exception(
            "on_feedback_submitted_task: FAILED for session %s: %s", session_id, exc
        )
        raise self.retry(exc=exc, countdown=10 * (2 ** self.request.retries))


# ---------------------------------------------------------------------------
# Daily periodic tasks
# ---------------------------------------------------------------------------

@shared_task(name="analytics.compute_daily_metrics_task")
def compute_daily_metrics_task() -> None:
    """
    Compute DailyMetrics and TopicTrend for yesterday.
    Runs at 00:05 UTC via Celery Beat.
    Idempotent — calling twice for the same date is safe.
    """
    from analytics.services.aggregation_service import (
        compute_daily_metrics,
        compute_topic_trends,
    )

    yesterday = timezone.now().date() - timedelta(days=1)

    dm = compute_daily_metrics(yesterday)
    tt = compute_topic_trends(yesterday)

    logger.info(
        "compute_daily_metrics_task: completed for %s "
        "(metrics=%s, topic_rows=%d)",
        yesterday, "OK" if dm else "FAILED", len(tt),
    )


@shared_task(name="analytics.refresh_churn_flags_task")
def refresh_churn_flags_task() -> None:
    """
    Recompute churn risk for all client analytics rows.
    Runs at 01:00 UTC via Celery Beat.
    """
    from analytics.services.aggregation_service import refresh_churn_flags
    count = refresh_churn_flags()
    logger.info("refresh_churn_flags_task: updated %d rows.", count)


@shared_task(name="analytics.refresh_peer_window_counts_task")
def refresh_peer_window_counts_task() -> None:
    """
    Slide 7/30-day session windows for all peers.
    Runs at 01:30 UTC via Celery Beat.
    """
    from analytics.services.aggregation_service import refresh_peer_window_counts
    count = refresh_peer_window_counts()
    logger.info("refresh_peer_window_counts_task: updated %d rows.", count)


# ---------------------------------------------------------------------------
# Weekly full recompute — repair/reconciliation
# ---------------------------------------------------------------------------

@shared_task(name="analytics.recompute_all_peer_analytics_task")
def recompute_all_peer_analytics_task() -> None:
    """
    Full rebuild of all PeerAnalytics rows from SessionAnalytics.
    Runs Sunday 03:00 UTC via Celery Beat.

    Processes peers in batches of 50 to avoid long-running transactions.
    """
    from django.contrib.auth import get_user_model
    from analytics.services.aggregation_service import recompute_peer_analytics

    User = get_user_model()
    peers = User.objects.filter(
        role="peer", is_active=True, deleted_at__isnull=True
    ).values_list("pk", flat=True).iterator(chunk_size=50)

    ok = fail = 0
    for pk in peers:
        user = User.objects.get(pk=pk)
        result = recompute_peer_analytics(user)
        if result:
            ok += 1
        else:
            fail += 1

    logger.info(
        "recompute_all_peer_analytics_task: OK=%d FAILED=%d", ok, fail
    )


@shared_task(name="analytics.recompute_all_client_analytics_task")
def recompute_all_client_analytics_task() -> None:
    """
    Full rebuild of all ClientAnalytics rows from SessionAnalytics.
    Runs Sunday 03:30 UTC via Celery Beat.
    """
    from django.contrib.auth import get_user_model
    from analytics.services.aggregation_service import recompute_client_analytics

    User = get_user_model()
    clients = User.objects.filter(
        role="client", is_active=True, deleted_at__isnull=True
    ).values_list("pk", flat=True).iterator(chunk_size=50)

    ok = fail = 0
    for pk in clients:
        user = User.objects.get(pk=pk)
        result = recompute_client_analytics(user)
        if result:
            ok += 1
        else:
            fail += 1

    logger.info(
        "recompute_all_client_analytics_task: OK=%d FAILED=%d", ok, fail
    )


# ---------------------------------------------------------------------------
# On-demand single-user recompute (admin-triggered)
# ---------------------------------------------------------------------------

@shared_task(
    bind                = True,
    max_retries         = 1,
    name                = "analytics.recompute_peer_analytics_task",
)
def recompute_peer_analytics_task(self, peer_user_id: str) -> None:
    from django.contrib.auth import get_user_model
    from analytics.services.aggregation_service import recompute_peer_analytics

    try:
        User = get_user_model()
        user = User.objects.get(pk=peer_user_id)
        recompute_peer_analytics(user)
        logger.info("recompute_peer_analytics_task: done for peer %s", peer_user_id)
    except Exception as exc:
        logger.exception(
            "recompute_peer_analytics_task: FAILED for %s: %s", peer_user_id, exc
        )
        raise self.retry(exc=exc, countdown=60)


@shared_task(
    bind                = True,
    max_retries         = 1,
    name                = "analytics.recompute_client_analytics_task",
)
def recompute_client_analytics_task(self, client_user_id: str) -> None:
    from django.contrib.auth import get_user_model
    from analytics.services.aggregation_service import recompute_client_analytics

    try:
        User = get_user_model()
        user = User.objects.get(pk=client_user_id)
        recompute_client_analytics(user)
        logger.info(
            "recompute_client_analytics_task: done for client %s", client_user_id
        )
    except Exception as exc:
        logger.exception(
            "recompute_client_analytics_task: FAILED for %s: %s", client_user_id, exc
        )
        raise self.retry(exc=exc, countdown=60)


# ---------------------------------------------------------------------------
# Data retention — purge old raw events
# ---------------------------------------------------------------------------

@shared_task(name="analytics.purge_stale_events_task")
def purge_stale_events_task(retention_days: int = 730) -> None:
    """
    Hard-delete PlatformEvent rows older than `retention_days` (default 2 years).

    Data retention rationale:
      - Raw events are high-cardinality and grow without bound.
      - Aggregated data (DailyMetrics, SessionAnalytics) is kept forever.
      - 2 years of raw events gives enough signal for most analytics needs.
      - Runs on the 1st of each month at 04:00 UTC.

    Deletes in batches of 10k to avoid lock contention.
    """
    from analytics.models import PlatformEvent

    cutoff    = timezone.now() - __import__("datetime").timedelta(days=retention_days)
    batch_size = 10_000
    total_deleted = 0

    while True:
        ids = list(
            PlatformEvent.objects
            .filter(occurred_at__lt=cutoff)
            .values_list("id", flat=True)[:batch_size]
        )
        if not ids:
            break
        deleted, _ = PlatformEvent.objects.filter(id__in=ids).delete()
        total_deleted += deleted
        logger.info(
            "purge_stale_events_task: deleted batch of %d (total=%d)",
            deleted, total_deleted,
        )

    logger.info(
        "purge_stale_events_task: completed — %d events purged (cutoff=%s).",
        total_deleted, cutoff.date(),
    )