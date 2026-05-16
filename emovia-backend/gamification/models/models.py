"""
gamification/models/models.py

Engagement and recognition layer for the Emovia platform.

Design philosophy
-----------------
This is a mental health support platform. Gamification must reinforce
HEALTHY behaviours, not competitive ones:

  ✓ Consistency and showing up
  ✓ Quality time spent listening
  ✓ Peer reliability and availability
  ✓ Client engagement and self-care streaks
  ✗ Leaderboards (we don't rank peers against each other)
  ✗ Session-count racing (quality > quantity)
  ✗ Rating chasing (peers cannot see real-time ratings)

Models
------
  BadgeDefinition   — master catalogue of every achievable badge.
  UserBadge         — awarded instance (one per user per badge).
  MilestoneDefinition — threshold-based milestones (e.g. "10 sessions").
  UserMilestone     — reached milestone instance.
  UserStreak        — rolling daily streak tracker (per user, per streak type).
  XPEvent           — immutable XP ledger entry.
  UserLevel         — denormalised level + total XP cache per user.
  GamificationSummary — read-only view model (not a DB table) used by the API.

Architecture
------------
  All writes go through gamification.services.award_service. Views and
  other apps NEVER write to these models directly — they call:

    from gamification.services import process_session_completed
    from gamification.services import process_peer_availability_changed
    etc.

  Award evaluation is async (Celery) so it never blocks a session flow.
  The service is idempotent — safe to call twice for the same event.

  XP is the source of truth for levels. UserLevel is a denormalised cache
  that is rebuilt from XPEvent on demand by recompute_user_level().

  Badges are awarded at most once per user (unique_together enforced).
  Milestones are awarded at most once per user per milestone definition.

Design principles
-----------------
  - UUIDs as PKs.
  - All timestamps UTC.
  - Never expose XP totals or badge counts in competitive contexts.
  - Badge icons are CDN URL strings — not stored in DB as BLOBs.
  - Role-aware: some badges are peer-only, some client-only, some shared.
"""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class BadgeCategory(models.TextChoices):
    # Peer-specific
    PEER_SESSIONS       = "peer_sessions",       _("Sessions Completed")
    PEER_HOURS          = "peer_hours",          _("Hours of Support")
    PEER_AVAILABILITY   = "peer_availability",   _("Availability Streak")
    PEER_QUALITY        = "peer_quality",        _("Quality & Care")
    PEER_SPECIALISATION = "peer_specialisation", _("Topic Specialisation")
    PEER_MILESTONE      = "peer_milestone",      _("Career Milestone")

    # Client-specific
    CLIENT_ENGAGEMENT   = "client_engagement",   _("Engagement")
    CLIENT_CONSISTENCY  = "client_consistency",  _("Consistency")
    CLIENT_SELF_CARE    = "client_self_care",    _("Self-Care Journey")

    # Shared
    COMMUNITY           = "community",           _("Community")
    PLATFORM            = "platform",            _("Platform")


class BadgeRarity(models.TextChoices):
    COMMON    = "common",    _("Common")
    UNCOMMON  = "uncommon",  _("Uncommon")
    RARE      = "rare",      _("Rare")
    LEGENDARY = "legendary", _("Legendary")


class BadgeRole(models.TextChoices):
    PEER   = "peer",   _("Peer only")
    CLIENT = "client", _("Client only")
    ANY    = "any",    _("Any role")


class StreakType(models.TextChoices):
    PEER_DAILY_AVAILABILITY = "peer_daily_availability", _("Peer: daily availability")
    CLIENT_WEEKLY_SESSION   = "client_weekly_session",   _("Client: weekly session")
    CLIENT_DAILY_JOURNAL    = "client_daily_journal",    _("Client: daily journal")


