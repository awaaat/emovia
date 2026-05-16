"""
gamification/serializers/serializers.py

REST serializers for the gamification app.

All serializers are read-only — gamification state is never mutated
via the API. Writes go through the service layer only (via Celery tasks).

Serializer inventory
--------------------
  BadgeDefinitionSerializer       — catalogue entry (for available badges)
  UserBadgeSerializer             — earned badge instance
  MilestoneDefinitionSerializer   — catalogue entry (for pending milestones)
  UserMilestoneSerializer         — reached milestone instance
  UserStreakSerializer            — streak state
  XPEventSerializer               — XP ledger entry (recent events)
  UserLevelSerializer             — level + XP summary
  GamificationSummarySerializer   — full profile page payload
"""
from __future__ import annotations

from rest_framework import serializers

from gamification.models import (
    BadgeDefinition,
    UserBadge,
    MilestoneDefinition,
    UserMilestone,
    UserStreak,
    XPEvent,
    UserLevel,
    BadgeCategory,
    BadgeRarity,
    StreakType,
    XPEventType,
    MilestoneType,
)


# ---------------------------------------------------------------------------
# Badge catalogue
# ---------------------------------------------------------------------------

class BadgeDefinitionSerializer(serializers.ModelSerializer):
    class Meta:
        model  = BadgeDefinition
        fields = [
            "badge_key",
            "name",
            "description",
            "category",
            "rarity",
            "icon_url",
            "icon_emoji",
            "color_hex",
            "xp_reward",
        ]
        read_only_fields = fields


class UserBadgeSerializer(serializers.ModelSerializer):
    badge_key   = serializers.CharField(source="badge.badge_key",   read_only=True)
    name        = serializers.CharField(source="badge.name",        read_only=True)
    description = serializers.CharField(source="badge.description", read_only=True)
    category    = serializers.CharField(source="badge.category",    read_only=True)
    rarity      = serializers.CharField(source="badge.rarity",      read_only=True)
    icon_url    = serializers.URLField( source="badge.icon_url",    read_only=True)
    icon_emoji  = serializers.CharField(source="badge.icon_emoji",  read_only=True)
    color_hex   = serializers.CharField(source="badge.color_hex",   read_only=True)
    xp_reward   = serializers.IntegerField(source="badge.xp_reward", read_only=True)

    class Meta:
        model  = UserBadge
        fields = [
            "id",
            "badge_key",
            "name",
            "description",
            "category",
            "rarity",
            "icon_url",
            "icon_emoji",
            "color_hex",
            "xp_reward",
            "awarded_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Milestones
# ---------------------------------------------------------------------------

class MilestoneDefinitionSerializer(serializers.ModelSerializer):
    class Meta:
        model  = MilestoneDefinition
        fields = [
            "milestone_key",
            "name",
            "description",
            "milestone_type",
            "threshold_value",
            "xp_reward",
        ]
        read_only_fields = fields


class UserMilestoneSerializer(serializers.ModelSerializer):
    milestone_key   = serializers.CharField(source="milestone.milestone_key",   read_only=True)
    name            = serializers.CharField(source="milestone.name",            read_only=True)
    description     = serializers.CharField(source="milestone.description",     read_only=True)
    milestone_type  = serializers.CharField(source="milestone.milestone_type",  read_only=True)
    threshold_value = serializers.FloatField(source="milestone.threshold_value", read_only=True)
    xp_reward       = serializers.IntegerField(source="milestone.xp_reward",    read_only=True)

    class Meta:
        model  = UserMilestone
        fields = [
            "id",
            "milestone_key",
            "name",
            "description",
            "milestone_type",
            "threshold_value",
            "xp_reward",
            "reached_at",
            "reached_value",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Streaks
# ---------------------------------------------------------------------------

class UserStreakSerializer(serializers.ModelSerializer):
    class Meta:
        model  = UserStreak
        fields = [
            "streak_type",
            "current_streak",
            "longest_streak",
            "is_active",
            "last_activity_date",
            "streak_started_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# XP events
# ---------------------------------------------------------------------------

class XPEventSerializer(serializers.ModelSerializer):
    class Meta:
        model  = XPEvent
        fields = [
            "event_type",
            "xp_delta",
            "description",
            "occurred_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Level
# ---------------------------------------------------------------------------

class UserLevelSerializer(serializers.ModelSerializer):
    level_progress = serializers.SerializerMethodField()

    class Meta:
        model  = UserLevel
        fields = [
            "total_xp",
            "current_level",
            "level_name",
            "xp_to_next_level",
            "level_progress",
            "leveled_up_at",
        ]
        read_only_fields = fields

    def get_level_progress(self, obj: UserLevel) -> float:
        """0.0 – 1.0 progress within the current level."""
        from gamification.models import LEVEL_THRESHOLDS

        cl = obj.current_level
        if obj.xp_to_next_level is None:
            return 1.0
        if cl >= len(LEVEL_THRESHOLDS):
            return 1.0
        floor     = LEVEL_THRESHOLDS[cl]
        xp_range  = obj.xp_to_next_level - floor
        xp_in     = obj.total_xp - floor
        return round(min(xp_in / max(xp_range, 1), 1.0), 3)


# ---------------------------------------------------------------------------
# Full summary (nested)
# ---------------------------------------------------------------------------

class GamificationSummarySerializer(serializers.Serializer):
    """
    Full gamification summary for a user's profile page.
    Validated from the dict returned by query_service.get_user_gamification_summary().
    """

    class LevelSummarySerializer(serializers.Serializer):
        total_xp       = serializers.IntegerField()
        current_level  = serializers.IntegerField()
        level_name     = serializers.CharField()
        xp_to_next     = serializers.IntegerField(allow_null=True)
        level_progress = serializers.FloatField()
        leveled_up_at  = serializers.CharField(allow_null=True)

    class BadgeSummarySerializer(serializers.Serializer):
        earned       = serializers.ListField(child=serializers.DictField())
        earned_count = serializers.IntegerField()
        available    = serializers.ListField(child=serializers.DictField(), required=False)

    class MilestoneSummarySerializer(serializers.Serializer):
        reached = serializers.ListField(child=serializers.DictField())
        pending = serializers.ListField(child=serializers.DictField())

    class XPEventSummarySerializer(serializers.Serializer):
        event_type  = serializers.CharField()
        xp_delta    = serializers.IntegerField()
        description = serializers.CharField()
        occurred_at = serializers.CharField()

    level      = LevelSummarySerializer()
    badges     = BadgeSummarySerializer()
    streaks    = serializers.ListField(child=serializers.DictField())
    milestones = MilestoneSummarySerializer()
    recent_xp  = XPEventSummarySerializer(many=True)