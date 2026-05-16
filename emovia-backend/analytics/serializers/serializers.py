"""
analytics/serializers/serializers.py

Read-only serializers for the analytics app.

All serializers are strictly read-only — analytics data is never mutated
via the API. Writes go through the service layer only.

Serializer inventory
--------------------
  PlatformEventSerializer       — raw event stream rows
  SessionAnalyticsSerializer    — per-session metrics
  PeerAnalyticsSerializer       — rolling peer aggregates
  ClientAnalyticsSerializer     — rolling client aggregates
  DailyMetricsSerializer        — daily platform rollup
  TopicTrendSerializer          — daily topic counts

  Platform summary / funnel serializers (for query service responses):
  PlatformSummarySerializer
  PeerFunnelSerializer
  ClientFunnelSerializer
  TopicTrendSummarySerializer
  MatchQualitySerializer
  DailyMetricsRangeSerializer
  RetentionCohortSerializer

  Query parameter serializers (request validation):
  DateRangeParamsSerializer
  PeriodParamsSerializer
"""
from __future__ import annotations

from rest_framework import serializers

from analytics.models import (
    PlatformEvent,
    SessionAnalytics,
    PeerAnalytics,
    ClientAnalytics,
    DailyMetrics,
    TopicTrend,
    EventType,
)


# ---------------------------------------------------------------------------
# Model serializers
# ---------------------------------------------------------------------------

class PlatformEventSerializer(serializers.ModelSerializer):
    actor_id    = serializers.UUIDField(source="actor.id",    read_only=True, allow_null=True)
    actor_email = serializers.EmailField(source="actor.email", read_only=True, allow_null=True)

    related_user_id    = serializers.UUIDField(
        source="related_user.id",    read_only=True, allow_null=True
    )
    related_user_email = serializers.EmailField(
        source="related_user.email", read_only=True, allow_null=True
    )

    class Meta:
        model  = PlatformEvent
        fields = [
            "id",
            "event_type",
            "actor_id",
            "actor_email",
            "actor_role",
            "related_user_id",
            "related_user_email",
            "metadata",
            "session_id",
            "ip_address",
            "user_agent",
            "occurred_at",
        ]
        read_only_fields = fields


class SessionAnalyticsSerializer(serializers.ModelSerializer):
    client_id    = serializers.UUIDField(source="client.id",    read_only=True, allow_null=True)
    client_email = serializers.EmailField(source="client.email", read_only=True, allow_null=True)
    peer_id      = serializers.UUIDField(source="peer.id",       read_only=True, allow_null=True)
    peer_email   = serializers.EmailField(source="peer.email",   read_only=True, allow_null=True)
    duration_minutes = serializers.IntegerField(read_only=True)

    class Meta:
        model  = SessionAnalytics
        fields = [
            "id",
            "session_id",
            "client_id",
            "client_email",
            "peer_id",
            "peer_email",
            "topic",
            "match_type",
            "match_accepted_at",
            "session_started_at",
            "session_ended_at",
            "duration_seconds",
            "duration_minutes",
            "message_count",
            "media_count",
            "call_count",
            "call_duration_seconds",
            "match_confidence",
            "time_to_match_seconds",
            "client_rating",
            "peer_rating",
            "was_reported",
            "ended_by",
            "created_at",
        ]
        read_only_fields = fields


class PeerAnalyticsSerializer(serializers.ModelSerializer):
    peer_id    = serializers.UUIDField(source="peer.id",    read_only=True)
    peer_email = serializers.EmailField(source="peer.email", read_only=True)
    top_topics_list = serializers.SerializerMethodField()

    class Meta:
        model  = PeerAnalytics
        fields = [
            "id",
            "peer_id",
            "peer_email",
            "total_sessions",
            "total_duration_hours",
            "total_messages_sent",
            "total_calls",
            "average_session_duration_minutes",
            "average_rating",
            "total_ratings",
            "acceptance_rate",
            "completion_rate",
            "sessions_last_7_days",
            "sessions_last_30_days",
            "last_session_at",
            "first_session_at",
            "top_topics_list",
            "updated_at",
        ]
        read_only_fields = fields

    def get_top_topics_list(self, obj: PeerAnalytics) -> list[str]:
        return [t.strip() for t in obj.top_topics.split("|") if t.strip()]


class ClientAnalyticsSerializer(serializers.ModelSerializer):
    client_id    = serializers.UUIDField(source="client.id",    read_only=True)
    client_email = serializers.EmailField(source="client.email", read_only=True)
    top_topics_list = serializers.SerializerMethodField()

    class Meta:
        model  = ClientAnalytics
        fields = [
            "id",
            "client_id",
            "client_email",
            "total_sessions",
            "total_duration_hours",
            "total_messages_sent",
            "average_session_duration_minutes",
            "average_rating_given",
            "sessions_last_7_days",
            "sessions_last_30_days",
            "last_session_at",
            "first_session_at",
            "top_topics_list",
            "days_since_last_session",
            "is_at_risk_of_churning",
            "updated_at",
        ]
        read_only_fields = fields

    def get_top_topics_list(self, obj: ClientAnalytics) -> list[str]:
        return [t.strip() for t in obj.top_topics.split("|") if t.strip()]


