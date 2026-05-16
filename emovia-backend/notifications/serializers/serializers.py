"""
notifications/serializers/serializers.py

REST serializers for the notifications app.
"""
from __future__ import annotations

from rest_framework import serializers

from notifications.models import (
    Notification,
    NotificationDelivery,
    NotificationPreference,
    NotificationChannel,
    NotificationType,
    PushToken,
    PushPlatform,
)


# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model  = Notification
        fields = [
            "id",
            "notification_type",
            "priority",
            "title",
            "body",
            "channel_data",
            "is_read",
            "read_at",
            "is_archived",
            "scheduled_for",
            "created_at",
        ]
        read_only_fields = fields


class NotificationListSerializer(serializers.ModelSerializer):
    """Slimmer serializer used for paginated inbox lists."""

    class Meta:
        model  = Notification
        fields = [
            "id",
            "notification_type",
            "priority",
            "title",
            "body",
            "channel_data",
            "is_read",
            "created_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------

class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model  = NotificationPreference
        fields = [
            "id",
            "notification_type",
            "channel",
            "enabled",
            "quiet_hours_start",
            "quiet_hours_end",
            "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]


class UpdatePreferenceSerializer(serializers.Serializer):
    """PATCH body for updating a single preference."""
    notification_type = serializers.ChoiceField(choices=NotificationType.choices)
    channel           = serializers.ChoiceField(choices=NotificationChannel.choices)
    enabled           = serializers.BooleanField()
    quiet_hours_start = serializers.TimeField(required=False, allow_null=True)
    quiet_hours_end   = serializers.TimeField(required=False, allow_null=True)

    def validate(self, attrs: dict) -> dict:
        start = attrs.get("quiet_hours_start")
        end   = attrs.get("quiet_hours_end")
        if (start is None) != (end is None):
            raise serializers.ValidationError(
                "quiet_hours_start and quiet_hours_end must both be set or both be null."
            )
        return attrs


class BulkUpdatePreferenceSerializer(serializers.Serializer):
    """PATCH body for bulk-updating preferences (e.g. 'disable all email')."""
    channel = serializers.ChoiceField(choices=NotificationChannel.choices, required=False)
    enabled = serializers.BooleanField()
    notification_types = serializers.ListField(
        child    = serializers.ChoiceField(choices=NotificationType.choices),
        required = False,
        help_text = "If omitted, applies to all notification types.",
    )


# ---------------------------------------------------------------------------
# Push tokens
# ---------------------------------------------------------------------------

class PushTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model  = PushToken
        fields = ["id", "platform", "device_name", "app_version", "registered_at", "is_active"]
        read_only_fields = fields


class RegisterPushTokenSerializer(serializers.Serializer):
    token       = serializers.CharField(max_length=4096)
    platform    = serializers.ChoiceField(choices=PushPlatform.choices)
    device_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    app_version = serializers.CharField(max_length=20,  required=False, allow_blank=True)


class RemovePushTokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=4096)


# ---------------------------------------------------------------------------
# Unread count
# ---------------------------------------------------------------------------

class UnreadCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField()


# ---------------------------------------------------------------------------
# Bulk action
# ---------------------------------------------------------------------------

class MarkReadSerializer(serializers.Serializer):
    notification_ids = serializers.ListField(
        child     = serializers.UUIDField(),
        required  = False,
        help_text = "If omitted, marks ALL unread notifications as read.",
    )