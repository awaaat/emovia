"""
analytics/views/views.py

Analytics REST API — admin/staff-only endpoints.

Security
--------
ALL endpoints require IsAdminUser. Raw analytics data (event streams,
individual session stats, email addresses) must NEVER be exposed to
end users. The frontend dashboard is a staff-only tool.

Endpoints
---------
  Platform overview
    GET  /api/analytics/summary/             — platform health summary
    GET  /api/analytics/daily/              — time-series daily metrics
    GET  /api/analytics/funnels/peer/       — peer activation funnel
    GET  /api/analytics/funnels/client/     — client activation funnel
    GET  /api/analytics/topics/             — topic trend rankings
    GET  /api/analytics/match-quality/      — matching engine quality stats
    GET  /api/analytics/retention/          — client retention cohort table

  Raw data (paginated, filterable)
    GET  /api/analytics/events/             — raw PlatformEvent stream
    GET  /api/analytics/sessions/           — SessionAnalytics rows
    GET  /api/analytics/peers/              — PeerAnalytics rows
    GET  /api/analytics/clients/            — ClientAnalytics rows

  Individual lookups
    GET  /api/analytics/peers/<user_id>/    — single peer analytics
    GET  /api/analytics/clients/<user_id>/  — single client analytics

  Admin actions (POST)
    POST /api/analytics/peers/<user_id>/recompute/   — trigger recompute
    POST /api/analytics/clients/<user_id>/recompute/ — trigger recompute

Pagination
----------
  Events and sessions use CursorPagination (append-only streams).
  Peer/client analytics use PageNumberPagination (stable result sets).
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from rest_framework import status
from rest_framework.pagination import CursorPagination, PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsAdminUser
from analytics.serializers import (
    PlatformEventSerializer,
    SessionAnalyticsSerializer,
    PeerAnalyticsSerializer,
    ClientAnalyticsSerializer,
    DailyMetricsSerializer,
    TopicTrendSerializer,
    DateRangeParamsSerializer,
    PeriodParamsSerializer,
    EventFilterParamsSerializer,
)
from analytics.services.query_service import (
    get_platform_summary,
    get_peer_funnel,
    get_client_funnel,
    get_topic_trends,
    get_daily_metrics_range,
    get_retention_cohort,
    get_match_quality_stats,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination classes
# ---------------------------------------------------------------------------

class EventCursorPagination(CursorPagination):
    page_size              = 100
    page_size_query_param  = "page_size"
    max_page_size          = 500
    ordering               = "-occurred_at"


class AnalyticsPagePagination(PageNumberPagination):
    page_size              = 50
    page_size_query_param  = "page_size"
    max_page_size          = 200


class SessionAnalyticsCursorPagination(CursorPagination):
    page_size              = 50
    page_size_query_param  = "page_size"
    max_page_size          = 200
    ordering               = "-created_at"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_date_range(days: int = 30) -> tuple[date, date]:
    end   = date.today()
    start = end - timedelta(days=days)
    return start, end


# ---------------------------------------------------------------------------
# Platform overview views
# ---------------------------------------------------------------------------

class PlatformSummaryView(APIView):
    """
    GET /api/analytics/summary/?days=30

    High-level platform health snapshot with period-over-period deltas.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = PeriodParamsSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        days = params.validated_data["days"]

        summary = get_platform_summary(days=days)
        if not summary:
            return Response(
                {"error": True, "code": "unavailable", "detail": "Analytics data unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(summary, status=status.HTTP_200_OK)


class DailyMetricsView(APIView):
    """
    GET /api/analytics/daily/?start_date=2025-01-01&end_date=2025-01-31

    Time-series daily metrics for chart rendering.
    Returns an array of daily snapshots ordered by date ascending.
    Max range: 365 days.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = DateRangeParamsSerializer(data=request.query_params)

        # Allow fallback to last 30 days if no params provided
        if not request.query_params.get("start_date"):
            start, end = _default_date_range(30)
        else:
            params.is_valid(raise_exception=True)
            start = params.validated_data["start_date"]
            end   = params.validated_data["end_date"]

        data = get_daily_metrics_range(start, end)
        return Response(
            {"start_date": start.isoformat(), "end_date": end.isoformat(), "results": data},
            status=status.HTTP_200_OK,
        )


class PeerFunnelView(APIView):
    """
    GET /api/analytics/funnels/peer/?days=30

    Peer conversion funnel: applied → screening → training → active.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = PeriodParamsSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(
            get_peer_funnel(days=params.validated_data["days"]),
            status=status.HTTP_200_OK,
        )


class ClientFunnelView(APIView):
    """
    GET /api/analytics/funnels/client/?days=30

    Client activation funnel: registered → verified → first session → returning.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = PeriodParamsSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        return Response(
            get_client_funnel(days=params.validated_data["days"]),
            status=status.HTTP_200_OK,
        )


class TopicTrendsView(APIView):
    """
    GET /api/analytics/topics/?days=14&limit=20

    Top topics by request frequency with week-over-week trend %.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = PeriodParamsSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)

        limit = min(int(request.query_params.get("limit", 20)), 50)
        data  = get_topic_trends(days=params.validated_data["days"], limit=limit)
        return Response({"results": data}, status=status.HTTP_200_OK)


class MatchQualityView(APIView):
    """
    GET /api/analytics/match-quality/?days=30

    Matching engine quality analysis: confidence distribution, ratings
    by confidence bucket, time-to-match, topic breakdowns.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        params = PeriodParamsSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        data = get_match_quality_stats(days=params.validated_data["days"])
        return Response(data, status=status.HTTP_200_OK)


class RetentionCohortView(APIView):
    """
    GET /api/analytics/retention/?months=6

    Client retention cohort table.
    Returns cohort rows; each row is {cohort, cohort_size, month_0...month_N}.
    Suitable for rendering a cohort heatmap on the dashboard.
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        months = min(int(request.query_params.get("months", 6)), 12)
        data   = get_retention_cohort(months=months)
        return Response({"months": months, "cohorts": data}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Raw data views
# ---------------------------------------------------------------------------

class EventStreamView(APIView):
    """
    GET /api/analytics/events/

    Paginated raw PlatformEvent stream.

    Query params:
      event_type  — filter by EventType value
      actor_role  — "client" | "peer" | "admin"
      start_date  — ISO date lower bound on occurred_at
      end_date    — ISO date upper bound on occurred_at
      session_id  — filter to events for a specific session
      page_size   — default 100, max 500
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        from analytics.models import PlatformEvent

        filter_params = EventFilterParamsSerializer(data=request.query_params)
        filter_params.is_valid(raise_exception=True)
        fp = filter_params.validated_data

        qs = PlatformEvent.objects.select_related("actor", "related_user").order_by(
            "-occurred_at"
        )

        if fp.get("event_type"):
            qs = qs.filter(event_type=fp["event_type"])
        if fp.get("actor_role"):
            qs = qs.filter(actor_role=fp["actor_role"])
        if fp.get("start_date"):
            qs = qs.filter(occurred_at__date__gte=fp["start_date"])
        if fp.get("end_date"):
            qs = qs.filter(occurred_at__date__lte=fp["end_date"])
        if fp.get("session_id"):
            qs = qs.filter(session_id=fp["session_id"])

        paginator = EventCursorPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = PlatformEventSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = PlatformEventSerializer(qs[:500], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class SessionAnalyticsListView(APIView):
    """
    GET /api/analytics/sessions/

    Paginated SessionAnalytics.

    Query params:
      topic       — exact topic filter
      match_type  — "standard" | "vent" | "crisis"
      start_date  — session_started_at lower bound
      end_date    — session_started_at upper bound
      was_reported — "true" | "false"
      min_duration — minimum duration_seconds
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        from analytics.models import SessionAnalytics

        qs = SessionAnalytics.objects.select_related(
            "client", "peer"
        ).order_by("-created_at")

        topic = request.query_params.get("topic")
        if topic:
            qs = qs.filter(topic=topic.strip().lower())

        match_type = request.query_params.get("match_type")
        if match_type:
            qs = qs.filter(match_type=match_type)

        start_date = request.query_params.get("start_date")
        if start_date:
            qs = qs.filter(session_started_at__date__gte=start_date)

        end_date = request.query_params.get("end_date")
        if end_date:
            qs = qs.filter(session_started_at__date__lte=end_date)

        reported = request.query_params.get("was_reported")
        if reported is not None:
            qs = qs.filter(was_reported=reported.lower() == "true")

        min_dur = request.query_params.get("min_duration")
        if min_dur:
            try:
                qs = qs.filter(duration_seconds__gte=int(min_dur))
            except ValueError:
                pass

        paginator = SessionAnalyticsCursorPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = SessionAnalyticsSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = SessionAnalyticsSerializer(qs[:200], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class PeerAnalyticsListView(APIView):
    """
    GET /api/analytics/peers/

    Paginated PeerAnalytics sorted by total_sessions descending.

    Query params:
      min_sessions — integer lower bound on total_sessions
      min_rating   — float lower bound on average_rating
      available    — "true" filters to currently available peers
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        from analytics.models import PeerAnalytics

        qs = PeerAnalytics.objects.select_related("peer").order_by("-total_sessions")

        min_sessions = request.query_params.get("min_sessions")
        if min_sessions:
            try:
                qs = qs.filter(total_sessions__gte=int(min_sessions))
            except ValueError:
                pass

        min_rating = request.query_params.get("min_rating")
        if min_rating:
            try:
                qs = qs.filter(average_rating__gte=float(min_rating))
            except ValueError:
                pass

        if request.query_params.get("available") == "true":
            qs = qs.filter(peer__peer_profile__is_available_now=True)

        paginator = AnalyticsPagePagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = PeerAnalyticsSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = PeerAnalyticsSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ClientAnalyticsListView(APIView):
    """
    GET /api/analytics/clients/

    Paginated ClientAnalytics.

    Query params:
      at_risk       — "true" filters to clients at risk of churning
      min_sessions  — integer lower bound
      active_days   — "7" or "30" — clients active within N days
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        from analytics.models import ClientAnalytics

        qs = ClientAnalytics.objects.select_related("client").order_by("-total_sessions")

        if request.query_params.get("at_risk") == "true":
            qs = qs.filter(is_at_risk_of_churning=True)

        min_sessions = request.query_params.get("min_sessions")
        if min_sessions:
            try:
                qs = qs.filter(total_sessions__gte=int(min_sessions))
            except ValueError:
                pass

        active_days = request.query_params.get("active_days")
        if active_days in ("7", "30"):
            field = f"sessions_last_{active_days}_days"
            qs = qs.filter(**{f"{field}__gt": 0})

        paginator = AnalyticsPagePagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = ClientAnalyticsSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = ClientAnalyticsSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Individual user analytics lookups
# ---------------------------------------------------------------------------

class PeerAnalyticsDetailView(APIView):
    """
    GET  /api/analytics/peers/<user_id>/
    POST /api/analytics/peers/<user_id>/recompute/
    """
    permission_classes = [IsAdminUser]

    def _get_peer_analytics(self, user_id: str):
        from analytics.models import PeerAnalytics
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id, role="peer")
        except (User.DoesNotExist, ValueError):
            return None, Response(
                {"error": True, "code": "not_found", "detail": "Peer not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        pa = PeerAnalytics.objects.filter(peer=user).first()
        if pa is None:
            return None, Response(
                {
                    "error":  True,
                    "code":   "not_found",
                    "detail": "No analytics data for this peer yet.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        return pa, None

    def get(self, request: Request, user_id: str) -> Response:
        pa, err = self._get_peer_analytics(user_id)
        if err:
            return err
        return Response(
            PeerAnalyticsSerializer(pa).data, status=status.HTTP_200_OK
        )


class PeerAnalyticsRecomputeView(APIView):
    """POST /api/analytics/peers/<user_id>/recompute/"""
    permission_classes = [IsAdminUser]

    def post(self, request: Request, user_id: str) -> Response:
        from analytics.tasks import recompute_peer_analytics_task
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            User.objects.get(pk=user_id, role="peer")
        except (User.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Peer not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        recompute_peer_analytics_task.delay(str(user_id))
        return Response(
            {"detail": "Recompute task queued.", "user_id": str(user_id)},
            status=status.HTTP_202_ACCEPTED,
        )


class ClientAnalyticsDetailView(APIView):
    """
    GET  /api/analytics/clients/<user_id>/
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request, user_id: str) -> Response:
        from analytics.models import ClientAnalytics
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            user = User.objects.get(pk=user_id, role="client")
        except (User.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Client not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        ca = ClientAnalytics.objects.filter(client=user).first()
        if ca is None:
            return Response(
                {
                    "error":  True,
                    "code":   "not_found",
                    "detail": "No analytics data for this client yet.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            ClientAnalyticsSerializer(ca).data, status=status.HTTP_200_OK
        )


class ClientAnalyticsRecomputeView(APIView):
    """POST /api/analytics/clients/<user_id>/recompute/"""
    permission_classes = [IsAdminUser]

    def post(self, request: Request, user_id: str) -> Response:
        from analytics.tasks import recompute_client_analytics_task
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            User.objects.get(pk=user_id, role="client")
        except (User.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Client not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        recompute_client_analytics_task.delay(str(user_id))
        return Response(
            {"detail": "Recompute task queued.", "user_id": str(user_id)},
            status=status.HTTP_202_ACCEPTED,
        )