class DailyMetricsSerializer(serializers.ModelSerializer):
    match_acceptance_rate  = serializers.FloatField(read_only=True)
    session_completion_rate = serializers.FloatField(read_only=True)

    class Meta:
        model  = DailyMetrics
        fields = [
            "id",
            "date",
            "new_clients",
            "new_peers",
            "verifications",
            "match_requests",
            "matches_found",
            "matches_accepted",
            "matches_declined",
            "matches_expired",
            "clients_queued",
            "sessions_started",
            "sessions_completed",
            "sessions_cancelled",
            "total_duration_hours",
            "average_duration_minutes",
            "total_messages",
            "total_calls",
            "media_uploads",
            "average_client_rating",
            "average_peer_rating",
            "reports_filed",
            "active_clients",
            "active_peers",
            "peers_available_peak",
            "match_acceptance_rate",
            "session_completion_rate",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class TopicTrendSerializer(serializers.ModelSerializer):
    class Meta:
        model  = TopicTrend
        fields = ["id", "date", "topic", "count"]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Query response serializers (validate service-layer dict outputs)
# ---------------------------------------------------------------------------

class DeltaSerializer(serializers.Serializer):
    new_clients        = serializers.FloatField(allow_null=True)
    sessions_completed = serializers.FloatField(allow_null=True)
    avg_client_rating  = serializers.FloatField(allow_null=True)
    match_requests     = serializers.FloatField(allow_null=True)


class PlatformSummarySerializer(serializers.Serializer):
    period_days               = serializers.IntegerField()
    period_start              = serializers.DateField()
    period_end                = serializers.DateField()
    new_clients               = serializers.IntegerField()
    new_peers                 = serializers.IntegerField()
    sessions_completed        = serializers.IntegerField()
    sessions_cancelled        = serializers.IntegerField()
    total_messages            = serializers.IntegerField()
    match_requests            = serializers.IntegerField()
    matches_found             = serializers.IntegerField()
    match_acceptance_rate     = serializers.FloatField()
    avg_client_rating         = serializers.FloatField()
    avg_peer_rating           = serializers.FloatField()
    total_session_hours       = serializers.FloatField()
    reports_filed             = serializers.IntegerField()
    avg_daily_active_clients  = serializers.FloatField()
    avg_daily_active_peers    = serializers.FloatField()
    total_clients             = serializers.IntegerField()
    total_active_peers        = serializers.IntegerField()
    at_risk_of_churning       = serializers.IntegerField()
    delta                     = DeltaSerializer()


class PeerFunnelSerializer(serializers.Serializer):
    period_days          = serializers.IntegerField()
    pipeline_totals      = serializers.DictField(child=serializers.IntegerField())
    period_applications  = serializers.IntegerField()
    period_activations   = serializers.IntegerField()
    activation_rate      = serializers.FloatField()


class ClientFunnelSerializer(serializers.Serializer):
    period_days       = serializers.IntegerField()
    registrations     = serializers.IntegerField()
    verifications     = serializers.IntegerField()
    first_sessions    = serializers.IntegerField()
    returning_clients = serializers.IntegerField()
    verify_rate       = serializers.FloatField()
    activation_rate   = serializers.FloatField()


class TopicTrendSummarySerializer(serializers.Serializer):
    topic     = serializers.CharField()
    count     = serializers.IntegerField()
    daily_avg = serializers.FloatField()
    trend_pct = serializers.FloatField(allow_null=True)


class TopicBreakdownSerializer(serializers.Serializer):
    topic      = serializers.CharField()
    count      = serializers.IntegerField()
    avg_rating = serializers.FloatField()


class MatchQualitySerializer(serializers.Serializer):
    period_days               = serializers.IntegerField()
    total_sessions            = serializers.IntegerField()
    avg_match_confidence      = serializers.FloatField()
    avg_time_to_match_s       = serializers.FloatField()
    avg_session_duration_s    = serializers.FloatField()
    avg_client_rating         = serializers.FloatField()
    report_rate               = serializers.FloatField()
    confidence_buckets        = serializers.DictField(child=serializers.IntegerField())
    high_confidence_rating    = serializers.FloatField()
    low_confidence_rating     = serializers.FloatField()
    top_topics                = TopicBreakdownSerializer(many=True)


class RetentionCohortSerializer(serializers.Serializer):
    """
    Variable-key serializer for cohort rows.
    Validated as a plain dict since month_N keys are dynamic.
    """
    cohort      = serializers.CharField()
    cohort_size = serializers.IntegerField()


# ---------------------------------------------------------------------------
# Request parameter serializers (query string validation)
# ---------------------------------------------------------------------------

class DateRangeParamsSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=True)
    end_date   = serializers.DateField(required=True)

    def validate(self, attrs: dict) -> dict:
        if attrs["start_date"] > attrs["end_date"]:
            raise serializers.ValidationError(
                "start_date must be on or before end_date."
            )
        delta = (attrs["end_date"] - attrs["start_date"]).days
        if delta > 365:
            raise serializers.ValidationError(
                "Date range cannot exceed 365 days."
            )
        return attrs


class PeriodParamsSerializer(serializers.Serializer):
    ALLOWED_DAYS = (7, 14, 30, 60, 90, 180, 365)

    days = serializers.IntegerField(
        required=False,
        default=30,
        min_value=1,
        max_value=365,
    )

    def validate_days(self, value: int) -> int:
        # Snap to nearest allowed bucket to prevent arbitrary cache-busting
        # (callers can still pass any int in 1-365 range)
        return value


class EventFilterParamsSerializer(serializers.Serializer):
    event_type = serializers.ChoiceField(
        choices=EventType.choices,
        required=False,
    )
    actor_role = serializers.ChoiceField(
        choices=["client", "peer", "admin"],
        required=False,
    )
    start_date = serializers.DateField(required=False)
    end_date   = serializers.DateField(required=False)
    session_id = serializers.UUIDField(required=False)
    page_size  = serializers.IntegerField(default=50, min_value=1, max_value=200)