class XPEventType(models.TextChoices):
    # Peer
    SESSION_COMPLETED        = "session_completed",        _("Session completed")
    SESSION_HIGHLY_RATED     = "session_highly_rated",     _("Session rated 5★")
    AVAILABILITY_STREAK      = "availability_streak",      _("Availability streak bonus")
    FIRST_SESSION            = "first_session",            _("First session ever")
    PEER_MILESTONE_BONUS     = "peer_milestone_bonus",     _("Milestone bonus")
    TRAINING_COMPLETED       = "training_completed",       _("Training module completed")
    BADGE_AWARDED            = "badge_awarded",            _("Badge earned")

    # Client
    SESSION_ATTENDED         = "session_attended",         _("Session attended")
    FEEDBACK_GIVEN           = "feedback_given",           _("Feedback submitted")
    WEEKLY_STREAK            = "weekly_streak",            _("Weekly session streak")
    FIRST_SESSION_CLIENT     = "first_session_client",     _("First session booked")
    CLIENT_MILESTONE_BONUS   = "client_milestone_bonus",   _("Milestone bonus")

    # Shared
    EMAIL_VERIFIED           = "email_verified",           _("Email verified")
    PROFILE_COMPLETED        = "profile_completed",        _("Profile completed")
    ONBOARDING_COMPLETED     = "onboarding_completed",     _("Onboarding completed")


class MilestoneType(models.TextChoices):
    # Peer milestones
    PEER_SESSION_COUNT  = "peer_session_count",  _("Peer: total sessions")
    PEER_HOUR_COUNT     = "peer_hour_count",     _("Peer: total hours supported")
    PEER_RATING_AVERAGE = "peer_rating_average", _("Peer: average rating threshold")
    PEER_STREAK_DAYS    = "peer_streak_days",    _("Peer: consecutive availability days")

    # Client milestones
    CLIENT_SESSION_COUNT = "client_session_count", _("Client: total sessions")
    CLIENT_WEEK_STREAK   = "client_week_streak",   _("Client: consecutive weeks")

    # Shared
    XP_TOTAL             = "xp_total",            _("Total XP accumulated")


# ---------------------------------------------------------------------------
# Badge definition catalogue
# ---------------------------------------------------------------------------

