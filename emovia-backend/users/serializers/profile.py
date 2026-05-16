"""
users/serializers/profile.py  — patched

The only change is ClientProfileUpdateSerializer:
  - Added a nested writable `user` field so clients can update
    first_name and last_name (which live on the User model, not
    ClientProfile).
  - update() now writes those fields through to the related User instance.
"""
from __future__ import annotations

from rest_framework import serializers

from users.models import (
    User,
    ClientProfile,
    PeerProfile,
    AnonymityLevel,
    PeerStatus,
    AvailabilitySlot,
)


# ---------------------------------------------------------------------------
# Shared user summary
# ---------------------------------------------------------------------------

class UserSummarySerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model  = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "role",
            "is_verified",
            "is_social_account",
            "social_provider",
            "date_joined",
            "last_login",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Client profile
# ---------------------------------------------------------------------------

class ClientProfileSerializer(serializers.ModelSerializer):
    user       = UserSummarySerializer(read_only=True)
    topic_tags = serializers.SerializerMethodField()

    class Meta:
        model  = ClientProfile
        fields = [
            "user",
            "display_name",
            "anonymity",
            "avatar",
            "timezone",
            "language",
            "topic_tags",
            "total_sessions",
            "sessions_this_month",
            "last_session_at",
            "onboarding_complete",
            "onboarding_step",
            "terms_accepted_at",
            "privacy_accepted_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "user",
            "total_sessions",
            "sessions_this_month",
            "last_session_at",
            "terms_accepted_at",
            "privacy_accepted_at",
            "created_at",
            "updated_at",
        ]

    def get_topic_tags(self, obj: ClientProfile) -> list[str]:
        return obj.get_topic_tags()


# ---------------------------------------------------------------------------
# Nested writable user serializer (first_name / last_name only)
# ---------------------------------------------------------------------------

class UserNameUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model  = User
        fields = ["first_name", "last_name"]


class ClientProfileUpdateSerializer(serializers.ModelSerializer):
    """Fields a client may update themselves."""

    # Writable nested serializer — handles first_name / last_name on User
    user = UserNameUpdateSerializer(required=False)

    topic_tags_list = serializers.ListField(
        child=serializers.CharField(max_length=50),
        write_only=True,
        required=False,
        help_text="Array of topic tag strings; stored as pipe-separated internally.",
    )

    class Meta:
        model  = ClientProfile
        fields = [
            "user",
            "display_name",
            "anonymity",
            "avatar",
            "timezone",
            "language",
            "topic_tags_list",
            "onboarding_complete",
            "onboarding_step",
        ]

    def validate_topic_tags_list(self, value: list) -> list:
        return [t.strip().lower() for t in value if t.strip()]

    def update(self, instance: ClientProfile, validated_data: dict) -> ClientProfile:
        # ── Write first_name / last_name through to the User model ──
        user_data = validated_data.pop("user", None)
        if user_data:
            user = instance.user
            for attr, value in user_data.items():
                setattr(user, attr, value)
            user.save(update_fields=list(user_data.keys()))

        # ── topic_tags ───────────────────────────────────────────────
        tags = validated_data.pop("topic_tags_list", None)
        if tags is not None:
            instance.topic_tags = "|".join(tags)

        if "onboarding_complete" in validated_data:
            instance.onboarding_complete = validated_data.pop("onboarding_complete")
        if "onboarding_step" in validated_data:
            instance.onboarding_step = validated_data.pop("onboarding_step")

        return super().update(instance, validated_data)


# ---------------------------------------------------------------------------
# Peer profile
# ---------------------------------------------------------------------------

class PeerProfileSerializer(serializers.ModelSerializer):
    user            = UserSummarySerializer(read_only=True)
    experience_tags = serializers.SerializerMethodField()
    availability    = serializers.SerializerMethodField()

    class Meta:
        model  = PeerProfile
        fields = [
            "user",
            "display_name",
            "bio",
            "avatar",
            "experience_tags",
            "status",
            "training_modules_completed",
            "training_completed_at",
            "timezone",
            "language",
            "availability",
            "max_sessions_per_week",
            "is_available_now",
            "accepts_vent_sessions",
            "total_sessions",
            "sessions_this_month",
            "last_session_at",
            "average_rating",
            "total_ratings",
            "onboarding_complete",
            "onboarding_step",
            "code_of_conduct_accepted_at",
            "terms_accepted_at",
            "privacy_accepted_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "user",
            "status",
            "training_modules_completed",
            "training_completed_at",
            "total_sessions",
            "sessions_this_month",
            "last_session_at",
            "average_rating",
            "total_ratings",
            "onboarding_complete",
            "onboarding_step",
            "code_of_conduct_accepted_at",
            "terms_accepted_at",
            "privacy_accepted_at",
            "created_at",
            "updated_at",
        ]

    def get_experience_tags(self, obj: PeerProfile) -> list[str]:
        return obj.get_experience_tags()

    def get_availability(self, obj: PeerProfile) -> list[str]:
        return obj.get_availability_slots()


class PeerProfileUpdateSerializer(serializers.ModelSerializer):
    """Fields a peer may update themselves."""

    experience_tags_list = serializers.ListField(
        child=serializers.CharField(max_length=50),
        write_only=True,
        required=False,
    )
    availability_list = serializers.ListField(
        child=serializers.ChoiceField(choices=AvailabilitySlot.values),
        write_only=True,
        required=False,
    )

    class Meta:
        model  = PeerProfile
        fields = [
            "display_name",
            "bio",
            "avatar",
            "experience_tags_list",
            "timezone",
            "language",
            "availability_list",
            "max_sessions_per_week",
            "is_available_now",
            "accepts_vent_sessions",
        ]

    def validate_is_available_now(self, value: bool) -> bool:
        """Cannot mark yourself available if not active."""
        profile = self.instance
        if value and profile and profile.status != PeerStatus.ACTIVE:
            raise serializers.ValidationError(
                "Only active peers can mark themselves as available."
            )
        return value

    def validate_experience_tags_list(self, value: list) -> list:
        return [t.strip().lower() for t in value if t.strip()]

    def update(self, instance: PeerProfile, validated_data: dict) -> PeerProfile:
        tags = validated_data.pop("experience_tags_list", None)
        if tags is not None:
            instance.experience_tags = "|".join(tags)

        slots = validated_data.pop("availability_list", None)
        if slots is not None:
            instance.availability_slots = "|".join(slots)

        return super().update(instance, validated_data)


# ---------------------------------------------------------------------------
# Public peer card — shown to clients during matching
# ---------------------------------------------------------------------------

class PeerPublicCardSerializer(serializers.ModelSerializer):
    """
    Safe, minimal, read-only peer representation for matching UI.
    Deliberately omits email, consent fields, vetting notes, etc.
    accepts_vent_sessions is included so the frontend can badge/filter
    peers who are open to venting sessions.
    """
    first_name      = serializers.CharField(source="user.first_name", read_only=True)
    experience_tags = serializers.SerializerMethodField()

    class Meta:
        model  = PeerProfile
        fields = [
            "display_name",
            "first_name",
            "bio",
            "avatar",
            "experience_tags",
            "average_rating",
            "total_sessions",
            "language",
            "is_available_now",
            "accepts_vent_sessions",
        ]

    def get_experience_tags(self, obj: PeerProfile) -> list[str]:
        return obj.get_experience_tags()