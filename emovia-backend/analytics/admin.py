"""
analytics/admin.py

Django admin configuration for the analytics app.

All models are read-only in admin (view only, no add/change/delete).
This prevents accidental modification of immutable event streams and
aggregate tables that should only be updated via Celery tasks.
"""

from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from analytics.models import (
    PlatformEvent,
    SessionAnalytics,
    PeerAnalytics,
    ClientAnalytics,
    DailyMetrics,
    TopicTrend,
)


# ---------------------------------------------------------------------------
# Base admin class (read-only)
# ---------------------------------------------------------------------------

class ReadOnlyAdmin(admin.ModelAdmin):
    """Admin class that disables add, change, and delete permissions."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return True


# ---------------------------------------------------------------------------
# PlatformEvent Admin
# ---------------------------------------------------------------------------

@admin.register(PlatformEvent)
class PlatformEventAdmin(ReadOnlyAdmin):
    list_display = [
        'id', 'event_type', 'actor_email', 'actor_role',
        'session_id', 'occurred_at'
    ]
    list_filter = ['event_type', 'actor_role', 'occurred_at']
    search_fields = [
        'event_type', 'actor__email', 'actor__first_name',
        'actor__last_name', 'session_id', 'ip_address'
    ]
    readonly_fields = [
        'id', 'event_type', 'actor', 'actor_role', 'related_user',
        'metadata', 'session_id', 'ip_address', 'user_agent', 'occurred_at'
    ]
    date_hierarchy = 'occurred_at'
    list_select_related = ['actor']

    def actor_email(self, obj: PlatformEvent) -> str:
        return obj.actor.email if obj.actor else '—'
    actor_email.short_description = _('Actor email')
    actor_email.admin_order_field = 'actor__email'


# ---------------------------------------------------------------------------
# SessionAnalytics Admin
# ---------------------------------------------------------------------------

@admin.register(SessionAnalytics)
class SessionAnalyticsAdmin(ReadOnlyAdmin):
    list_display = [
        'session_id', 'topic', 'match_type', 'client_email',
        'peer_email', 'duration_seconds', 'client_rating',
        'was_reported', 'created_at'
    ]
    list_filter = ['topic', 'match_type', 'was_reported', 'created_at']
    search_fields = [
        'session_id', 'topic', 'client__email', 'peer__email'
    ]
    readonly_fields = [
        field.name for field in SessionAnalytics._meta.fields
    ]
    date_hierarchy = 'created_at'
    list_select_related = ['client', 'peer']

    def client_email(self, obj: SessionAnalytics) -> str:
        return obj.client.email if obj.client else '—'
    client_email.short_description = _('Client')
    client_email.admin_order_field = 'client__email'

    def peer_email(self, obj: SessionAnalytics) -> str:
        return obj.peer.email if obj.peer else '—'
    peer_email.short_description = _('Peer')
    peer_email.admin_order_field = 'peer__email'


# ---------------------------------------------------------------------------
# PeerAnalytics Admin
# ---------------------------------------------------------------------------

@admin.register(PeerAnalytics)
class PeerAnalyticsAdmin(ReadOnlyAdmin):
    list_display = [
        'peer_email', 'total_sessions', 'average_rating',
        'acceptance_rate', 'completion_rate', 'sessions_last_30_days',
        'last_session_at', 'updated_at'
    ]
    list_filter = ['updated_at']
    search_fields = ['peer__email', 'peer__first_name', 'peer__last_name']
    readonly_fields = [
        field.name for field in PeerAnalytics._meta.fields
    ]
    list_select_related = ['peer']

    def peer_email(self, obj: PeerAnalytics) -> str:
        return obj.peer.email if obj.peer else '—'
    peer_email.short_description = _('Peer')
    peer_email.admin_order_field = 'peer__email'


# ---------------------------------------------------------------------------
# ClientAnalytics Admin
# ---------------------------------------------------------------------------

@admin.register(ClientAnalytics)
class ClientAnalyticsAdmin(ReadOnlyAdmin):
    list_display = [
        'client_email', 'total_sessions', 'average_rating_given',
        'sessions_last_30_days', 'days_since_last_session',
        'is_at_risk_of_churning', 'updated_at'
    ]
    list_filter = ['is_at_risk_of_churning', 'updated_at']
    search_fields = ['client__email', 'client__first_name', 'client__last_name']
    readonly_fields = [
        field.name for field in ClientAnalytics._meta.fields
    ]
    list_select_related = ['client']

    def client_email(self, obj: ClientAnalytics) -> str:
        return obj.client.email if obj.client else '—'
    client_email.short_description = _('Client')
    client_email.admin_order_field = 'client__email'


# ---------------------------------------------------------------------------
# DailyMetrics Admin
# ---------------------------------------------------------------------------

@admin.register(DailyMetrics)
class DailyMetricsAdmin(ReadOnlyAdmin):
    list_display = [
        'date', 'new_clients', 'new_peers', 'match_requests',
        'sessions_completed', 'active_clients', 'active_peers'
    ]
    list_filter = ['date']
    search_fields = ['date']
    readonly_fields = [
        field.name for field in DailyMetrics._meta.fields
    ]
    date_hierarchy = 'date'


# ---------------------------------------------------------------------------
# TopicTrend Admin
# ---------------------------------------------------------------------------

@admin.register(TopicTrend)
class TopicTrendAdmin(ReadOnlyAdmin):
    list_display = ['date', 'topic', 'count']
    list_filter = ['date', 'topic']
    search_fields = ['topic']
    readonly_fields = ['date', 'topic', 'count']
    date_hierarchy = 'date'