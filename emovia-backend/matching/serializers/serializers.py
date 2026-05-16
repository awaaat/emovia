"""
matching/serializers.py
"""
from __future__ import annotations

from rest_framework import serializers

from matching.models import MatchSession


class MatchRequestSerializer(serializers.Serializer):
    topic      = serializers.CharField(max_length=100)
    match_type = serializers.ChoiceField(
        choices=["standard", "vent", "crisis"],
        default="standard",
    )
    is_emergency = serializers.BooleanField(default=False)


class MatchResponseSerializer(serializers.Serializer):
    session_id       = serializers.UUIDField()
    peer_id          = serializers.UUIDField()
    peer_name        = serializers.CharField()
    peer_rating      = serializers.FloatField()
    peer_sessions    = serializers.IntegerField()
    experience_tags  = serializers.ListField(child=serializers.CharField())
    confidence_score = serializers.FloatField()
    expires_at       = serializers.DateTimeField()
    expires_in_seconds = serializers.IntegerField()


class SessionListSerializer(serializers.ModelSerializer):
    peer_id    = serializers.UUIDField(source="peer.user.id",    read_only=True)
    peer_name  = serializers.CharField(source="peer.display_name", read_only=True)
    client_id  = serializers.UUIDField(source="client.user.id",  read_only=True)
    client_name = serializers.CharField(source="client.display_name", read_only=True)
    topic_tags  = serializers.SerializerMethodField()
    feedback_given = serializers.SerializerMethodField()
    duration_minutes = serializers.IntegerField(read_only=True)

    class Meta:
        model  = MatchSession
        fields = [
            "id", "status", "match_type", "topic", "topic_tags",
            "peer_id", "peer_name",
            "client_id", "client_name",
            "created_at", "accepted_at", "started_at", "ended_at",
            "duration_minutes", "feedback_given",
        ]

    def get_topic_tags(self, obj: MatchSession) -> list[str]:
        return [obj.topic] if obj.topic else []

    def get_feedback_given(self, obj: MatchSession) -> bool:
        request = self.context.get("request")
        if not request:
            return False
        user = request.user
        if hasattr(user, "client_profile") and obj.client.user == user:
            return obj.client_rating is not None
        if hasattr(user, "peer_profile") and obj.peer and obj.peer.user == user:
            return obj.peer_rating is not None
        return False


class FeedbackSerializer(serializers.Serializer):
    rating   = serializers.IntegerField(min_value=1, max_value=5)
    feedback = serializers.CharField(max_length=1000, allow_blank=True, default="")