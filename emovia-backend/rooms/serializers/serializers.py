"""
rooms/serializers/serializers.py

REST serializers for the rooms app.

Used by the REST views (history fetch, room detail, call info).
Real-time data is sent over WebSocket, not REST.
"""
from __future__ import annotations

from rest_framework import serializers

from rooms.models import (
    Room,
    Message,
    MessageReceipt,
    ReceiptStatus,
    CallSession,
    CallSignal,
)


# ---------------------------------------------------------------------------
# Receipt
# ---------------------------------------------------------------------------

class MessageReceiptSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField(source="user.id", read_only=True)

    class Meta:
        model  = MessageReceipt
        fields = ["user_id", "status", "updated_at"]


# ---------------------------------------------------------------------------
# Message
# ---------------------------------------------------------------------------

class MessageSerializer(serializers.ModelSerializer):
    sender_id = serializers.UUIDField(source="sender.id",    read_only=True, allow_null=True)
    receipts  = MessageReceiptSerializer(many=True, read_only=True)

    class Meta:
        model  = Message
        fields = [
            "id",
            "room_id",
            "sender_id",
            "message_type",
            "content",
            "media_url",
            "media_mime",
            "media_size",
            "client_id",
            "is_deleted",
            "is_edited",
            "created_at",
            "edited_at",
            "receipts",
        ]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Redact content for soft-deleted messages
        if instance.is_deleted:
            data["content"]   = ""
            data["media_url"] = ""
        return data


class MessageHistorySerializer(serializers.ModelSerializer):
    """
    Slimmer representation used in paginated history responses.
    Receipts are omitted for bandwidth; the client re-requests on demand.
    """
    sender_id = serializers.UUIDField(source="sender.id", read_only=True, allow_null=True)

    # Resolved receipt status for the requesting user — injected by the view.
    my_receipt = serializers.SerializerMethodField()

    class Meta:
        model  = Message
        fields = [
            "id",
            "sender_id",
            "message_type",
            "content",
            "media_url",
            "media_mime",
            "media_size",
            "client_id",
            "is_deleted",
            "is_edited",
            "created_at",
            "edited_at",
            "my_receipt",
        ]
        read_only_fields = fields

    def get_my_receipt(self, obj: Message) -> str | None:
        request = self.context.get("request")
        if not request:
            return None
        try:
            receipt = obj.receipts.get(user=request.user)
            return receipt.status
        except MessageReceipt.DoesNotExist:
            return None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.is_deleted:
            data["content"]   = ""
            data["media_url"] = ""
        return data


# ---------------------------------------------------------------------------
# Room
# ---------------------------------------------------------------------------

class RoomSerializer(serializers.ModelSerializer):
    client_id = serializers.UUIDField(source="client.id", read_only=True)
    peer_id   = serializers.UUIDField(source="peer.id",   read_only=True)
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model  = Room
        fields = [
            "id",
            "room_id",
            "client_id",
            "peer_id",
            "status",
            "opened_at",
            "closed_at",
            "created_at",
            "client_connected",
            "peer_connected",
            "message_count",
            "session_duration_seconds",
            "unread_count",
        ]
        read_only_fields = fields

    def get_unread_count(self, obj: Room) -> int:
        request = self.context.get("request")
        if not request:
            return 0
        return (
            MessageReceipt.objects
            .filter(
                message__room = obj,
                user          = request.user,
            )
            .exclude(status=ReceiptStatus.READ)
            .count()
        )


# ---------------------------------------------------------------------------
# Call
# ---------------------------------------------------------------------------

class CallSignalSerializer(serializers.ModelSerializer):
    sender_id = serializers.UUIDField(source="sender.id", read_only=True, allow_null=True)

    class Meta:
        model  = CallSignal
        fields = ["id", "sender_id", "signal_type", "payload", "created_at"]
        read_only_fields = fields


class CallSessionSerializer(serializers.ModelSerializer):
    initiator_id = serializers.UUIDField(source="initiator.id", read_only=True, allow_null=True)
    signals      = CallSignalSerializer(many=True, read_only=True)
    duration_seconds = serializers.IntegerField(read_only=True)

    class Meta:
        model  = CallSession
        fields = [
            "id",
            "room_id",
            "initiator_id",
            "call_type",
            "status",
            "started_at",
            "ended_at",
            "created_at",
            "duration_seconds",
            "signals",
        ]
        read_only_fields = fields