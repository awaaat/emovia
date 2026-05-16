"""
journal/serializers/serializers.py

REST serializers for the journal app.

All user-facing serializers are scoped to the requesting user — they
never return another client's data.  Validation of ownership is enforced
at the view and service layers; serializers handle shape + type only.

Serializer inventory
--------------------
  JournalSettingsSerializer         — read settings
  JournalSettingsUpdateSerializer   — PATCH settings
  JournalTagSerializer              — read/create/update tag
  JournalTagCreateSerializer        — create-only (name + color)
  MoodLogSerializer                 — read mood log
  MoodLogCreateSerializer           — create mood log
  JournalEntryListSerializer        — slim entry for list views (no body)
  JournalEntryDetailSerializer      — full entry detail
  JournalEntryCreateSerializer      — create entry
  JournalEntryUpdateSerializer      — PATCH entry
  JournalPromptSerializer           — prompt detail
  JournalStreakSerializer           — streak summary
  JournalStatsSerializer            — aggregate writing stats
  MoodTrendSerializer               — mood history for chart

  Query parameter serializers:
  EntryFilterParamsSerializer       — filter/search for entry list
  MoodFilterParamsSerializer        — mood log date range
"""
from __future__ import annotations

from datetime import date

from rest_framework import serializers

from journal.models import (
    EntryVisibility,
    JournalEntry,
    JournalPrompt,
    JournalSettings,
    JournalStreak,
    JournalTag,
    MoodLabel,
    MoodLog,
    PromptCategory,
)


# ---------------------------------------------------------------------------
# Journal Settings
# ---------------------------------------------------------------------------

class JournalSettingsSerializer(serializers.ModelSerializer):
    reminder_days_list = serializers.SerializerMethodField()

    class Meta:
        model  = JournalSettings
        fields = [
            "ai_reflection_enabled",
            "reminder_time",
            "reminder_days",
            "reminder_days_list",
            "streak_goal",
            "default_prompt_category",
            "updated_at",
        ]
        read_only_fields = ["reminder_days_list", "updated_at"]

    def get_reminder_days_list(self, obj: JournalSettings) -> list[str]:
        return obj.reminder_days_list()


class JournalSettingsUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model  = JournalSettings
        fields = [
            "ai_reflection_enabled",
            "reminder_time",
            "reminder_days",
            "streak_goal",
            "default_prompt_category",
        ]

    def validate_reminder_days(self, value: int) -> int:
        """Bitmask must be 0–127 (7 bits for 7 days)."""
        if not (0 <= value <= 127):
            raise serializers.ValidationError(
                "reminder_days must be a 7-bit bitmask (0–127)."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        time = attrs.get("reminder_time") or (self.instance and self.instance.reminder_time)
        days = attrs.get("reminder_days") if "reminder_days" in attrs else (
            self.instance.reminder_days if self.instance else 0
        )
        if time and not days:
            raise serializers.ValidationError(
                "reminder_time is set but reminder_days is 0. "
                "Set at least one day for reminders."
            )
        return attrs


# ---------------------------------------------------------------------------
# Journal Tag
# ---------------------------------------------------------------------------

class JournalTagSerializer(serializers.ModelSerializer):
    entry_count = serializers.SerializerMethodField()

    class Meta:
        model  = JournalTag
        fields = [
            "id",
            "name",
            "color_hex",
            "is_archived",
            "entry_count",
            "created_at",
        ]
        read_only_fields = ["id", "entry_count", "created_at"]

    def get_entry_count(self, obj: JournalTag) -> int:
        return obj.entry_tags.filter(
            entry__soft_deleted_at__isnull=True
        ).count()


class JournalTagCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model  = JournalTag
        fields = ["name", "color_hex"]

    def validate_name(self, value: str) -> str:
        value = value.strip().lower()
        if not value:
            raise serializers.ValidationError("Tag name cannot be empty.")
        if len(value) > 50:
            raise serializers.ValidationError("Tag name cannot exceed 50 characters.")
        return value

    def validate_color_hex(self, value: str) -> str:
        import re
        if not re.match(r"^#[0-9A-Fa-f]{6}$", value):
            raise serializers.ValidationError(
                "color_hex must be a valid 6-digit hex colour, e.g. #6C63FF."
            )
        return value.upper()

    def validate(self, attrs: dict) -> dict:
        request = self.context["request"]
        name    = attrs["name"]
        if JournalTag.objects.filter(
            client=request.user, name=name, is_archived=False
        ).exists():
            raise serializers.ValidationError(
                {"name": f"You already have an active tag named '{name}'."}
            )
        return attrs


# ---------------------------------------------------------------------------
# Mood Log
# ---------------------------------------------------------------------------

class MoodLogSerializer(serializers.ModelSerializer):
    entry_id = serializers.UUIDField(source="entry.id", read_only=True, allow_null=True)

    class Meta:
        model  = MoodLog
        fields = [
            "id",
            "entry_id",
            "mood_score",
            "mood_label",
            "energy_level",
            "context",
            "note",
            "logged_at",
        ]
        read_only_fields = fields


class MoodLogCreateSerializer(serializers.Serializer):
    mood_score   = serializers.IntegerField(min_value=1, max_value=10)
    mood_label   = serializers.ChoiceField(choices=MoodLabel.choices, required=False, allow_blank=True)
    energy_level = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    context      = serializers.ChoiceField(
        choices=MoodLog.MoodContext.choices,
        default=MoodLog.MoodContext.RANDOM,
    )
    note       = serializers.CharField(max_length=500, required=False, allow_blank=True)
    logged_at  = serializers.DateTimeField(required=False)
    entry_id   = serializers.UUIDField(required=False, allow_null=True)

    def validate_logged_at(self, value):
        from django.utils import timezone
        import datetime
        if value and value > timezone.now() + datetime.timedelta(minutes=5):
            raise serializers.ValidationError("logged_at cannot be in the future.")
        return value


# ---------------------------------------------------------------------------
# Journal Prompt
# ---------------------------------------------------------------------------

class JournalPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model  = JournalPrompt
        fields = [
            "id",
            "text",
            "category",
            "is_featured",
            "for_after_session",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Journal Entry — list (slim)
# ---------------------------------------------------------------------------

class JournalEntryListSerializer(serializers.ModelSerializer):
    """
    Slim serializer for the entry list view.
    Body is excluded to reduce payload size on list requests.
    """
    tags           = serializers.SerializerMethodField()
    mood           = serializers.SerializerMethodField()
    has_reflection = serializers.BooleanField(source="has_ai_reflection", read_only=True)

    class Meta:
        model  = JournalEntry
        fields = [
            "id",
            "title",
            "word_count",
            "tags",
            "mood",
            "has_reflection",
            "linked_session_id",
            "written_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_tags(self, obj: JournalEntry) -> list[dict]:
        return [
            {"id": str(et.tag.id), "name": et.tag.name, "color_hex": et.tag.color_hex}
            for et in obj.entry_tags.select_related("tag").all()
        ]

    def get_mood(self, obj: JournalEntry) -> dict | None:
        log = obj.mood_logs.order_by("-logged_at").first()
        if not log:
            return None
        return {
            "mood_score": log.mood_score,
            "mood_label": log.mood_label,
        }


# ---------------------------------------------------------------------------
# Journal Entry — detail (full)
# ---------------------------------------------------------------------------

class JournalEntryDetailSerializer(serializers.ModelSerializer):
    tags           = serializers.SerializerMethodField()
    mood_logs      = MoodLogSerializer(many=True, read_only=True)
    prompt         = JournalPromptSerializer(source="used_prompt", read_only=True)
    has_reflection = serializers.BooleanField(source="has_ai_reflection", read_only=True)

    class Meta:
        model  = JournalEntry
        fields = [
            "id",
            "title",
            "body",
            "ai_reflection",
            "word_count",
            "visibility",
            "tags",
            "mood_logs",
            "prompt",
            "has_reflection",
            "ai_reflection_requested",
            "ai_reflection_at",
            "linked_session_id",
            "written_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "word_count",
            "ai_reflection",
            "ai_reflection_at",
            "has_reflection",
            "created_at",
            "updated_at",
        ]

    def get_tags(self, obj: JournalEntry) -> list[dict]:
        return [
            {"id": str(et.tag.id), "name": et.tag.name, "color_hex": et.tag.color_hex}
            for et in obj.entry_tags.select_related("tag").all()
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Never expose body/reflection of soft-deleted entries
        if instance.is_deleted:
            data["body"]          = ""
            data["ai_reflection"] = ""
            data["title"]         = ""
        return data


# ---------------------------------------------------------------------------
# Journal Entry — create
# ---------------------------------------------------------------------------

class JournalEntryCreateSerializer(serializers.Serializer):
    title             = serializers.CharField(max_length=200, required=False, allow_blank=True)
    body              = serializers.CharField(min_length=1)
    tag_ids           = serializers.ListField(
        child     = serializers.UUIDField(),
        required  = False,
        max_length = 20,
        help_text = "UUIDs of existing JournalTag rows owned by this client.",
    )
    mood_score        = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    mood_label        = serializers.ChoiceField(choices=MoodLabel.choices, required=False, allow_blank=True)
    energy_level      = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    prompt_id         = serializers.UUIDField(required=False, allow_null=True)
    linked_session_id = serializers.UUIDField(required=False, allow_null=True)
    written_at        = serializers.DateTimeField(required=False)

    def validate_body(self, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise serializers.ValidationError("Entry body cannot be empty.")
        return stripped

    def validate_written_at(self, value):
        from django.utils import timezone
        import datetime
        if value:
            # Allow backdating up to 24 hours (for offline entries)
            if value > timezone.now() + datetime.timedelta(minutes=5):
                raise serializers.ValidationError("written_at cannot be in the future.")
            if value < timezone.now() - datetime.timedelta(hours=24):
                raise serializers.ValidationError(
                    "written_at cannot be more than 24 hours in the past."
                )
        return value


# ---------------------------------------------------------------------------
# Journal Entry — update (PATCH)
# ---------------------------------------------------------------------------

class JournalEntryUpdateSerializer(serializers.Serializer):
    title        = serializers.CharField(max_length=200, required=False, allow_blank=True)
    body         = serializers.CharField(min_length=1, required=False)
    tag_ids      = serializers.ListField(
        child    = serializers.UUIDField(),
        required = False,
        max_length = 20,
    )
    mood_score   = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    mood_label   = serializers.ChoiceField(choices=MoodLabel.choices, required=False, allow_blank=True)
    energy_level = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)

    def validate_body(self, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise serializers.ValidationError("Entry body cannot be empty.")
        return stripped


# ---------------------------------------------------------------------------
# Journal Streak
# ---------------------------------------------------------------------------

class JournalStreakSerializer(serializers.ModelSerializer):
    streak_goal    = serializers.SerializerMethodField()
    goal_reached   = serializers.SerializerMethodField()
    is_active_today = serializers.SerializerMethodField()

    class Meta:
        model  = JournalStreak
        fields = [
            "current_streak",
            "longest_streak",
            "last_entry_date",
            "streak_started",
            "total_entries",
            "total_words",
            "streak_goal",
            "goal_reached",
            "is_active_today",
            "updated_at",
        ]
        read_only_fields = fields

    def get_streak_goal(self, obj: JournalStreak) -> int:
        try:
            settings = JournalSettings.objects.get(client=obj.client)
            return settings.streak_goal
        except JournalSettings.DoesNotExist:
            return 7

    def get_goal_reached(self, obj: JournalStreak) -> bool:
        return obj.current_streak >= self.get_streak_goal(obj)

    def get_is_active_today(self, obj: JournalStreak) -> bool:
        from django.utils import timezone
        return obj.last_entry_date == timezone.now().date()


# ---------------------------------------------------------------------------
# Stats aggregate
# ---------------------------------------------------------------------------

class JournalStatsSerializer(serializers.Serializer):
    total_entries      = serializers.IntegerField()
    total_words        = serializers.IntegerField()
    average_words      = serializers.FloatField()
    current_streak     = serializers.IntegerField()
    longest_streak     = serializers.IntegerField()
    entries_this_week  = serializers.IntegerField()
    entries_this_month = serializers.IntegerField()
    mood_average_7d    = serializers.FloatField(allow_null=True)
    top_tags           = serializers.ListField(child=serializers.DictField())
    writing_days       = serializers.ListField(
        child=serializers.DateField(),
        help_text="List of dates on which at least one entry was written (last 30 days).",
    )


# ---------------------------------------------------------------------------
# Mood trend
# ---------------------------------------------------------------------------

class MoodTrendSerializer(serializers.Serializer):
    date       = serializers.DateField()
    avg_score  = serializers.FloatField()
    log_count  = serializers.IntegerField()


# ---------------------------------------------------------------------------
# Query parameter serializers
# ---------------------------------------------------------------------------

class EntryFilterParamsSerializer(serializers.Serializer):
    tag_id     = serializers.UUIDField(required=False)
    start_date = serializers.DateField(required=False)
    end_date   = serializers.DateField(required=False)
    search     = serializers.CharField(max_length=200, required=False, allow_blank=True)
    has_mood   = serializers.BooleanField(required=False)
    page       = serializers.IntegerField(min_value=1, default=1)
    page_size  = serializers.IntegerField(min_value=1, max_value=50, default=20)

    def validate(self, attrs: dict) -> dict:
        start = attrs.get("start_date")
        end   = attrs.get("end_date")
        if start and end and start > end:
            raise serializers.ValidationError(
                "start_date must be on or before end_date."
            )
        return attrs


class MoodFilterParamsSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=False)
    end_date   = serializers.DateField(required=False)
    context    = serializers.ChoiceField(
        choices=MoodLog.MoodContext.choices,
        required=False,
    )
    page_size  = serializers.IntegerField(min_value=1, max_value=100, default=30)

    def validate(self, attrs: dict) -> dict:
        start = attrs.get("start_date")
        end   = attrs.get("end_date")
        if start and end and start > end:
            raise serializers.ValidationError(
                "start_date must be on or before end_date."
            )
        return attrs