class BadgeDefinition(models.Model):
    """
    Master catalogue entry for a badge type.

    badge_key is the stable programmatic identifier used in code to
    reference a specific badge.  It never changes after creation.

    threshold_value is the numeric trigger for auto-evaluation:
      - For session-count badges: number of sessions required.
      - For streak badges: number of consecutive days required.
      - For hour badges: number of hours required.
      - For manual/staff-awarded badges: 0 (not auto-evaluated).

    is_auto_awarded = True means the award_service evaluates this badge
    automatically on each relevant event.  False means staff/admin awards it.

    xp_reward is the XP granted to the user when this badge is first awarded.
    """

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    badge_key   = models.CharField(
        max_length=60, unique=True, db_index=True,
        help_text=_("Stable programmatic identifier, e.g. 'peer_first_session'."),
    )
    name        = models.CharField(max_length=120)
    description = models.TextField(max_length=500)
    category    = models.CharField(max_length=30, choices=BadgeCategory.choices, db_index=True)
    rarity      = models.CharField(max_length=15, choices=BadgeRarity.choices, default=BadgeRarity.COMMON)
    role        = models.CharField(
        max_length=10, choices=BadgeRole.choices, default=BadgeRole.ANY,
        help_text=_("Which user role can earn this badge."),
    )

    # Visual
    icon_url    = models.URLField(blank=True, help_text=_("CDN URL for the badge icon SVG/PNG."))
    icon_emoji  = models.CharField(max_length=10, blank=True, help_text=_("Fallback emoji icon."))
    color_hex   = models.CharField(
        max_length=7, default="#6C63FF",
        help_text=_("Brand accent colour for the badge card (hex)."),
    )

    # Award logic
    is_auto_awarded   = models.BooleanField(default=True)
    threshold_value   = models.FloatField(
        default=0,
        help_text=_("Numeric trigger for auto-award evaluation."),
    )
    xp_reward         = models.PositiveIntegerField(default=50)

    # Ordering / display
    sort_order  = models.PositiveSmallIntegerField(default=0)
    is_active   = models.BooleanField(default=True, db_index=True)
    is_hidden   = models.BooleanField(
        default=False,
        help_text=_("Hidden badges are secret — not shown until earned."),
    )

    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("badge definition")
        verbose_name_plural = _("badge definitions")
        ordering            = ["category", "sort_order", "name"]
        indexes = [
            models.Index(fields=["category", "role", "is_active"]),
            models.Index(fields=["is_auto_awarded", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"[{self.rarity.upper()}] {self.name} ({self.badge_key})"


# ---------------------------------------------------------------------------
# Awarded badge instance
# ---------------------------------------------------------------------------

class UserBadge(models.Model):
    """
    A badge awarded to a specific user.

    Each (user, badge) pair is unique — badges are earned once.
    awarded_for_session links to the MatchSession UUID that triggered
    the award (for peer session-count badges).

    notified = True once the WebSocket / push notification has been sent.
    """

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user             = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "badges",
        db_index     = True,
    )
    badge            = models.ForeignKey(
        BadgeDefinition,
        on_delete    = models.PROTECT,
        related_name = "awarded_instances",
    )

    awarded_at       = models.DateTimeField(default=timezone.now, db_index=True)
    awarded_for_session = models.UUIDField(
        null=True, blank=True,
        help_text=_("MatchSession UUID that triggered this award."),
    )
    awarded_by       = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "badges_awarded",
        help_text    = _("Staff member who manually awarded this badge, if applicable."),
    )

    notified         = models.BooleanField(default=False, db_index=True)

    class Meta:
        verbose_name        = _("user badge")
        verbose_name_plural = _("user badges")
        unique_together     = [("user", "badge")]
        ordering            = ["-awarded_at"]
        indexes = [
            models.Index(fields=["user", "awarded_at"]),
            models.Index(fields=["notified"]),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} earned '{self.badge.name}' @ {self.awarded_at:%Y-%m-%d}"


# ---------------------------------------------------------------------------
# Milestone definition catalogue
# ---------------------------------------------------------------------------

class MilestoneDefinition(models.Model):
    """
    A threshold-based milestone (e.g. "50 sessions completed as a peer").

    milestone_type determines which counter is evaluated against
    threshold_value.  Multiple milestones of the same type are allowed
    (e.g. 10 sessions, 50 sessions, 100 sessions milestones).

    linked_badge is optionally set so reaching a milestone simultaneously
    awards a badge — the award_service handles the coordination.
    """

    id              = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    milestone_key   = models.CharField(max_length=80, unique=True, db_index=True)
    name            = models.CharField(max_length=120)
    description     = models.TextField(max_length=500)
    milestone_type  = models.CharField(max_length=30, choices=MilestoneType.choices, db_index=True)
    role            = models.CharField(max_length=10, choices=BadgeRole.choices, default=BadgeRole.ANY)
    threshold_value = models.FloatField()
    xp_reward       = models.PositiveIntegerField(default=100)
    linked_badge    = models.ForeignKey(
        BadgeDefinition,
        on_delete    = models.SET_NULL,
        null         = True,
        blank        = True,
        related_name = "milestone_triggers",
        help_text    = _("Badge awarded simultaneously when this milestone is reached."),
    )
    sort_order      = models.PositiveSmallIntegerField(default=0)
    is_active       = models.BooleanField(default=True, db_index=True)
    created_at      = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = _("milestone definition")
        verbose_name_plural = _("milestone definitions")
        ordering            = ["milestone_type", "threshold_value"]
        indexes = [
            models.Index(fields=["milestone_type", "is_active"]),
            models.Index(fields=["role", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} (≥{self.threshold_value})"


# ---------------------------------------------------------------------------
# Reached milestone instance
# ---------------------------------------------------------------------------

class UserMilestone(models.Model):
    """
    A milestone reached by a specific user.

    One row per (user, milestone) — reached at most once.
    reached_value stores the actual counter value at the time of reaching
    (e.g. exactly 52 sessions when the 50-session milestone triggers).
    """

    id               = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user             = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "milestones",
        db_index     = True,
    )
    milestone        = models.ForeignKey(
        MilestoneDefinition,
        on_delete    = models.PROTECT,
        related_name = "reached_instances",
    )
    reached_at       = models.DateTimeField(default=timezone.now, db_index=True)
    reached_value    = models.FloatField(
        help_text=_("Actual counter value when this milestone was triggered."),
    )
    notified         = models.BooleanField(default=False, db_index=True)

    class Meta:
        verbose_name        = _("user milestone")
        verbose_name_plural = _("user milestones")
        unique_together     = [("user", "milestone")]
        ordering            = ["-reached_at"]
        indexes = [
            models.Index(fields=["user", "reached_at"]),
            models.Index(fields=["notified"]),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} reached '{self.milestone.name}' @ {self.reached_at:%Y-%m-%d}"


# ---------------------------------------------------------------------------
# Streak tracker
# ---------------------------------------------------------------------------

class UserStreak(models.Model):
    """
    Tracks a rolling daily/weekly streak for a user.

    current_streak  — consecutive periods (days/weeks) without a break.
    longest_streak  — historical best.
    last_activity_date — the most recent date on which the streak criterion
                        was satisfied (used to detect breaks).

    Grace period: a streak is considered broken if last_activity_date is
    more than (grace_days) days ago.  The default grace is 1 day for daily
    streaks (so missing one day breaks it) and 7 days for weekly streaks.

    Streak evaluation is done by the award_service — never inline in a view.
    """

    id                  = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user                = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "streaks",
        db_index     = True,
    )
    streak_type         = models.CharField(max_length=30, choices=StreakType.choices, db_index=True)
    current_streak      = models.PositiveIntegerField(default=0)
    longest_streak      = models.PositiveIntegerField(default=0)
    last_activity_date  = models.DateField(null=True, blank=True)
    streak_started_at   = models.DateField(null=True, blank=True)

    # The streak is "active" if it hasn't broken yet.
    # Checked lazily on each event — not via a scheduled job.
    is_active           = models.BooleanField(default=False)

    updated_at          = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("user streak")
        verbose_name_plural = _("user streaks")
        unique_together     = [("user", "streak_type")]
        indexes = [
            models.Index(fields=["streak_type", "current_streak"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.user_id} | {self.streak_type} | "
            f"current={self.current_streak} longest={self.longest_streak}"
        )

    # ------------------------------------------------------------------
    # State helpers (called by award_service, not views)
    # ------------------------------------------------------------------

    def record_activity(self, activity_date) -> bool:
        """
        Record an activity for the given date and update the streak.

        Returns True if the streak incremented (new day counted),
        False if it was already counted for this date.

        Must be called inside a select_for_update() transaction by the service.
        """
        import datetime

        if isinstance(activity_date, datetime.datetime):
            activity_date = activity_date.date()

        if self.last_activity_date == activity_date:
            # Already counted today — idempotent.
            return False

        if self.last_activity_date is None:
            # First ever activity.
            self.current_streak     = 1
            self.longest_streak     = 1
            self.is_active          = True
            self.streak_started_at  = activity_date
        else:
            gap = (activity_date - self.last_activity_date).days
            if gap == 1:
                # Consecutive day — extend streak.
                self.current_streak += 1
                if self.current_streak > self.longest_streak:
                    self.longest_streak = self.current_streak
            elif gap > 1:
                # Break — reset streak.
                self.current_streak    = 1
                self.is_active         = True
                self.streak_started_at = activity_date
            else:
                # gap <= 0: backdated entry — ignore.
                return False

        self.last_activity_date = activity_date
        self.save(update_fields=[
            "current_streak", "longest_streak", "last_activity_date",
            "streak_started_at", "is_active", "updated_at",
        ])
        return True

    def check_and_break(self, as_of_date=None) -> bool:
        """
        If last_activity_date is more than grace_days ago, break the streak.

        Returns True if the streak was broken; False if it is still active.
        Called lazily on each event before recording new activity.
        """
        import datetime

        if not self.is_active or self.last_activity_date is None:
            return False

        as_of = as_of_date or timezone.now().date()
        gap   = (as_of - self.last_activity_date).days

        # Grace: daily streaks break after 2 days gap; weekly after 14.
        grace = 14 if self.streak_type == StreakType.CLIENT_WEEKLY_SESSION else 2
        if gap > grace:
            self.current_streak = 0
            self.is_active      = False
            self.save(update_fields=["current_streak", "is_active", "updated_at"])
            return True

        return False


# ---------------------------------------------------------------------------
# XP event ledger (immutable append-only)
# ---------------------------------------------------------------------------

class XPEvent(models.Model):
    """
    Immutable XP ledger entry.

    Every XP change is a new row — rows are never updated.
    UserLevel.total_xp is the denormalised sum of XPEvent.xp_delta for a user.

    xp_delta can be negative (future: XP decay for inactivity, but not
    implemented now — included for forward compatibility).

    reference_id stores the UUID of the triggering entity:
      - For SESSION_COMPLETED: the MatchSession UUID.
      - For BADGE_AWARDED: the UserBadge UUID.
      - For MILESTONE reached: the UserMilestone UUID.
    """

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user         = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "xp_events",
        db_index     = True,
    )
    event_type   = models.CharField(max_length=40, choices=XPEventType.choices, db_index=True)
    xp_delta     = models.IntegerField(help_text=_("XP granted (positive) or deducted (negative)."))
    description  = models.CharField(max_length=200, blank=True)
    reference_id = models.UUIDField(null=True, blank=True, db_index=True)
    occurred_at  = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name        = _("XP event")
        verbose_name_plural = _("XP events")
        ordering            = ["-occurred_at"]
        indexes = [
            models.Index(fields=["user", "occurred_at"]),
            models.Index(fields=["user", "event_type"]),
        ]

    def __str__(self) -> str:
        sign = "+" if self.xp_delta >= 0 else ""
        return f"{self.user_id} | {sign}{self.xp_delta} XP | {self.event_type}"


# ---------------------------------------------------------------------------
# User level (denormalised XP cache)
# ---------------------------------------------------------------------------

# Level thresholds: index = level, value = XP required to reach that level.
# Level 0 = new user.  Level 10 = maximum (no ceiling enforced in code).
LEVEL_THRESHOLDS: list[int] = [
    0,      # Level 0 — starting point
    100,    # Level 1
    300,    # Level 2
    600,    # Level 3
    1_000,  # Level 4
    1_600,  # Level 5
    2_500,  # Level 6
    4_000,  # Level 7
    6_000,  # Level 8
    9_000,  # Level 9
    13_000, # Level 10
]

LEVEL_NAMES: list[str] = [
    "Newcomer",
    "Listener",
    "Companion",
    "Supporter",
    "Advocate",
    "Mentor",
    "Guide",
    "Champion",
    "Pillar",
    "Guardian",
    "Beacon",
]


def level_for_xp(total_xp: int) -> int:
    """Return the level integer for a given total XP."""
    level = 0
    for i, threshold in enumerate(LEVEL_THRESHOLDS):
        if total_xp >= threshold:
            level = i
        else:
            break
    return level


def xp_for_next_level(current_level: int) -> int | None:
    """Return XP required for the next level, or None if at max."""
    next_level = current_level + 1
    if next_level < len(LEVEL_THRESHOLDS):
        return LEVEL_THRESHOLDS[next_level]
    return None


class UserLevel(models.Model):
    """
    Denormalised level cache per user.

    One row per user — upserted by the award_service after every XP grant.
    Never compute levels inline from raw XPEvent sums in views — always
    read from this table.

    level_name is derived from LEVEL_NAMES at save time.
    xp_to_next_level is precomputed for the frontend progress bar.
    """

    user              = models.OneToOneField(
        User,
        on_delete    = models.CASCADE,
        related_name = "level",
        primary_key  = True,
    )
    total_xp          = models.PositiveIntegerField(default=0, db_index=True)
    current_level     = models.PositiveSmallIntegerField(default=0)
    level_name        = models.CharField(max_length=30, default="Newcomer")
    xp_to_next_level  = models.PositiveIntegerField(
        null=True, blank=True,
        help_text=_("XP needed to reach the next level. Null if at max level."),
    )
    leveled_up_at     = models.DateTimeField(null=True, blank=True)
    updated_at        = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("user level")
        verbose_name_plural = _("user levels")

    def __str__(self) -> str:
        return f"{self.user_id} | Level {self.current_level} ({self.level_name}) | {self.total_xp} XP"

    def recalculate(self, new_total_xp: int) -> bool:
        """
        Recalculate level from new total XP.

        Returns True if the user leveled up (useful for sending
        a congratulations notification).

        Must be called after XPEvent rows are committed.
        """
        old_level        = self.current_level
        new_level        = level_for_xp(new_total_xp)
        self.total_xp    = new_total_xp
        self.current_level = new_level
        self.level_name  = LEVEL_NAMES[new_level] if new_level < len(LEVEL_NAMES) else LEVEL_NAMES[-1]
        self.xp_to_next_level = xp_for_next_level(new_level)

        leveled_up = new_level > old_level
        if leveled_up:
            self.leveled_up_at = timezone.now()

        self.save(update_fields=[
            "total_xp", "current_level", "level_name",
            "xp_to_next_level", "leveled_up_at", "updated_at",
        ])
        return leveled_up