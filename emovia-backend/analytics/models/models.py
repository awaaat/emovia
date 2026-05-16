"""
analytics/models/models.py

Platform analytics persistence layer.

Architecture
------------
Analytics are written asynchronously (Celery tasks) so they never block
the request/response cycle. The models here are append-only — rows are
never updated after creation (except aggregates on PeerAnalytics /
ClientAnalytics which are denormalised counters).

Models
------
  PlatformEvent     — raw event stream; one row per discrete platform action.
  SessionAnalytics  — per-session derived metrics (written on room close).
  PeerAnalytics     — rolling aggregate stats per peer (updated on session end).
  ClientAnalytics   — rolling aggregate stats per client.
  DailyMetrics      — platform-wide daily rollup (written by Celery Beat at midnight).
  TopicTrend        — rolling count of topics requested per day.

Design principles
-----------------
  - Never expose raw analytics to end users. API is admin/staff-only.
  - UUIDs as PKs — no sequential ID enumeration.
  - All timestamps are UTC.
  - Heavy aggregation queries run offline (Celery Beat), never inline.
  - Foreign keys use SET_NULL so analytics survive user deletion.
"""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Event type registry
# ---------------------------------------------------------------------------

class EventType(models.TextChoices):
    # Auth
    USER_REGISTERED         = "user_registered",         _("User registered")
    USER_LOGIN              = "user_login",               _("User logged in")
    USER_LOGOUT             = "user_logout",              _("User logged out")
    EMAIL_VERIFIED          = "email_verified",           _("Email verified")
    PASSWORD_RESET          = "password_reset",           _("Password reset")
    ACCOUNT_DELETED         = "account_deleted",          _("Account deleted")

    # Matching
    MATCH_REQUESTED         = "match_requested",          _("Match requested")
    MATCH_FOUND             = "match_found",              _("Match found")
    MATCH_ACCEPTED          = "match_accepted",           _("Match accepted")
    MATCH_DECLINED          = "match_declined",           _("Match declined")
    MATCH_EXPIRED           = "match_expired",            _("Match expired")
    MATCH_QUEUED            = "match_queued",             _("Client queued")

    # Sessions
    SESSION_STARTED         = "session_started",         _("Session started")
    SESSION_COMPLETED       = "session_completed",       _("Session completed")
    SESSION_CANCELLED       = "session_cancelled",       _("Session cancelled")
    SESSION_REPORTED        = "session_reported",        _("Session reported")

    # Messaging
    MESSAGE_SENT            = "message_sent",            _("Message sent")
    MEDIA_UPLOADED          = "media_uploaded",          _("Media uploaded")
    CALL_INITIATED          = "call_initiated",          _("Call initiated")
    CALL_ANSWERED           = "call_answered",           _("Call answered")
    CALL_MISSED             = "call_missed",             _("Call missed")
    CALL_ENDED              = "call_ended",              _("Call ended")

    # Peer pipeline
    PEER_APPLIED            = "peer_applied",            _("Peer applied")
    PEER_ACTIVATED          = "peer_activated",          _("Peer activated")
    PEER_SUSPENDED          = "peer_suspended",          _("Peer suspended")
    PEER_AVAILABILITY_ON    = "peer_availability_on",   _("Peer went available")
    PEER_AVAILABILITY_OFF   = "peer_availability_off",  _("Peer went unavailable")

    # Feedback
    FEEDBACK_SUBMITTED      = "feedback_submitted",      _("Feedback submitted")

    # Notifications
    NOTIFICATION_SENT       = "notification_sent",       _("Notification sent")
    NOTIFICATION_READ       = "notification_read",       _("Notification read")


# ---------------------------------------------------------------------------
# Raw event stream
# ---------------------------------------------------------------------------

class PlatformEvent(models.Model):
    """
    Immutable event log.  One row per discrete platform action.

    Used for:
      - Funnel analysis (registration → verification → match → session)
      - Retention analysis (login frequency, return rates)
      - Anomaly detection (spike in match failures, etc.)
      - A/B testing instrumentation (future)

    metadata JSONField carries event-specific context:
      {
        "session_id":  "uuid",
        "topic":       "anxiety",
        "duration_s":  300,
        "confidence":  0.87,
        "channel":     "email" | "push" | "in_app",
        ...
      }

    actor is SET_NULL on user deletion — the event row is preserved for
    aggregate accuracy; individual identity is gone.
    """

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(
        max_length=40,
        choices=EventType.choices,
        db_index=True,
    )
    actor      = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "platform_events",
        help_text    = _("User who triggered the event. Null for system events."),
    )
    actor_role = models.CharField(max_length=10, blank=True, db_index=True)

    # Optional second participant (e.g. peer in a session event)
    related_user = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "related_platform_events",
    )

    metadata   = models.JSONField(default=dict, blank=True)
    session_id = models.UUIDField(null=True, blank=True, db_index=True)

    # Request metadata (for geo/device analytics)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)

    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name        = _("platform event")
        verbose_name_plural = _("platform events")
        ordering            = ["-occurred_at"]
        indexes = [
            models.Index(fields=["event_type", "occurred_at"]),
            models.Index(fields=["actor",      "occurred_at"]),
            models.Index(fields=["actor_role", "occurred_at"]),
            models.Index(fields=["session_id"]),
        ]

    def __str__(self) -> str:
        return f"[{self.event_type}] actor={self.actor_id} @ {self.occurred_at:%Y-%m-%d %H:%M}"


