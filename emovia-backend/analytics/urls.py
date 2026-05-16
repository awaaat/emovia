"""
analytics/urls.py

URL configuration for the analytics app.

All endpoints require admin/staff permissions (handled in views).
Mounted under /api/analytics/ in the core URL config.
"""

from django.urls import path

from .views import (
    PlatformSummaryView,
    DailyMetricsView,
    PeerFunnelView,
    ClientFunnelView,
    TopicTrendsView,
    MatchQualityView,
    RetentionCohortView,
    EventStreamView,
    SessionAnalyticsListView,
    PeerAnalyticsListView,
    ClientAnalyticsListView,
    PeerAnalyticsDetailView,
    PeerAnalyticsRecomputeView,
    ClientAnalyticsDetailView,
    ClientAnalyticsRecomputeView,
)

app_name = "analytics"

urlpatterns = [
    # Platform overview
    path("summary/", PlatformSummaryView.as_view(), name="platform-summary"),
    path("daily/", DailyMetricsView.as_view(), name="daily-metrics"),
    path("funnels/peer/", PeerFunnelView.as_view(), name="peer-funnel"),
    path("funnels/client/", ClientFunnelView.as_view(), name="client-funnel"),
    path("topics/", TopicTrendsView.as_view(), name="topic-trends"),
    path("match-quality/", MatchQualityView.as_view(), name="match-quality"),
    path("retention/", RetentionCohortView.as_view(), name="retention-cohort"),

    # Raw data streams (paginated)
    path("events/", EventStreamView.as_view(), name="event-stream"),
    path("sessions/", SessionAnalyticsListView.as_view(), name="session-analytics-list"),
    path("peers/", PeerAnalyticsListView.as_view(), name="peer-analytics-list"),
    path("clients/", ClientAnalyticsListView.as_view(), name="client-analytics-list"),

    # Individual user analytics
    path("peers/<uuid:user_id>/", PeerAnalyticsDetailView.as_view(), name="peer-analytics-detail"),
    path("peers/<uuid:user_id>/recompute/", PeerAnalyticsRecomputeView.as_view(), name="peer-analytics-recompute"),
    path("clients/<uuid:user_id>/", ClientAnalyticsDetailView.as_view(), name="client-analytics-detail"),
    path("clients/<uuid:user_id>/recompute/", ClientAnalyticsRecomputeView.as_view(), name="client-analytics-recompute"),
]