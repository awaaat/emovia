"""
journal/models/models.py

Private reflective journalling module for the Emovia platform.

Architecture
------------
The journal is a CLIENT-ONLY feature. Peers do not have journal access.
All journal data is strictly private — never exposed to peers, staff,
or other clients. Even admin users access journal data only through
explicit data-export requests (GDPR Article 20) handled separately.

Design philosophy
-----------------
This is a mental health platform. The journal must feel SAFE:
  - No sharing, no social features.
  - No mood "score" leaderboards or peer comparisons.
  - Entries are soft-deleted, never hard-deleted, until account deletion.
  - AI reflection (if enabled) is strictly opt-in per entry.
  - Tags and moods are client-defined, not platform-imposed.

Models
------
  JournalEntry        — one rich-text entry per session.
  JournalTag          — client-defined tags (reusable across entries).
  EntryTag            — M2M bridge between JournalEntry and JournalTag.
  MoodLog             — discrete mood check-in (optional, per entry or standalone).
  JournalPrompt       — curated reflection prompts shown to clients.
  EntryPromptUsage    — which prompts were used in which entries.
  JournalSettings     — per-client preferences (reminder time, AI reflection, etc.).
  JournalStreak       — running daily write streak (separate from gamification).

Design principles
-----------------
  - UUIDs as PKs.
  - All timestamps UTC.
  - Soft-delete on entries: content is blanked, metadata kept.
  - word_count is computed on save (service layer) — NOT stored as a column
    that could drift. Stored here as a cache only.
  - ai_reflection is stored separately from user content — can be purged
    independently if the user opts out.
  - Mood values are integers 1–10; display mapping is in serializers.
  - All FK to User use SET_NULL + filter deleted_at so orphaned entries
    survive account anonymisation without losing statistical aggregates.
"""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class EntryVisibility(models.TextChoices):
    PRIVATE = "private", _("Private — only me")
    # Future: COUNSELLOR = "counsellor", _("Shared with my counsellor")
    # Not implemented now — kept here as a documented intent placeholder.


class MoodLabel(models.TextChoices):
    """
    10-point hedonic scale. Labels are intentionally non-clinical.
    The numeric value (1–10) is stored in MoodLog.mood_score.
    """
    OVERWHELMED  = "overwhelmed",  _("Overwhelmed")
    VERY_LOW     = "very_low",     _("Very low")
    LOW          = "low",          _("Low")
    UNSETTLED    = "unsettled",    _("Unsettled")
    NEUTRAL      = "neutral",      _("Neutral")
    OKAY         = "okay",         _("Okay")
    DECENT       = "decent",       _("Decent")
    GOOD         = "good",         _("Good")
    GREAT        = "great",        _("Great")
    THRIVING     = "thriving",     _("Thriving")


# Mapping from MoodLabel → numeric score (1-10) used by the service layer.
MOOD_SCORE_MAP: dict[str, int] = {
    MoodLabel.OVERWHELMED: 1,
    MoodLabel.VERY_LOW:    2,
    MoodLabel.LOW:         3,
    MoodLabel.UNSETTLED:   4,
    MoodLabel.NEUTRAL:     5,
    MoodLabel.OKAY:        6,
    MoodLabel.DECENT:      7,
    MoodLabel.GOOD:        8,
    MoodLabel.GREAT:       9,
    MoodLabel.THRIVING:    10,
}


class PromptCategory(models.TextChoices):
    REFLECTION   = "reflection",   _("Reflection")
    GRATITUDE    = "gratitude",    _("Gratitude")
    GROWTH       = "growth",       _("Growth")
    EMOTION      = "emotion",      _("Emotion processing")
    RELATIONSHIP = "relationship", _("Relationships")
    SELF_CARE    = "self_care",    _("Self-care")
    GOAL_SETTING = "goal_setting", _("Goal setting")
    CRISIS       = "crisis",       _("Difficult day")


# ---------------------------------------------------------------------------
# Journal Settings  (one per client)
# ---------------------------------------------------------------------------

