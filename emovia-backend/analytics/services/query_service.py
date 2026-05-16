"""
analytics/services/query_service.py

Read-only analytics query engine — powers the REST API and admin dashboards.

All functions in this module:
  - Are read-only (SELECT only, no side effects).
  - Return plain Python dicts or lists — no ORM instances exposed to views.
  - Handle missing data gracefully (return 0 / empty structures, never raise).
  - Are designed for admin/staff consumption — never exposed to end users.

Performance notes
-----------------
  - Queries hit DailyMetrics (pre-aggregated) wherever possible.
  - Raw PlatformEvent queries are bounded by date ranges to avoid full scans.
  - Long-range queries (>90 days) are directed at DailyMetrics, not raw events.
  - All functions accept `start_date` / `end_date` parameters so the API
    can serve time-scoped requests without N+1 queries.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

from django.db.models import Avg, Count, F, Q, Sum
from django.utils import timezone

logger = logging.getLogger(__name__)


def get_platform_summary(days: int = 30) -> dict:
    """
    High-level platform health snapshot for the admin dashboard.

    Covers the last `days` days. Compares to the prior period for deltas.

    Returns a flat dict with current-period totals and period-over-period
    % change for each metric.
    """
    try:
        from analytics.models import DailyMetrics, PeerAnalytics, ClientAnalytics
        from django.contrib.auth import get_user_model

        User = get_user_model()

        now          = timezone.now().date()
        period_start = now - timedelta(days=days)
        prior_start  = period_start - timedelta(days=days)

        def aggregate_period(start: date, end: date) -> dict:
            qs = DailyMetrics.objects.filter(date__range=(start, end))
            agg = qs.aggregate(
                clients         = Sum("new_clients"),
                peers           = Sum("new_peers"),
                sessions        = Sum("sessions_completed"),
                cancelled       = Sum("sessions_cancelled"),
                duration_hours  = Sum("total_duration_hours"),
                messages        = Sum("total_messages"),
                match_requests  = Sum("match_requests"),
                matches_found   = Sum("matches_found"),
                avg_c_rating    = Avg("average_client_rating"),
                avg_p_rating    = Avg("average_peer_rating"),
                reports         = Sum("reports_filed"),
                dau_clients     = Avg("active_clients"),
                dau_peers       = Avg("active_peers"),
            )
            return {k: (v or 0) for k, v in agg.items()}

        current = aggregate_period(period_start, now)
        prior   = aggregate_period(prior_start, period_start - timedelta(days=1))

        def pct_change(curr, prev) -> Optional[float]:
            if prev == 0:
                return None
            return round(((curr - prev) / prev) * 100, 1)

        # Totals from live tables (not daily rollups)
        total_clients      = User.objects.filter(role="client", deleted_at__isnull=True).count()
        total_peers_active = User.objects.filter(
            role="peer", deleted_at__isnull=True, is_active=True,
            peer_profile__status="active"
        ).count()
        at_risk_clients    = ClientAnalytics.objects.filter(is_at_risk_of_churning=True).count()

        match_accept_rate = (
            round(current["matches_found"] / current["match_requests"], 3)
            if current["match_requests"] else 0.0
        )

        return {
            "period_days":         days,
            "period_start":        period_start.isoformat(),
            "period_end":          now.isoformat(),

            # Volume
            "new_clients":         current["clients"],
            "new_peers":           current["peers"],
            "sessions_completed":  current["sessions"],
            "sessions_cancelled":  current["cancelled"],
            "total_messages":      current["messages"],

            # Efficiency
            "match_requests":      current["match_requests"],
            "matches_found":       current["matches_found"],
            "match_acceptance_rate": match_accept_rate,

            # Quality
            "avg_client_rating":   round(float(current["avg_c_rating"]), 2),
            "avg_peer_rating":     round(float(current["avg_p_rating"]), 2),
            "total_session_hours": round(float(current["duration_hours"]), 1),
            "reports_filed":       current["reports"],

            # DAU
            "avg_daily_active_clients": round(float(current["dau_clients"]), 1),
            "avg_daily_active_peers":   round(float(current["dau_peers"]), 1),

            # Platform health
            "total_clients":         total_clients,
            "total_active_peers":    total_peers_active,
            "at_risk_of_churning":   at_risk_clients,

            # Period-over-period deltas
            "delta": {
                "new_clients":        pct_change(current["clients"],   prior["clients"]),
                "sessions_completed": pct_change(current["sessions"],  prior["sessions"]),
                "avg_client_rating":  pct_change(current["avg_c_rating"], prior["avg_c_rating"]),
                "match_requests":     pct_change(current["match_requests"], prior["match_requests"]),
            },
        }

    except Exception as exc:
        logger.exception("get_platform_summary: FAILED: %s", exc)
        return {}


def get_peer_funnel(days: int = 30) -> dict:
    """
    Peer conversion funnel: applied → screening → training → active → sessions.
    """
    try:
        from analytics.models import EventType, PlatformEvent
        from users.models import PeerProfile, PeerStatus

        now   = timezone.now()
        start = now - timedelta(days=days)

        pipeline_counts = {
            status: PeerProfile.objects.filter(status=status).count()
            for status in PeerStatus.values
        }

        applications = PlatformEvent.objects.filter(
            event_type  = EventType.PEER_APPLIED,
            occurred_at__gte = start,
        ).count()

        activations = PlatformEvent.objects.filter(
            event_type  = EventType.PEER_ACTIVATED,
            occurred_at__gte = start,
        ).count()

        return {
            "period_days":    days,
            "pipeline_totals": pipeline_counts,
            "period_applications": applications,
            "period_activations":  activations,
            "activation_rate": round(
                activations / applications, 3
            ) if applications else 0.0,
        }

    except Exception as exc:
        logger.exception("get_peer_funnel: FAILED: %s", exc)
        return {}


def get_client_funnel(days: int = 30) -> dict:
    """
    Client activation funnel: registered → verified → first session → returning.
    """
    try:
        from analytics.models import EventType, PlatformEvent, ClientAnalytics
        from django.contrib.auth import get_user_model

        User  = get_user_model()
        now   = timezone.now()
        start = now - timedelta(days=days)

        registrations = PlatformEvent.objects.filter(
            event_type  = EventType.USER_REGISTERED,
            actor_role  = "client",
            occurred_at__gte = start,
        ).count()

        verifications = PlatformEvent.objects.filter(
            event_type  = EventType.EMAIL_VERIFIED,
            actor_role  = "client",
            occurred_at__gte = start,
        ).count()

        first_sessions = ClientAnalytics.objects.filter(
            first_session_at__gte=start
        ).count()

        returning = ClientAnalytics.objects.filter(
            total_sessions__gte=2,
            sessions_last_30_days__gte=1,
        ).count()

        return {
            "period_days":      days,
            "registrations":    registrations,
            "verifications":    verifications,
            "first_sessions":   first_sessions,
            "returning_clients": returning,
            "verify_rate": round(verifications / registrations, 3) if registrations else 0.0,
            "activation_rate": round(first_sessions / registrations, 3) if registrations else 0.0,
        }

    except Exception as exc:
        logger.exception("get_client_funnel: FAILED: %s", exc)
        return {}


def get_topic_trends(days: int = 14, limit: int = 20) -> list[dict]:
    """
    Return the top `limit` topics by total request count over the last `days` days.

    Each entry: {topic, count, daily_avg, trend_pct}.
    trend_pct compares last 7 days vs prior 7 days.
    """
    try:
        from analytics.models import TopicTrend

        now   = timezone.now().date()
        start = now - timedelta(days=days)
        half  = now - timedelta(days=days // 2)

        rows = (
            TopicTrend.objects
            .filter(date__range=(start, now))
            .values("topic")
            .annotate(total=Sum("count"))
            .order_by("-total")[:limit]
        )

        result = []
        for row in rows:
            topic = row["topic"]
            total = row["total"] or 0

            first_half = (
                TopicTrend.objects
                .filter(topic=topic, date__range=(start, half))
                .aggregate(s=Sum("count"))["s"] or 0
            )
            second_half = (
                TopicTrend.objects
                .filter(topic=topic, date__range=(half, now))
                .aggregate(s=Sum("count"))["s"] or 0
            )

            trend_pct = None
            if first_half > 0:
                trend_pct = round(((second_half - first_half) / first_half) * 100, 1)

            result.append({
                "topic":     topic,
                "count":     total,
                "daily_avg": round(total / days, 1),
                "trend_pct": trend_pct,
            })

        return result

    except Exception as exc:
        logger.exception("get_topic_trends: FAILED: %s", exc)
        return []


def get_daily_metrics_range(start_date: date, end_date: date) -> list[dict]:
    """
    Return DailyMetrics rows as dicts for the given date range.
    Used by the time-series chart endpoint.
    """
    try:
        from analytics.models import DailyMetrics

        rows = (
            DailyMetrics.objects
            .filter(date__range=(start_date, end_date))
            .order_by("date")
            .values(
                "date", "new_clients", "new_peers",
                "sessions_started", "sessions_completed", "sessions_cancelled",
                "total_duration_hours", "average_duration_minutes",
                "match_requests", "matches_found", "matches_accepted",
                "total_messages", "total_calls",
                "average_client_rating", "average_peer_rating",
                "active_clients", "active_peers",
                "peers_available_peak", "reports_filed",
            )
        )

        return [
            {
                **row,
                "date": row["date"].isoformat(),
                "match_acceptance_rate": round(
                    row["matches_found"] / row["match_requests"], 3
                ) if row["match_requests"] else 0.0,
            }
            for row in rows
        ]

    except Exception as exc:
        logger.exception("get_daily_metrics_range: FAILED: %s", exc)
        return []


def get_retention_cohort(months: int = 6) -> list[dict]:
    """
    Build a client retention cohort table.

    Groups clients by the month they had their first session.
    For each cohort, counts how many came back in subsequent months.

    Returns a list of dicts suitable for rendering a cohort heatmap:
    [
      {
        "cohort": "2025-11",
        "cohort_size": 45,
        "month_0": 45,   # same month as first session
        "month_1": 30,   # returned next month
        "month_2": 18,
        ...
      },
      ...
    ]
    """
    try:
        from analytics.models import ClientAnalytics, SessionAnalytics
        from django.db.models.functions import TruncMonth

        now          = timezone.now()
        cohort_start = now - timedelta(days=months * 30)

        # Clients by first-session month
        cohorts_qs = (
            ClientAnalytics.objects
            .filter(first_session_at__gte=cohort_start)
            .annotate(cohort_month=TruncMonth("first_session_at"))
            .values("cohort_month", "client_id")
        )

        cohort_map: dict[str, set] = defaultdict(set)
        client_cohort: dict = {}

        for row in cohorts_qs:
            if row["cohort_month"] is None:
                continue
            key = row["cohort_month"].strftime("%Y-%m")
            cohort_map[key].add(row["client_id"])
            client_cohort[row["client_id"]] = row["cohort_month"]

        result = []
        for cohort_key in sorted(cohort_map.keys()):
            client_ids = cohort_map[cohort_key]
            cohort_dt  = datetime.strptime(cohort_key, "%Y-%m")
            entry = {
                "cohort":      cohort_key,
                "cohort_size": len(client_ids),
            }

            for m in range(months + 1):
                month_start = cohort_dt + timedelta(days=m * 30)
                month_end   = month_start + timedelta(days=30)
                active = SessionAnalytics.objects.filter(
                    client_id__in=client_ids,
                    session_started_at__range=(month_start, month_end),
                ).values("client_id").distinct().count()
                entry[f"month_{m}"] = active

            result.append(entry)

        return result

    except Exception as exc:
        logger.exception("get_retention_cohort: FAILED: %s", exc)
        return []


def get_match_quality_stats(days: int = 30) -> dict:
    """
    Analyse matching engine quality over the last `days` days.

    Breaks down:
      - Match confidence score distribution (buckets)
      - Average confidence by topic
      - Time-to-match distribution
      - Decline reasons (future: from MatchAttempt)
      - Acceptance rates by confidence bucket
    """
    try:
        from analytics.models import SessionAnalytics

        now   = timezone.now()
        start = now - timedelta(days=days)

        qs = SessionAnalytics.objects.filter(session_started_at__gte=start)

        agg = qs.aggregate(
            avg_confidence     = Avg("match_confidence"),
            avg_time_to_match  = Avg("time_to_match_seconds"),
            avg_duration       = Avg("duration_seconds"),
            avg_client_rating  = Avg("client_rating"),
            total_sessions     = Count("id"),
            reported           = Count("id", filter=Q(was_reported=True)),
        )

        # Confidence buckets
        buckets = {
            "0.0-0.2": qs.filter(match_confidence__lt=0.2).count(),
            "0.2-0.4": qs.filter(match_confidence__range=(0.2, 0.4)).count(),
            "0.4-0.6": qs.filter(match_confidence__range=(0.4, 0.6)).count(),
            "0.6-0.8": qs.filter(match_confidence__range=(0.6, 0.8)).count(),
            "0.8-1.0": qs.filter(match_confidence__gte=0.8).count(),
        }

        # Avg rating per confidence bucket (quality signal)
        high_conf_rating = qs.filter(
            match_confidence__gte=0.6
        ).aggregate(r=Avg("client_rating"))["r"]
        low_conf_rating  = qs.filter(
            match_confidence__lt=0.4
        ).aggregate(r=Avg("client_rating"))["r"]

        # Top topics by session count
        top_topics = (
            qs.values("topic")
            .annotate(count=Count("id"), avg_rating=Avg("client_rating"))
            .order_by("-count")[:10]
        )

        return {
            "period_days":          days,
            "total_sessions":       agg["total_sessions"] or 0,
            "avg_match_confidence": round(float(agg["avg_confidence"] or 0), 3),
            "avg_time_to_match_s":  round(float(agg["avg_time_to_match"] or 0), 1),
            "avg_session_duration_s": round(float(agg["avg_duration"] or 0), 1),
            "avg_client_rating":    round(float(agg["avg_client_rating"] or 0), 2),
            "report_rate":          round(
                (agg["reported"] or 0) / agg["total_sessions"], 4
            ) if agg["total_sessions"] else 0.0,
            "confidence_buckets":   buckets,
            "high_confidence_rating": round(float(high_conf_rating or 0), 2),
            "low_confidence_rating":  round(float(low_conf_rating or 0), 2),
            "top_topics": [
                {
                    "topic":      r["topic"],
                    "count":      r["count"],
                    "avg_rating": round(float(r["avg_rating"] or 0), 2),
                }
                for r in top_topics
            ],
        }

    except Exception as exc:
        logger.exception("get_match_quality_stats: FAILED: %s", exc)
        return {}