# ---------------------------------------------------------------------------
# Per-session derived metrics
# ---------------------------------------------------------------------------

class SessionAnalytics(models.Model):
    """
    Derived metrics for a single MatchSession, written on room close.

    One row per session — written exactly once by the Celery task
    triggered from RoomCloseView. If the room closes without a session
    (e.g. direct room creation in tests), session_id may be null.
    """

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_id = models.UUIDField(unique=True, db_index=True)

    client     = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "session_analytics_as_client",
    )
    peer       = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "session_analytics_as_peer",
    )

    topic      = models.CharField(max_length=100, blank=True, db_index=True)
    match_type = models.CharField(max_length=20, blank=True)

    # Timing
    match_accepted_at   = models.DateTimeField(null=True, blank=True)
    session_started_at  = models.DateTimeField(null=True, blank=True)
    session_ended_at    = models.DateTimeField(null=True, blank=True)

    # Quality
    duration_seconds      = models.PositiveIntegerField(default=0)
    message_count         = models.PositiveIntegerField(default=0)
    media_count           = models.PositiveIntegerField(default=0)
    call_count            = models.PositiveIntegerField(default=0)
    call_duration_seconds = models.PositiveIntegerField(default=0)

    # Matching quality
    match_confidence      = models.FloatField(default=0.0)
    time_to_match_seconds = models.PositiveIntegerField(default=0)

    # Outcome
    client_rating  = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    peer_rating    = models.DecimalField(max_digits=2, decimal_places=1, null=True, blank=True)
    was_reported   = models.BooleanField(default=False)
    ended_by       = models.CharField(
        max_length=10, blank=True,
        help_text=_("client | peer | system | timeout"),
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = _("session analytics")
        verbose_name_plural = _("session analytics")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["topic",    "created_at"]),
            models.Index(fields=["client",   "created_at"]),
            models.Index(fields=["peer",     "created_at"]),
            models.Index(fields=["match_type", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"SessionAnalytics({self.session_id}) {self.duration_seconds}s"

    @property
    def duration_minutes(self) -> int:
        return self.duration_seconds // 60


# ---------------------------------------------------------------------------
# Peer rolling aggregates
# ---------------------------------------------------------------------------

class PeerAnalytics(models.Model):
    """
    Rolling aggregate stats for a single peer.

    Updated (not inserted) on every session completion.
    One row per peer — get_or_create pattern.

    These are DERIVED from SessionAnalytics. If they ever diverge,
    the Celery task `recompute_peer_analytics` can rebuild from source.
    """

    id   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    peer = models.OneToOneField(
        User,
        on_delete    = models.CASCADE,
        related_name = "peer_analytics",
    )

    total_sessions       = models.PositiveIntegerField(default=0)
    total_duration_hours = models.FloatField(default=0.0)
    total_messages_sent  = models.PositiveIntegerField(default=0)
    total_calls          = models.PositiveIntegerField(default=0)

    average_session_duration_minutes = models.FloatField(default=0.0)
    average_rating                   = models.FloatField(default=0.0)
    total_ratings                    = models.PositiveIntegerField(default=0)

    # Funnel conversion rates (0.0 – 1.0)
    acceptance_rate  = models.FloatField(
        default=0.0,
        help_text=_("Fraction of match requests accepted (vs declined / expired)."),
    )
    completion_rate  = models.FloatField(
        default=0.0,
        help_text=_("Fraction of accepted sessions that completed (vs cancelled)."),
    )

    # Activity windows
    sessions_last_7_days  = models.PositiveIntegerField(default=0)
    sessions_last_30_days = models.PositiveIntegerField(default=0)
    last_session_at       = models.DateTimeField(null=True, blank=True)
    first_session_at      = models.DateTimeField(null=True, blank=True)

    # Topics specialisation (pipe-separated sorted list of top 5 topics)
    top_topics = models.CharField(max_length=300, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("peer analytics")
        verbose_name_plural = _("peer analytics")

    def __str__(self) -> str:
        return f"PeerAnalytics({self.peer_id}) {self.total_sessions} sessions"


# ---------------------------------------------------------------------------
# Client rolling aggregates
# ---------------------------------------------------------------------------

class ClientAnalytics(models.Model):
    """
    Rolling aggregate stats per client.
    One row per client — updated on every session completion.
    """

    id     = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.OneToOneField(
        User,
        on_delete    = models.CASCADE,
        related_name = "client_analytics",
    )

    total_sessions        = models.PositiveIntegerField(default=0)
    total_duration_hours  = models.FloatField(default=0.0)
    total_messages_sent   = models.PositiveIntegerField(default=0)

    average_session_duration_minutes = models.FloatField(default=0.0)
    average_rating_given             = models.FloatField(default=0.0)

    sessions_last_7_days  = models.PositiveIntegerField(default=0)
    sessions_last_30_days = models.PositiveIntegerField(default=0)
    last_session_at       = models.DateTimeField(null=True, blank=True)
    first_session_at      = models.DateTimeField(null=True, blank=True)

    # Top topics this client has discussed (pipe-separated)
    top_topics = models.CharField(max_length=300, blank=True)

    # Retention signal
    days_since_last_session = models.PositiveIntegerField(
        default=0,
        help_text=_("Recomputed daily by Celery Beat."),
    )
    is_at_risk_of_churning = models.BooleanField(
        default=False,
        help_text=_("True if days_since_last_session > 14 and total_sessions >= 2."),
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("client analytics")
        verbose_name_plural = _("client analytics")

    def __str__(self) -> str:
        return f"ClientAnalytics({self.client_id}) {self.total_sessions} sessions"


# ---------------------------------------------------------------------------
# Daily platform-wide rollup
# ---------------------------------------------------------------------------

class DailyMetrics(models.Model):
    """
    Platform-wide daily snapshot written by a Celery Beat task at midnight UTC.

    Designed for dashboard charts and trend analysis.
    One row per date — unique constraint enforces idempotency on the nightly task.
    """

    id   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    date = models.DateField(unique=True, db_index=True)

    # Registrations
    new_clients   = models.PositiveIntegerField(default=0)
    new_peers     = models.PositiveIntegerField(default=0)
    verifications = models.PositiveIntegerField(default=0)

    # Matching
    match_requests    = models.PositiveIntegerField(default=0)
    matches_found     = models.PositiveIntegerField(default=0)
    matches_accepted  = models.PositiveIntegerField(default=0)
    matches_declined  = models.PositiveIntegerField(default=0)
    matches_expired   = models.PositiveIntegerField(default=0)
    clients_queued    = models.PositiveIntegerField(default=0)

    # Sessions
    sessions_started   = models.PositiveIntegerField(default=0)
    sessions_completed = models.PositiveIntegerField(default=0)
    sessions_cancelled = models.PositiveIntegerField(default=0)
    total_duration_hours = models.FloatField(default=0.0)
    average_duration_minutes = models.FloatField(default=0.0)

    # Engagement
    total_messages   = models.PositiveIntegerField(default=0)
    total_calls      = models.PositiveIntegerField(default=0)
    media_uploads    = models.PositiveIntegerField(default=0)

    # Quality
    average_client_rating = models.FloatField(default=0.0)
    average_peer_rating   = models.FloatField(default=0.0)
    reports_filed         = models.PositiveIntegerField(default=0)

    # Active users (DAU)
    active_clients = models.PositiveIntegerField(default=0)
    active_peers   = models.PositiveIntegerField(default=0)

    # Peer supply
    peers_available_peak = models.PositiveIntegerField(
        default=0,
        help_text=_("Max simultaneous available peers observed during the day."),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("daily metrics")
        verbose_name_plural = _("daily metrics")
        ordering            = ["-date"]

    def __str__(self) -> str:
        return f"DailyMetrics({self.date})"

    @property
    def match_acceptance_rate(self) -> float:
        if not self.matches_found:
            return 0.0
        return round(self.matches_accepted / self.matches_found, 3)

    @property
    def session_completion_rate(self) -> float:
        if not self.sessions_started:
            return 0.0
        return round(self.sessions_completed / self.sessions_started, 3)


# ---------------------------------------------------------------------------
# Topic trends
# ---------------------------------------------------------------------------

class TopicTrend(models.Model):
    """
    Daily count of how many times each topic was requested.

    Powers the "trending topics" dashboard panel and helps ops
    anticipate peer supply needs per topic area.
    """

    id    = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    date  = models.DateField(db_index=True)
    topic = models.CharField(max_length=100, db_index=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name        = _("topic trend")
        verbose_name_plural = _("topic trends")
        unique_together     = [("date", "topic")]
        ordering            = ["-date", "-count"]
        indexes = [
            models.Index(fields=["date", "topic"]),
            models.Index(fields=["topic", "date"]),
        ]

    def __str__(self) -> str:
        return f"TopicTrend({self.date}, {self.topic}={self.count})"