class JournalSettings(models.Model):
    """
    Per-client journal configuration.

    Created lazily the first time a client accesses the journal — NOT
    pre-seeded for every user (avoid bloat for users who never journal).

    ai_reflection_enabled
    ---------------------
    When True, the AI reflection service may generate a supportive
    reflection paragraph for entries the client explicitly requests one for.
    Off by default — this must be a deliberate opt-in.

    reminder_time / reminder_days
    -----------------------------
    Local time and day-of-week bitmask for daily write reminders.
    0b0000001 = Monday, 0b1000000 = Sunday, 0b1111111 = every day.
    Null/0 = reminders disabled.

    streak_goal
    -----------
    Client-defined daily streak target (1–365). Default 7. Used for
    the "streak goal" progress bar on the journal home screen.
    """

    client = models.OneToOneField(
        User,
        on_delete    = models.CASCADE,
        related_name = "journal_settings",
        primary_key  = True,
    )

    # AI features
    ai_reflection_enabled = models.BooleanField(
        default=False,
        help_text=_(
            "When enabled, the client can request an AI-generated supportive "
            "reflection on a per-entry basis. Opt-in only."
        ),
    )

    # Reminders
    reminder_time = models.TimeField(
        null=True, blank=True,
        help_text=_("Local time to send the daily reminder notification. Null = disabled."),
    )
    reminder_days = models.PositiveSmallIntegerField(
        default=0,
        help_text=_(
            "Bitmask of days for reminders. "
            "Bit 0 = Monday … Bit 6 = Sunday. 0 = no reminders."
        ),
    )

    # Streak
    streak_goal = models.PositiveSmallIntegerField(
        default=7,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text=_("Client-defined target for their daily journalling streak."),
    )

    # Display
    default_prompt_category = models.CharField(
        max_length=20,
        choices=PromptCategory.choices,
        blank=True,
        help_text=_("Preferred prompt category for the daily prompt picker."),
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("journal settings")
        verbose_name_plural = _("journal settings")

    def __str__(self) -> str:
        return f"JournalSettings for {self.client_id}"

    def reminder_days_list(self) -> list[str]:
        """Return the list of weekday names for which reminders are active."""
        days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return [
            day for i, day in enumerate(days)
            if self.reminder_days & (1 << i)
        ]


# ---------------------------------------------------------------------------
# Journal Tag  (client-defined, reusable)
# ---------------------------------------------------------------------------

class JournalTag(models.Model):
    """
    Client-defined label that can be applied to multiple entries.

    Tags are scoped to the client — they cannot see or use other
    clients' tags.  The (client, name) pair is unique.

    color_hex is an optional hex colour for the tag chip in the UI.
    Defaults to the brand accent colour.
    """

    id     = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "journal_tags",
        db_index     = True,
    )
    name      = models.CharField(max_length=50)
    color_hex = models.CharField(
        max_length=7, default="#6C63FF",
        help_text=_("Hex colour for the tag chip."),
    )
    is_archived = models.BooleanField(
        default=False,
        help_text=_("Archived tags are hidden from the tag picker but kept for historical entries."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("journal tag")
        verbose_name_plural = _("journal tags")
        unique_together     = [("client", "name")]
        ordering            = ["name"]
        indexes = [
            models.Index(fields=["client", "is_archived"]),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} / #{self.name}"


# ---------------------------------------------------------------------------
# Journal Entry  (core record)
# ---------------------------------------------------------------------------

class JournalEntry(models.Model):
    """
    A single journal entry.

    Content is stored as rich text (the client app sends Markdown or
    plain text). The `body` field stores the raw input; a rendered HTML
    version is NOT stored here — it is rendered client-side.

    Soft-delete pattern
    -------------------
    When `soft_deleted_at` is set, `body` and `ai_reflection` are blanked
    (privacy purge) but the row itself survives for aggregate accuracy
    (streak calculations, word count totals, mood trend data).

    ai_reflection
    -------------
    Populated only when the client explicitly requests it AND
    JournalSettings.ai_reflection_enabled is True. The reflection is
    generated asynchronously by a Celery task. It is a separate field
    so it can be purged independently (user disables AI features →
    reflections are blanked on next save, content untouched).

    linked_session
    --------------
    Optional link to the MatchSession this entry was written after.
    Enables the "after session" prompt flow.

    word_count
    ----------
    Approximate word count computed by the service layer on save.
    Used for the "writing stats" panel. Not authoritative.
    """

    id     = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "journal_entries",
        db_index     = True,
    )

    # Content
    title          = models.CharField(max_length=200, blank=True)
    body           = models.TextField()
    ai_reflection  = models.TextField(
        blank=True,
        help_text=_(
            "AI-generated supportive reflection. Populated only on explicit "
            "client request when AI features are enabled."
        ),
    )

    # Metadata
    visibility = models.CharField(
        max_length=15,
        choices=EntryVisibility.choices,
        default=EntryVisibility.PRIVATE,
    )
    word_count  = models.PositiveIntegerField(default=0)

    # Optional session linkage
    linked_session_id = models.UUIDField(
        null=True, blank=True, db_index=True,
        help_text=_("UUID of the MatchSession this entry was written in relation to."),
    )

    # Prompt that seeded this entry (nullable — entries can be free-form)
    used_prompt = models.ForeignKey(
        "JournalPrompt",
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "entries",
        help_text    = _("Prompt that was displayed when this entry was started."),
    )

    # AI state
    ai_reflection_requested = models.BooleanField(
        default=False,
        help_text=_("True once the client has requested an AI reflection for this entry."),
    )
    ai_reflection_at = models.DateTimeField(
        null=True, blank=True,
        help_text=_("When the AI reflection was generated."),
    )

    # Soft-delete
    soft_deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    # Timestamps
    written_at = models.DateTimeField(
        default=timezone.now, db_index=True,
        help_text=_(
            "When the entry was written. Defaults to now but the client can "
            "backdate within a 24-hour window (for entries written offline)."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("journal entry")
        verbose_name_plural = _("journal entries")
        ordering            = ["-written_at"]
        indexes = [
            models.Index(fields=["client", "written_at"]),
            models.Index(fields=["client", "soft_deleted_at"]),
            models.Index(fields=["linked_session_id"]),
            models.Index(fields=["client", "ai_reflection_requested"]),
        ]

    def __str__(self) -> str:
        date = self.written_at.strftime("%Y-%m-%d") if self.written_at else "?"
        title = self.title or "(untitled)"
        return f"[{date}] {title} — client={self.client_id}"

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def is_deleted(self) -> bool:
        return self.soft_deleted_at is not None

    @property
    def has_ai_reflection(self) -> bool:
        return bool(self.ai_reflection)

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def soft_delete(self) -> None:
        """
        Soft-delete: blank sensitive content, keep aggregate metadata.
        Called by the service layer — never by views directly.
        """
        self.soft_deleted_at = timezone.now()
        self.body             = ""
        self.ai_reflection    = ""
        self.title            = ""
        self.save(update_fields=[
            "soft_deleted_at", "body", "ai_reflection", "title", "updated_at",
        ])

    def clear_ai_reflection(self) -> None:
        """Purge the AI reflection without touching the user's content."""
        self.ai_reflection           = ""
        self.ai_reflection_requested = False
        self.ai_reflection_at        = None
        self.save(update_fields=[
            "ai_reflection", "ai_reflection_requested", "ai_reflection_at", "updated_at",
        ])


# ---------------------------------------------------------------------------
# Entry Tag  (M2M bridge)
# ---------------------------------------------------------------------------

class EntryTag(models.Model):
    """
    Associates a JournalEntry with a JournalTag.

    Using an explicit through model (rather than ManyToManyField) so we
    can attach metadata to the association in future without a migration.
    """

    id      = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry   = models.ForeignKey(
        JournalEntry,
        on_delete    = models.CASCADE,
        related_name = "entry_tags",
    )
    tag     = models.ForeignKey(
        JournalTag,
        on_delete    = models.CASCADE,
        related_name = "entry_tags",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = _("entry tag")
        verbose_name_plural = _("entry tags")
        unique_together     = [("entry", "tag")]
        indexes = [
            models.Index(fields=["entry"]),
            models.Index(fields=["tag"]),
        ]

    def __str__(self) -> str:
        return f"{self.entry_id} → #{self.tag.name}"


# ---------------------------------------------------------------------------
# Mood Log  (standalone or linked to an entry)
# ---------------------------------------------------------------------------

class MoodLog(models.Model):
    """
    A discrete mood check-in.

    Can be standalone (logged independently of a journal entry) or
    linked to a specific JournalEntry via `entry`.

    mood_score  : integer 1–10 (see MOOD_SCORE_MAP).
    mood_label  : TextChoices display value — stored alongside the score
                  so the score→label mapping can evolve without breaking history.
    energy_level: optional 1–10 energy rating orthogonal to mood.
    note        : short free-text annotation (≤500 chars).

    context     : what was happening when the mood was logged.
                  Enum keeps it structured for analytics.
    """

    class MoodContext(models.TextChoices):
        MORNING          = "morning",          _("Morning check-in")
        AFTER_SESSION    = "after_session",    _("After a support session")
        AFTER_JOURNALING = "after_journaling", _("After journalling")
        MIDDAY           = "midday",           _("Midday check-in")
        EVENING          = "evening",          _("Evening check-in")
        RANDOM           = "random",           _("Random check-in")

    id     = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "mood_logs",
        db_index     = True,
    )

    # Link to entry (optional — standalone mood logs have entry=None)
    entry = models.ForeignKey(
        JournalEntry,
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "mood_logs",
        help_text    = _("Journal entry this mood was logged alongside, if any."),
    )

    mood_score  = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    mood_label  = models.CharField(
        max_length=15,
        choices=MoodLabel.choices,
        blank=True,
        help_text=_("Denormalised label matching mood_score at the time of logging."),
    )
    energy_level = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    context = models.CharField(
        max_length=20,
        choices=MoodContext.choices,
        default=MoodContext.RANDOM,
    )
    note = models.CharField(
        max_length=500, blank=True,
        help_text=_("Short annotation for the mood log."),
    )

    logged_at  = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = _("mood log")
        verbose_name_plural = _("mood logs")
        ordering            = ["-logged_at"]
        indexes = [
            models.Index(fields=["client", "logged_at"]),
            models.Index(fields=["client", "mood_score"]),
            models.Index(fields=["entry"]),
        ]

    def __str__(self) -> str:
        label = self.mood_label or str(self.mood_score)
        date  = self.logged_at.strftime("%Y-%m-%d %H:%M") if self.logged_at else "?"
        return f"Mood({label}) client={self.client_id} @ {date}"


# ---------------------------------------------------------------------------
# Journal Prompt  (curated by staff)
# ---------------------------------------------------------------------------

class JournalPrompt(models.Model):
    """
    A curated reflection prompt displayed to clients to seed journal entries.

    Prompts are staff-authored and tagged by category. They are shown
    to clients via a daily prompt picker or in context after a session.

    is_active   : inactive prompts are hidden from the picker.
    is_featured : shown on the home screen above other prompts.
    for_after_session : shown specifically in the "post-session journal" flow.
    """

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    text        = models.TextField(
        max_length=500,
        help_text=_("The prompt text shown to the client."),
    )
    category    = models.CharField(
        max_length=20,
        choices=PromptCategory.choices,
        db_index=True,
    )
    is_active        = models.BooleanField(default=True, db_index=True)
    is_featured      = models.BooleanField(
        default=False,
        help_text=_("Feature this prompt on the journal home screen."),
    )
    for_after_session = models.BooleanField(
        default=False,
        help_text=_("Show in the post-session journal flow."),
        db_index=True,
    )

    sort_order  = models.PositiveSmallIntegerField(default=0)
    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("journal prompt")
        verbose_name_plural = _("journal prompts")
        ordering            = ["category", "sort_order", "created_at"]
        indexes = [
            models.Index(fields=["category", "is_active"]),
            models.Index(fields=["is_featured", "is_active"]),
            models.Index(fields=["for_after_session", "is_active"]),
        ]

    def __str__(self) -> str:
        snip = (self.text[:60] + "…") if len(self.text) > 60 else self.text
        return f"[{self.category}] {snip}"


# ---------------------------------------------------------------------------
# Journal Streak
# ---------------------------------------------------------------------------

class JournalStreak(models.Model):
    """
    Daily journalling streak tracker (separate from gamification streaks).

    Uses the same logic as gamification.UserStreak but is managed by the
    journal service to keep the journal app self-contained.

    One row per client. Updated by the journal service whenever an entry
    is saved (created or updated on a new calendar date).

    last_entry_date is compared against the current date:
      - gap == 0 : already wrote today, no increment needed.
      - gap == 1 : consecutive day — increment.
      - gap >  1 : streak broken — reset to 1.

    Grace period: one missed day is forgiven IF the client has
    ai_reflection_enabled and has at least one mood log for the missed day.
    (This is a design decision — it rewards engagement beyond raw writing.)
    Not implemented here — noted as a future enhancement.
    """

    client          = models.OneToOneField(
        User,
        on_delete    = models.CASCADE,
        related_name = "journal_streak",
        primary_key  = True,
    )
    current_streak  = models.PositiveIntegerField(default=0)
    longest_streak  = models.PositiveIntegerField(default=0)
    last_entry_date = models.DateField(null=True, blank=True)
    streak_started  = models.DateField(null=True, blank=True)
    total_entries   = models.PositiveIntegerField(default=0)
    total_words     = models.PositiveBigIntegerField(default=0)
    updated_at      = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("journal streak")
        verbose_name_plural = _("journal streaks")

    def __str__(self) -> str:
        return (
            f"JournalStreak({self.client_id}) "
            f"current={self.current_streak} "
            f"longest={self.longest_streak}"
        )

    def record_entry(self, entry_date=None) -> bool:
        """
        Update the streak for the given date.

        Returns True if the streak incremented, False if already counted
        for this date or if the entry is backdated beyond yesterday.

        MUST be called inside a select_for_update() transaction block.
        """
        import datetime
        today = entry_date or timezone.now().date()

        if isinstance(today, timezone.datetime):
            today = today.date()

        if self.last_entry_date == today:
            # Already wrote today — idempotent.
            return False

        if self.last_entry_date is None:
            # First ever entry.
            self.current_streak = 1
            self.longest_streak = 1
            self.streak_started = today
        else:
            gap = (today - self.last_entry_date).days
            if gap == 1:
                self.current_streak += 1
                if self.current_streak > self.longest_streak:
                    self.longest_streak = self.current_streak
            elif gap > 1:
                # Streak broken — reset.
                self.current_streak = 1
                self.streak_started = today
            else:
                # Backdated beyond yesterday — ignore for streak purposes.
                return False

        self.last_entry_date = today
        self.save(update_fields=[
            "current_streak", "longest_streak",
            "last_entry_date", "streak_started", "updated_at",
        ])
        return True

    def break_if_stale(self, as_of=None) -> bool:
        """
        Break the streak if last_entry_date is more than 1 day ago.
        Returns True if the streak was broken.
        """
        if self.current_streak == 0 or self.last_entry_date is None:
            return False

        today = (as_of or timezone.now().date())
        gap   = (today - self.last_entry_date).days

        if gap > 1:
            self.current_streak = 0
            self.streak_started = None
            self.save(update_fields=["current_streak", "streak_started", "updated_at"])
            return True

        return False