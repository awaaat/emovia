"""
matching/admin.py
"""
from django.contrib import admin
from django.utils import timezone

from .models import MatchAttempt, MatchQueue, MatchSession


@admin.register(MatchSession)
class MatchSessionAdmin(admin.ModelAdmin):
    list_display  = (
        "id", "client_email", "peer_name", "topic", "match_type",
        "status", "match_confidence", "duration_minutes", "created_at",
    )
    list_filter   = ("status", "match_type")
    search_fields = ("client__user__email", "peer__display_name", "topic", "id")
    readonly_fields = (
        "id", "room_id", "match_confidence",
        "accepted_at", "started_at", "ended_at",
        "session_duration_seconds", "message_count",
        "created_at", "updated_at",
    )
    raw_id_fields = ("client", "peer")
    ordering      = ("-created_at",)

    @admin.display(description="Client")
    def client_email(self, obj):
        return obj.client.user.email

    @admin.display(description="Peer")
    def peer_name(self, obj):
        return obj.peer.display_name if obj.peer else "—"

    @admin.display(description="Duration (min)")
    def duration_minutes(self, obj):
        return obj.duration_minutes

    actions = ["mark_completed", "mark_cancelled"]

    @admin.action(description="Mark selected sessions as completed")
    def mark_completed(self, request, queryset):
        now = timezone.now()
        queryset.update(status="completed", ended_at=now)
        self.message_user(request, f"{queryset.count()} session(s) marked completed.")

    @admin.action(description="Mark selected sessions as cancelled")
    def mark_cancelled(self, request, queryset):
        now = timezone.now()
        queryset.update(status="cancelled", ended_at=now)
        self.message_user(request, f"{queryset.count()} session(s) cancelled.")


@admin.register(MatchQueue)
class MatchQueueAdmin(admin.ModelAdmin):
    list_display  = ("client_email", "topic", "priority", "is_active", "entered_at", "expires_at")
    list_filter   = ("is_active", "priority")
    search_fields = ("client__user__email", "topic")
    raw_id_fields = ("client",)

    @admin.display(description="Client")
    def client_email(self, obj):
        return obj.client.user.email


@admin.register(MatchAttempt)
class MatchAttemptAdmin(admin.ModelAdmin):
    list_display  = ("id", "session", "peer_name", "status", "confidence_score", "response_time_ms", "created_at")
    list_filter   = ("status",)
    search_fields = ("session__id", "peer__display_name")
    raw_id_fields = ("session", "peer")
    readonly_fields = ("created_at", "resolved_at")

    @admin.display(description="Peer")
    def peer_name(self, obj):
        return obj.peer.display_name if obj.peer else "—"