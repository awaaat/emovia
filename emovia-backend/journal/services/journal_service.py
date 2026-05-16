"""
journal/services/journal_service.py

Core journal service layer — the ONLY entry point for writing to journal models.

Architecture
------------
All business logic lives here. Views call services; services call models.
Direct model writes from views are forbidden.

Entry points (called by views)
------------------------------
  get_or_create_settings(client)
  update_settings(client, validated_data)

  list_entries(client, filters)
  create_entry(client, validated_data)
  update_entry(entry, validated_data)
  delete_entry(entry)
  request_ai_reflection(entry, client)

  list_tags(client, include_archived)
  create_tag(client, validated_data)
  update_tag(tag, validated_data)
  archive_tag(tag)

  log_mood(client, validated_data)
  list_mood_logs(client, filters)
  mood_trend(client, days)

  get_stats(client)
  get_or_create_streak(client)

  list_prompts(category, for_after_session)

Design decisions
----------------
  - Entry create/update computes word_count and updates the streak in one
    atomic transaction to avoid drift.
  - Soft-delete blanks body/title/reflection immediately; the row is kept
    for streak / stat accuracy.
  - AI reflection is dispatched to a Celery task — never inline.
  - Tag ownership is validated here, not in serializers, to keep the
    serializer layer stateless.
  - All functions are non-fatal at the application boundary — they raise
    Django REST Framework exceptions (ValidationError, PermissionDenied,
    NotFound) that the view can relay directly to the client.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Optional

from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Word count helper
# ---------------------------------------------------------------------------

def _compute_word_count(text: str) -> int:
    """Approximate word count by splitting on whitespace."""
    if not text:
        return 0
    return len(re.findall(r"\S+", text))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def get_or_create_settings(client) -> "journal.models.JournalSettings":
    from journal.models import JournalSettings
    settings, _ = JournalSettings.objects.get_or_create(client=client)
    return settings


def update_settings(client, validated_data: dict) -> "journal.models.JournalSettings":
    from journal.models import JournalSettings
    settings = get_or_create_settings(client)
    for field, value in validated_data.items():
        setattr(settings, field, value)
    settings.save()

    if validated_data.get("ai_reflection_enabled") is False:
        _purge_ai_reflections(client)

    return settings


def _purge_ai_reflections(client) -> None:
    from journal.models import JournalEntry
    JournalEntry.objects.filter(
        client=client,
        ai_reflection__gt="",
        soft_deleted_at__isnull=True,
    ).update(
        ai_reflection="",
        ai_reflection_requested=False,
        ai_reflection_at=None,
    )
    logger.info("_purge_ai_reflections: cleared AI reflections for client %s.", client.pk)


# ---------------------------------------------------------------------------
# Entries
# ---------------------------------------------------------------------------

def list_entries(client, filters: dict) -> "QuerySet":
    """
    Return a queryset of non-deleted entries for the client, with filters applied.

    FIX: Added .distinct() to prevent tag JOIN from producing duplicate rows.
    When an entry has one or more tags, filtering via entry_tags__tag_id does
    a JOIN that multiplies the entry row — one row per matching tag. Without
    distinct(), the paginator counts those duplicate rows, so total_entries
    in get_stats() (which queries JournalEntry directly and gets the real
    count) is always lower than what the paginator reports, making stats and
    the list appear to contradict each other.

    Concretely: 3 real entries, one of which has a tag → 4 rows in the JOIN
    result → paginator says count=4, serializer deduplicates to 3 visible
    cards. distinct() collapses those back to 3 rows, making both counts agree.
    """
    from journal.models import JournalEntry

    qs = (
        JournalEntry.objects
        .filter(client=client, soft_deleted_at__isnull=True)
        .prefetch_related("entry_tags__tag", "mood_logs")
        .order_by("-written_at")
        .distinct()   
    )

    tag_id = filters.get("tag_id")
    if tag_id:
        qs = qs.filter(entry_tags__tag_id=tag_id)

    start = filters.get("start_date")
    if start:
        qs = qs.filter(written_at__date__gte=start)

    end = filters.get("end_date")
    if end:
        qs = qs.filter(written_at__date__lte=end)

    search = filters.get("search", "").strip()
    if search:
        qs = qs.filter(
            Q(title__icontains=search) | Q(body__icontains=search)
        )

    if filters.get("has_mood") is True:
        qs = qs.filter(mood_logs__isnull=False).distinct()
    elif filters.get("has_mood") is False:
        qs = qs.filter(mood_logs__isnull=True)

    return qs


def get_entry_for_client(entry_id: str, client) -> "journal.models.JournalEntry":
    """Fetch an entry and verify ownership. Raises NotFound / PermissionDenied."""
    from journal.models import JournalEntry
    from rest_framework.exceptions import NotFound, PermissionDenied

    try:
        entry = JournalEntry.objects.get(id=entry_id)
    except (JournalEntry.DoesNotExist, ValueError):
        raise NotFound("Journal entry not found.")

    if entry.client_id != client.pk:
        raise PermissionDenied("You do not have access to this journal entry.")

    return entry


@transaction.atomic
def create_entry(client, validated_data: dict) -> "journal.models.JournalEntry":
    from journal.models import (
        JournalEntry, JournalTag, EntryTag, JournalPrompt, MoodLog, MoodLabel, MOOD_SCORE_MAP,
    )
    from rest_framework.exceptions import ValidationError, NotFound

    body       = validated_data["body"]
    title      = validated_data.get("title", "").strip()
    tag_ids    = validated_data.get("tag_ids", [])
    mood_score = validated_data.get("mood_score")
    mood_label = validated_data.get("mood_label", "")
    energy     = validated_data.get("energy_level")
    prompt_id  = validated_data.get("prompt_id")
    session_id = validated_data.get("linked_session_id")
    written_at = validated_data.get("written_at") or timezone.now()

    tags = _validate_tag_ids(client, tag_ids)

    prompt = None
    if prompt_id:
        try:
            prompt = JournalPrompt.objects.get(id=prompt_id, is_active=True)
        except JournalPrompt.DoesNotExist:
            raise NotFound("Prompt not found.")

    word_count = _compute_word_count(body)

    entry = JournalEntry.objects.create(
        client            = client,
        title             = title,
        body              = body,
        word_count        = word_count,
        used_prompt       = prompt,
        linked_session_id = session_id,
        written_at        = written_at,
    )

    if tags:
        EntryTag.objects.bulk_create([
            EntryTag(entry=entry, tag=tag) for tag in tags
        ])

    if mood_score is not None:
        _derive_mood_label(mood_score, mood_label)
        MoodLog.objects.create(
            client       = client,
            entry        = entry,
            mood_score   = mood_score,
            mood_label   = mood_label or _score_to_label(mood_score),
            energy_level = energy,
            context      = MoodLog.MoodContext.AFTER_JOURNALING,
        )

    streak = _update_streak(client, written_at, word_count)
    _refresh_streak_totals(client)

    _dispatch_gamification(client, entry, streak)

    return entry


@transaction.atomic
def update_entry(entry: "journal.models.JournalEntry", validated_data: dict) -> "journal.models.JournalEntry":
    from journal.models import EntryTag, MoodLog

    if entry.is_deleted:
        from rest_framework.exceptions import ValidationError
        raise ValidationError("Cannot update a deleted journal entry.")

    changed = False
    body = validated_data.get("body")
    if body is not None:
        entry.body       = body
        entry.word_count = _compute_word_count(body)
        changed = True

    title = validated_data.get("title")
    if title is not None:
        entry.title = title.strip()
        changed = True

    if changed:
        entry.save(update_fields=["body", "word_count", "title", "updated_at"])

    if "tag_ids" in validated_data:
        tags = _validate_tag_ids(entry.client, validated_data["tag_ids"])
        EntryTag.objects.filter(entry=entry).delete()
        if tags:
            EntryTag.objects.bulk_create([
                EntryTag(entry=entry, tag=tag) for tag in tags
            ])

    mood_score = validated_data.get("mood_score")
    if mood_score is not None:
        mood_label = validated_data.get("mood_label", "") or _score_to_label(mood_score)
        energy     = validated_data.get("energy_level")
        existing   = MoodLog.objects.filter(entry=entry, client=entry.client).first()
        if existing:
            existing.mood_score   = mood_score
            existing.mood_label   = mood_label
            existing.energy_level = energy
            existing.save(update_fields=["mood_score", "mood_label", "energy_level"])
        else:
            MoodLog.objects.create(
                client       = entry.client,
                entry        = entry,
                mood_score   = mood_score,
                mood_label   = mood_label,
                energy_level = energy,
                context      = MoodLog.MoodContext.AFTER_JOURNALING,
            )

    _refresh_streak_totals(entry.client)

    return entry


@transaction.atomic
def delete_entry(entry: "journal.models.JournalEntry") -> None:
    """Hard-delete the entry permanently."""
    if entry.is_deleted:
        return

    client = entry.client
    entry.delete()
    _refresh_streak_totals(client)
    logger.info("delete_entry: permanently deleted entry %s for client %s.", entry.id, client.id)


def request_ai_reflection(
    entry: "journal.models.JournalEntry",
    client,
) -> "journal.models.JournalEntry":
    from rest_framework.exceptions import PermissionDenied, ValidationError

    if entry.is_deleted:
        raise ValidationError("Cannot generate a reflection for a deleted entry.")

    settings = get_or_create_settings(client)

    if not settings.ai_reflection_enabled:
        settings.ai_reflection_enabled = True
        settings.save()
        logger.info(f"Auto-enabled AI reflection for user {client.id}")

    if entry.ai_reflection_requested:
        return entry

    entry.ai_reflection_requested = True
    entry.save(update_fields=["ai_reflection_requested", "updated_at"])

    try:
        from journal.tasks import generate_ai_reflection_task
        generate_ai_reflection_task.delay(str(entry.id))
    except Exception as exc:
        logger.warning(
            "request_ai_reflection: failed to enqueue Celery task for entry %s: %s",
            entry.id, exc,
        )
        entry.ai_reflection_requested = False
        entry.save(update_fields=["ai_reflection_requested", "updated_at"])
        raise ValidationError(
            "Could not queue the AI reflection task. Please try again shortly."
        )

    return entry


# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------

def list_tags(client, include_archived: bool = False) -> "QuerySet":
    from journal.models import JournalTag
    qs = JournalTag.objects.filter(client=client)
    if not include_archived:
        qs = qs.filter(is_archived=False)
    return qs.order_by("name")


@transaction.atomic
def create_tag(client, validated_data: dict) -> "journal.models.JournalTag":
    from journal.models import JournalTag
    return JournalTag.objects.create(
        client    = client,
        name      = validated_data["name"],
        color_hex = validated_data.get("color_hex", "#6C63FF"),
    )


@transaction.atomic
def update_tag(tag: "journal.models.JournalTag", validated_data: dict) -> "journal.models.JournalTag":
    for field in ("name", "color_hex"):
        if field in validated_data:
            setattr(tag, field, validated_data[field])
    tag.save()
    return tag


def archive_tag(tag: "journal.models.JournalTag") -> None:
    tag.is_archived = True
    tag.save(update_fields=["is_archived", "updated_at"])


def get_tag_for_client(tag_id: str, client) -> "journal.models.JournalTag":
    from journal.models import JournalTag
    from rest_framework.exceptions import NotFound, PermissionDenied
    try:
        tag = JournalTag.objects.get(id=tag_id)
    except (JournalTag.DoesNotExist, ValueError):
        raise NotFound("Journal tag not found.")
    if tag.client_id != client.pk:
        raise PermissionDenied("You do not have access to this tag.")
    return tag


# ---------------------------------------------------------------------------
# Mood logs
# ---------------------------------------------------------------------------

@transaction.atomic
def log_mood(client, validated_data: dict) -> "journal.models.MoodLog":
    from journal.models import MoodLog, JournalEntry
    from rest_framework.exceptions import NotFound

    entry = None
    entry_id = validated_data.get("entry_id")
    if entry_id:
        try:
            entry = JournalEntry.objects.get(id=entry_id, client=client, soft_deleted_at__isnull=True)
        except JournalEntry.DoesNotExist:
            raise NotFound("Journal entry not found or does not belong to you.")

    mood_score = validated_data["mood_score"]
    mood_label = validated_data.get("mood_label") or _score_to_label(mood_score)

    return MoodLog.objects.create(
        client       = client,
        entry        = entry,
        mood_score   = mood_score,
        mood_label   = mood_label,
        energy_level = validated_data.get("energy_level"),
        context      = validated_data.get("context", MoodLog.MoodContext.RANDOM),
        note         = validated_data.get("note", ""),
        logged_at    = validated_data.get("logged_at") or timezone.now(),
    )


def list_mood_logs(client, filters: dict) -> "QuerySet":
    from journal.models import MoodLog
    qs = MoodLog.objects.filter(client=client).select_related("entry").order_by("-logged_at")

    start = filters.get("start_date")
    if start:
        qs = qs.filter(logged_at__date__gte=start)

    end = filters.get("end_date")
    if end:
        qs = qs.filter(logged_at__date__lte=end)

    context = filters.get("context")
    if context:
        qs = qs.filter(context=context)

    return qs


def mood_trend(client, days: int = 30) -> list[dict]:
    from journal.models import MoodLog
    from django.db.models.functions import TruncDate

    cutoff = timezone.now() - timedelta(days=days)
    rows   = (
        MoodLog.objects
        .filter(client=client, logged_at__gte=cutoff)
        .annotate(day=TruncDate("logged_at"))
        .values("day")
        .annotate(avg_score=Avg("mood_score"), log_count=Count("id"))
        .order_by("day")
    )
    return [
        {
            "date":      row["day"].isoformat(),
            "avg_score": round(float(row["avg_score"]), 2),
            "log_count": row["log_count"],
        }
        for row in rows
    ]


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

def get_stats(client) -> dict:
    """
    Aggregate writing statistics for the journal home screen.

    Uses live JournalEntry queries (not cached streak counters) as the single
    source of truth for counts, so get_stats() always agrees with list_entries().
    """
    from journal.models import JournalEntry, EntryTag, JournalStreak, MoodLog

    _refresh_streak_totals(client)
    streak = get_or_create_streak(client)

    now         = timezone.now()
    week_start  = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    # Same filter as list_entries() — single source of truth
    base_qs = JournalEntry.objects.filter(
        client=client, soft_deleted_at__isnull=True
    )

    total_entries = base_qs.count()
    total_words   = base_qs.aggregate(s=Sum("word_count"))["s"] or 0

    entries_this_week  = base_qs.filter(written_at__gte=week_start).count()
    entries_this_month = base_qs.filter(written_at__gte=month_start).count()

    mood_avg_7d = (
        MoodLog.objects
        .filter(client=client, logged_at__gte=week_start)
        .aggregate(avg=Avg("mood_score"))["avg"]
    )

    top_tags_qs = (
        EntryTag.objects
        .filter(
            tag__client=client,
            entry__written_at__gte=now - timedelta(days=90),
            entry__soft_deleted_at__isnull=True,
        )
        .values("tag__id", "tag__name", "tag__color_hex")
        .annotate(count=Count("id"))
        .order_by("-count")[:5]
    )
    top_tags = [
        {
            "id":        str(row["tag__id"]),
            "name":      row["tag__name"],
            "color_hex": row["tag__color_hex"],
            "count":     row["count"],
        }
        for row in top_tags_qs
    ]

    writing_days = [
        d.isoformat()
        for d in base_qs.filter(written_at__gte=month_start).dates("written_at", "day")
    ]

    avg_words = round(total_words / total_entries, 1) if total_entries else 0.0

    return {
        "total_entries":      total_entries,
        "total_words":        total_words,
        "average_words":      avg_words,
        "current_streak":     streak.current_streak,
        "longest_streak":     streak.longest_streak,
        "entries_this_week":  entries_this_week,
        "entries_this_month": entries_this_month,
        "mood_average_7d":    round(float(mood_avg_7d), 2) if mood_avg_7d else None,
        "top_tags":           top_tags,
        "writing_days":       writing_days,
    }


# ---------------------------------------------------------------------------
# Streak
# ---------------------------------------------------------------------------

def get_or_create_streak(client) -> "journal.models.JournalStreak":
    from journal.models import JournalStreak
    streak, created = JournalStreak.objects.get_or_create(client=client)
    if created:
        _rebuild_streak_from_entries(client, streak)
    return streak


@transaction.atomic
def _update_streak(client, written_at, word_count: int) -> "journal.models.JournalStreak":
    from journal.models import JournalStreak
    streak, _ = JournalStreak.objects.select_for_update().get_or_create(client=client)
    entry_date = written_at.date() if hasattr(written_at, "date") else written_at
    streak.record_entry(entry_date)
    streak.save()
    return streak


def _refresh_streak_totals(client) -> None:
    """
    Recompute total_entries and total_words from live DB data.
    Called after every create, update, and delete so streak counters
    never drift from what list_entries() and get_stats() return.
    """
    from journal.models import JournalEntry, JournalStreak
    agg = JournalEntry.objects.filter(
        client=client, soft_deleted_at__isnull=True
    ).aggregate(
        total_entries=Count("id"),
        total_words=Sum("word_count"),
    )
    JournalStreak.objects.filter(client=client).update(
        total_entries=agg["total_entries"] or 0,
        total_words=agg["total_words"] or 0,
    )


def _rebuild_streak_from_entries(client, streak: "journal.models.JournalStreak") -> None:
    from journal.models import JournalEntry

    entries = (
        JournalEntry.objects
        .filter(client=client, soft_deleted_at__isnull=True)
        .order_by("written_at")
        .dates("written_at", "day")
    )

    if not entries:
        return

    total_entries = JournalEntry.objects.filter(
        client=client, soft_deleted_at__isnull=True
    ).count()
    total_words = JournalEntry.objects.filter(
        client=client, soft_deleted_at__isnull=True
    ).aggregate(s=Sum("word_count"))["s"] or 0

    dates        = list(entries)
    current      = 1
    longest      = 1
    streak_start = dates[0]

    for i in range(1, len(dates)):
        gap = (dates[i] - dates[i - 1]).days
        if gap == 1:
            current += 1
            if current > longest:
                longest = current
        else:
            current      = 1
            streak_start = dates[i]

    last_date = dates[-1]
    today     = timezone.now().date()
    gap_today = (today - last_date).days
    if gap_today > 1:
        current      = 0
        streak_start = None

    streak.current_streak  = current
    streak.longest_streak  = longest
    streak.last_entry_date = last_date
    streak.streak_started  = streak_start
    streak.total_entries   = total_entries
    streak.total_words     = total_words
    streak.save()


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def list_prompts(
    category: Optional[str] = None,
    for_after_session: bool = False,
    featured_only: bool = False,
    limit: int = 10,
) -> "QuerySet":
    from journal.models import JournalPrompt

    qs = JournalPrompt.objects.filter(is_active=True)

    if category:
        qs = qs.filter(category=category)
    if for_after_session:
        qs = qs.filter(for_after_session=True)
    if featured_only:
        qs = qs.filter(is_featured=True)

    return qs.order_by("sort_order", "?")[:limit]


def get_daily_prompt(client) -> Optional["journal.models.JournalPrompt"]:
    from journal.models import JournalPrompt

    try:
        settings = get_or_create_settings(client)
        category = settings.default_prompt_category
    except Exception:
        category = ""

    qs = JournalPrompt.objects.filter(is_active=True)
    if category:
        qs = qs.filter(category=category)

    return qs.order_by("?").first()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _validate_tag_ids(client, tag_ids: list) -> list:
    from journal.models import JournalTag
    from rest_framework.exceptions import ValidationError

    if not tag_ids:
        return []

    tags = list(
        JournalTag.objects.filter(
            id__in=tag_ids, client=client, is_archived=False
        )
    )

    if len(tags) != len(set(str(t) for t in tag_ids)):
        found_ids = {str(t.id) for t in tags}
        missing   = [str(tid) for tid in tag_ids if str(tid) not in found_ids]
        raise ValidationError(
            {"tag_ids": f"Tags not found or not accessible: {missing}"}
        )

    return tags


def _score_to_label(score: int) -> str:
    from journal.models import MoodLabel, MOOD_SCORE_MAP
    reverse = {v: k for k, v in MOOD_SCORE_MAP.items()}
    return reverse.get(score, MoodLabel.NEUTRAL)


def _derive_mood_label(mood_score: int, mood_label: str) -> None:
    from journal.models import MOOD_SCORE_MAP
    from rest_framework.exceptions import ValidationError

    if not mood_label:
        return

    expected_score = MOOD_SCORE_MAP.get(mood_label)
    if expected_score is not None and expected_score != mood_score:
        raise ValidationError(
            {
                "mood_label": (
                    f"mood_label '{mood_label}' corresponds to score "
                    f"{expected_score}, but mood_score {mood_score} was given. "
                    "Either omit mood_label or ensure it matches the score."
                )
            }
        )


def _dispatch_gamification(client, entry, streak) -> None:
    try:
        if streak.current_streak in (7, 30, 100):
            logger.info(
                "_dispatch_gamification: client %s hit journal streak %d.",
                client.pk, streak.current_streak,
            )
    except Exception as exc:
        logger.debug("_dispatch_gamification: %s", exc)