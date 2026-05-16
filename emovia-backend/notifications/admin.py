"""
notifications/admin.py

Django admin for the notifications app.

Designed for:
  - Ops debugging: see exactly what was sent, to whom, via which channel.
  - Delivery monitoring: identify FAILED deliveries for retrying.
  - Push token hygiene: spot inactive / stale device tokens.
  - Preference auditing: inspect user opt-out decisions.
"""
from django.contrib import admin
from django.utils.html import format_html

from notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
    PushToken,
)


# ---------------------------------------------------------------------------
# Inlines
# ---------------------------------------------------------------------------

class DeliveryInline(admin.TabularInline):
    model           = NotificationDelivery
    extra           = 0
    can_delete      = False
    readonly_fields = (
        "channel", "status", "attempt_count",
        "provider_message_id", "failure_reason",
        "last_attempted_at", "delivered_at",
    )
    fields = readonly_fields


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display  = (
        "id_short", "recipient_email", "notification_type", "priority",
        "title_preview", "is_read", "is_archived", "created_at",
    )
    list_filter   = ("notification_type", "priority", "is_read", "is_archived")
    search_fields = ("recipient__email", "title", "body", "id")
    readonly_fields = (
        "id", "recipient", "notification_type", "priority",
        "title", "body", "channel_data",
        "is_read", "read_at", "is_archived", "archived_at",
        "scheduled_for", "created_at", "updated_at",
    )
    inlines  = [DeliveryInline]
    ordering = ("-created_at",)

    @admin.display(description="ID")
    def id_short(self, obj: Notification) -> str:
        return str(obj.id)[:8] + "…"

    @admin.display(description="Recipient")
    def recipient_email(self, obj: Notification) -> str:
        return obj.recipient.email

    @admin.display(description="Title")
    def title_preview(self, obj: Notification) -> str:
        return (obj.title[:50] + "…") if len(obj.title) > 50 else obj.title


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(admin.ModelAdmin):
    list_display  = (
        "id", "recipient_email", "channel", "status",
        "attempt_count", "failure_reason_short", "created_at",
    )
    list_filter   = ("channel", "status")
    search_fields = ("notification__recipient__email", "failure_reason", "id")
    readonly_fields = (
        "id", "notification", "channel", "status",
        "provider_message_id", "failure_reason",
        "attempt_count", "last_attempted_at", "delivered_at",
        "created_at", "updated_at",
    )
    ordering = ("-created_at",)

    actions = ["retry_failed"]

    @admin.display(description="Recipient")
    def recipient_email(self, obj: NotificationDelivery) -> str:
        return obj.notification.recipient.email

    @admin.display(description="Failure reason")
    def failure_reason_short(self, obj: NotificationDelivery) -> str:
        reason = obj.failure_reason
        return (reason[:60] + "…") if len(reason) > 60 else reason

    @admin.action(description="Retry selected failed deliveries")
    def retry_failed(self, request, queryset):
        from notifications.models import DeliveryStatus, NotificationChannel
        from notifications.tasks import send_email_notification, send_push_notification
        count = 0
        for delivery in queryset.filter(status=DeliveryStatus.FAILED):
            delivery.status = DeliveryStatus.PENDING
            delivery.failure_reason = ""
            delivery.save(update_fields=["status", "failure_reason", "updated_at"])
            if delivery.channel == NotificationChannel.EMAIL:
                send_email_notification.delay(
                    str(delivery.notification_id), str(delivery.id)
                )
            elif delivery.channel == NotificationChannel.PUSH:
                send_push_notification.delay(
                    str(delivery.notification_id), str(delivery.id)
                )
            count += 1
        self.message_user(request, f"{count} delivery/deliveries re-queued.")


# ---------------------------------------------------------------------------
# Preference
# ---------------------------------------------------------------------------

@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display  = (
        "user", "notification_type", "channel", "enabled",
        "quiet_hours_start", "quiet_hours_end", "updated_at",
    )
    list_filter   = ("channel", "enabled", "notification_type")
    search_fields = ("user__email",)
    raw_id_fields = ("user",)
    readonly_fields = ("id", "updated_at")


# ---------------------------------------------------------------------------
# Push token
# ---------------------------------------------------------------------------

@admin.register(PushToken)
class PushTokenAdmin(admin.ModelAdmin):
    list_display  = (
        "user", "platform", "is_active",
        "device_name", "app_version",
        "registered_at", "last_used_at",
    )
    list_filter   = ("platform", "is_active")
    search_fields = ("user__email", "device_name")
    raw_id_fields = ("user",)
    readonly_fields = (
        "id", "token", "registered_at",
        "last_used_at", "invalidated_at",
    )
    actions = ["invalidate_tokens"]

    @admin.action(description="Invalidate selected tokens")
    def invalidate_tokens(self, request, queryset):
        from django.utils import timezone
        count = queryset.filter(is_active=True).update(
            is_active      = False,
            invalidated_at = timezone.now(),
        )
        self.message_user(request, f"{count} token(s) invalidated.")