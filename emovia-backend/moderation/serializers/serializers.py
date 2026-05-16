"""
moderation/serializers/serializers.py

REST serializers for the moderation app.

Design principles:
    - Most serializers are read‑only for regular users.
    - Only ContentReportCreateSerializer allows write for clients.
    - Admin serializers allow full CRUD (but views restrict access).
    - All timestamps are read-only.
    - Sensitive fields (e.g., BlockedContentHash.salt) are excluded from regular serializers.
"""

from rest_framework import serializers

from moderation.models import (
    ContentReport,
    ModerationFlag,
    UserModerationHistory,
    BlockedContentHash,
    ModerationActionLog,
    ModerationRule,
    ReportCategory,
    ReportStatus,
    FlagSeverity,
    ModerationActionType,
)


# ---------------------------------------------------------------------------
# ContentReport serializers
# ---------------------------------------------------------------------------

class ContentReportSerializer(serializers.ModelSerializer):
    """Read‑only serializer for regular users (they can only see their own reports)."""
    reporter_name = serializers.SerializerMethodField()
    reported_user_name = serializers.SerializerMethodField()

    class Meta:
        model = ContentReport
        fields = [
            "id",
            "reporter_name",
            "reported_user_name",
            "reported_message_id",
            "reported_session_id",
            "category",
            "description",
            "snippet",
            "status",
            "resolution_note",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_reporter_name(self, obj: ContentReport) -> str:
        return obj.reporter.email if obj.reporter else "Anonymous"

    def get_reported_user_name(self, obj: ContentReport) -> str:
        return obj.reported_user.email if obj.reported_user else "Unknown"


class ContentReportCreateSerializer(serializers.Serializer):
    """Serializer for clients submitting a new report."""
    reported_user_id = serializers.UUIDField(required=False, allow_null=True)
    reported_message_id = serializers.UUIDField(required=False, allow_null=True)
    reported_session_id = serializers.UUIDField(required=False, allow_null=True)
    category = serializers.ChoiceField(choices=ReportCategory.choices)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    snippet = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        """Ensure at least one target is provided."""
        if not any([
            attrs.get("reported_user_id"),
            attrs.get("reported_message_id"),
            attrs.get("reported_session_id"),
        ]):
            raise serializers.ValidationError(
                "At least one of reported_user_id, reported_message_id, or reported_session_id is required."
            )
        return attrs


class ContentReportAdminSerializer(serializers.ModelSerializer):
    """Full serializer for admin views (includes review fields)."""
    reporter_email = serializers.EmailField(source="reporter.email", read_only=True)
    reported_user_email = serializers.EmailField(source="reported_user.email", read_only=True)
    reviewed_by_email = serializers.EmailField(source="reviewed_by.email", read_only=True)

    class Meta:
        model = ContentReport
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at", "duplicate_hash"]


# ---------------------------------------------------------------------------
# ModerationFlag serializers
# ---------------------------------------------------------------------------

class ModerationFlagSerializer(serializers.ModelSerializer):
    """Read‑only for most users; admin can see all."""
    user_email = serializers.EmailField(source="user.email", read_only=True)
    resolved_by_email = serializers.EmailField(source="resolved_by.email", read_only=True)

    class Meta:
        model = ModerationFlag
        fields = [
            "id",
            "source",
            "severity",
            "user_email",
            "message_id",
            "session_id",
            "rule_name",
            "confidence",
            "matched_terms",
            "metadata",
            "auto_hidden",
            "auto_notified_moderator",
            "resolved",
            "resolved_by_email",
            "resolved_at",
            "created_at",
        ]
        read_only_fields = fields


class ModerationFlagResolveSerializer(serializers.Serializer):
    """Used by admin to resolve a flag."""
    resolved = serializers.BooleanField(default=True)
    resolution_note = serializers.CharField(max_length=500, required=False, allow_blank=True)


# ---------------------------------------------------------------------------
# UserModerationHistory serializers
# ---------------------------------------------------------------------------

class UserModerationHistorySerializer(serializers.ModelSerializer):
    """User sees only their own history (limited fields)."""
    issued_by_email = serializers.EmailField(source="issued_by.email", read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = UserModerationHistory
        fields = [
            "id",
            "action_type",
            "reason_code",
            "reason_text",
            "duration_days",
            "expires_at",
            "issued_by_email",
            "issued_at",
            "is_active",
            "appeal_requested",
            "appeal_resolved",
        ]
        read_only_fields = fields


class UserModerationHistoryAdminSerializer(serializers.ModelSerializer):
    """Full serializer for admin."""
    user_email = serializers.EmailField(source="user.email", read_only=True)
    issued_by_email = serializers.EmailField(source="issued_by.email", read_only=True)
    related_report_id = serializers.UUIDField(source="related_report.id", read_only=True)
    related_flag_id = serializers.UUIDField(source="related_flag.id", read_only=True)

    class Meta:
        model = UserModerationHistory
        fields = "__all__"
        read_only_fields = ["id", "issued_at"]


class AppealRequestSerializer(serializers.Serializer):
    """Client submits an appeal against a moderation action."""
    reason = serializers.CharField(max_length=1000)


class AppealResolveSerializer(serializers.Serializer):
    """Admin resolves an appeal."""
    approved = serializers.BooleanField()
    decision_note = serializers.CharField(max_length=500, required=False, allow_blank=True)


# ---------------------------------------------------------------------------
# BlockedContentHash serializers (admin only)
# ---------------------------------------------------------------------------

class BlockedContentHashSerializer(serializers.ModelSerializer):
    """Admin only – salt is excluded for security."""
    added_by_email = serializers.EmailField(source="added_by.email", read_only=True)

    class Meta:
        model = BlockedContentHash
        fields = [
            "id",
            "hash_hex",
            "content_type",
            "added_by_email",
            "added_at",
            "expires_at",
            "reason",
        ]
        read_only_fields = ["id", "added_at"]


class BlockedContentHashCreateSerializer(serializers.Serializer):
    """Create a new blocked content hash (admin)."""
    content_type = serializers.ChoiceField(choices=["message", "image_hash", "url"])
    raw_content = serializers.CharField(
        help_text="The raw content to hash (will be salted and hashed server‑side)."
    )
    expires_days = serializers.IntegerField(min_value=1, max_value=365, required=False, allow_null=True)
    reason = serializers.CharField(max_length=500)


# ---------------------------------------------------------------------------
# ModerationActionLog serializers (admin only)
# ---------------------------------------------------------------------------

class ModerationActionLogSerializer(serializers.ModelSerializer):
    """Read‑only audit trail."""
    actor_email = serializers.EmailField(source="actor.email", read_only=True)
    target_user_email = serializers.EmailField(source="target_user.email", read_only=True)

    class Meta:
        model = ModerationActionLog
        fields = "__all__"
        read_only_fields = "__all__"


# ---------------------------------------------------------------------------
# ModerationRule serializers (admin only)
# ---------------------------------------------------------------------------

class ModerationRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModerationRule
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]


# ---------------------------------------------------------------------------
# Summary serializer (for dashboard)
# ---------------------------------------------------------------------------

class ModerationSummarySerializer(serializers.Serializer):
    """Aggregated counts for admin dashboard."""
    pending_reports = serializers.IntegerField()
    pending_flags = serializers.IntegerField()
    active_bans = serializers.IntegerField()
    active_mutes = serializers.IntegerField()
    pending_appeals = serializers.IntegerField()
    reports_today = serializers.IntegerField()
    flags_today = serializers.IntegerField()
    actions_today = serializers.IntegerField()