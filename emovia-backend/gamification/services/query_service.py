"""
gamification/services/query_service.py

Read-only query engine for the gamification app.

All functions:
  - SELECT only, no side effects.
  - Return plain Python dicts — no ORM instances exposed to views.
  - Handle missing data gracefully (return defaults, never raise).
  - Are designed for user-facing consumption (gamification is visible to users,
    unlike analytics which is admin-only).

Design notes
------------
  - Progress percentages are calculated here, not in templates or serializers.
  - Badge lists separate "earned" from "available" (not earned, not hidden).
  - Leaderboards are intentionally absent — this platform does not rank peers
    against each other publicly.
  - All user-facing XP and level data reads from UserLevel (the cache) —
    never from raw XPEvent aggregation which would be slow.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)


def get_user_gamification_summary(user) -> dict:
    """
    Full gamification summary for a user's profile page.

    Returns:
      level, xp, badges (earned + available), streaks, recent milestones
    """
    try:
        return {
            "level":       _get_level_data(user),
            "badges":      _get_badge_data(user),
            "streaks":     _get_streak_data(user),
            "milestones":  _get_milestone_data(user),
            "recent_xp":   _get_recent_xp(user, limit=10),
        }
    except Exception as exc:
        logger.exception("get_user_gamification_summary: FAILED for user %s: %s", user.pk, exc)
        return {}


def get_user_level(user) -> dict:
    """Lightweight level + XP query for navbar/header display."""
    return _get_level_data(user)


def get_user_badges(user, include_available: bool = True) -> dict:
    """Return earned badges and optionally the available (unearned) catalogue."""
    return _get_badge_data(user, include_available=include_available)


def get_user_streaks(user) -> list[dict]:
    """Return all active and historical streaks for the user."""
    return _get_streak_data(user)


def get_leaderboard() -> dict:
    """
    Intentionally not implemented.

    Ranking peers against each other by session count or XP could create
    perverse incentives (rushing sessions, quantity over quality).
    The function exists as a documented decision, not an oversight.

    Returns an empty dict with an explanatory message.
    """
    return {
        "available":    False,
        "reason":       "Leaderboards are not available on this platform.",
        "alternatives": [
            "View your own progress under your profile.",
            "Earn badges by supporting clients consistently.",
        ],
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_level_data(user) -> dict:
    try:
        from gamification.models import UserLevel, LEVEL_THRESHOLDS, level_for_xp

        try:
            ul = UserLevel.objects.get(user=user)
            total_xp      = ul.total_xp
            current_level = ul.current_level
            level_name    = ul.level_name
            xp_to_next    = ul.xp_to_next_level
            leveled_up_at = ul.leveled_up_at
        except UserLevel.DoesNotExist:
            total_xp = current_level = 0
            level_name    = "Newcomer"
            xp_to_next    = LEVEL_THRESHOLDS[1]
            leveled_up_at = None

        # Progress within the current level (0.0 – 1.0)
        if xp_to_next is not None and current_level < len(LEVEL_THRESHOLDS):
            current_level_floor = LEVEL_THRESHOLDS[current_level]
            level_xp_range      = xp_to_next - current_level_floor
            xp_in_level         = total_xp - current_level_floor
            level_progress      = round(min(xp_in_level / max(level_xp_range, 1), 1.0), 3)
        else:
            level_progress = 1.0  # Max level

        return {
            "total_xp":      total_xp,
            "current_level": current_level,
            "level_name":    level_name,
            "xp_to_next":    xp_to_next,
            "level_progress": level_progress,
            "leveled_up_at": leveled_up_at.isoformat() if leveled_up_at else None,
        }

    except Exception as exc:
        logger.exception("_get_level_data: %s", exc)
        return {
            "total_xp": 0, "current_level": 0, "level_name": "Newcomer",
            "xp_to_next": None, "level_progress": 0.0, "leveled_up_at": None,
        }


def _get_badge_data(user, include_available: bool = True) -> dict:
    try:
        from gamification.models import BadgeDefinition, UserBadge, BadgeRole

        earned_qs = (
            UserBadge.objects
            .filter(user=user)
            .select_related("badge")
            .order_by("-awarded_at")
        )
        earned = [_serialize_user_badge(ub) for ub in earned_qs]
        earned_badge_ids = {ub["badge_key"] for ub in earned}

        result: dict = {"earned": earned, "earned_count": len(earned)}

        if include_available:
            role_filter = [BadgeRole.ANY, user.role] if user.role in (BadgeRole.PEER, BadgeRole.CLIENT) else [BadgeRole.ANY]
            available_qs = (
                BadgeDefinition.objects
                .filter(is_active=True, is_hidden=False, role__in=role_filter)
                .exclude(badge_key__in=earned_badge_ids)
                .order_by("category", "sort_order")
            )
            result["available"] = [_serialize_badge_definition(b) for b in available_qs]

        return result

    except Exception as exc:
        logger.exception("_get_badge_data: %s", exc)
        return {"earned": [], "earned_count": 0, "available": []}


def _get_streak_data(user) -> list[dict]:
    try:
        from gamification.models import UserStreak

        streaks = UserStreak.objects.filter(user=user).order_by("streak_type")
        return [_serialize_streak(s) for s in streaks]

    except Exception as exc:
        logger.exception("_get_streak_data: %s", exc)
        return []


def _get_milestone_data(user, limit: int = 10) -> dict:
    try:
        from gamification.models import UserMilestone, MilestoneDefinition, BadgeRole

        reached = (
            UserMilestone.objects
            .filter(user=user)
            .select_related("milestone")
            .order_by("-reached_at")[:limit]
        )

        role_filter = [BadgeRole.ANY, user.role] if user.role in ("peer", "client") else [BadgeRole.ANY]
        reached_keys = {um.milestone.milestone_key for um in reached}

        pending_qs = (
            MilestoneDefinition.objects
            .filter(is_active=True, role__in=role_filter)
            .exclude(milestone_key__in=reached_keys)
            .order_by("milestone_type", "threshold_value")
        )

        return {
            "reached":  [_serialize_user_milestone(um) for um in reached],
            "pending":  [_serialize_milestone_definition(m) for m in pending_qs[:20]],
        }

    except Exception as exc:
        logger.exception("_get_milestone_data: %s", exc)
        return {"reached": [], "pending": []}


def _get_recent_xp(user, limit: int = 10) -> list[dict]:
    try:
        from gamification.models import XPEvent

        events = XPEvent.objects.filter(user=user).order_by("-occurred_at")[:limit]
        return [
            {
                "event_type":  e.event_type,
                "xp_delta":    e.xp_delta,
                "description": e.description,
                "occurred_at": e.occurred_at.isoformat(),
            }
            for e in events
        ]
    except Exception as exc:
        logger.exception("_get_recent_xp: %s", exc)
        return []


# ---------------------------------------------------------------------------
# Serialisation helpers (dict, not DRF serializers — used internally)
# ---------------------------------------------------------------------------

def _serialize_user_badge(ub) -> dict:
    b = ub.badge
    return {
        "badge_key":          b.badge_key,
        "name":               b.name,
        "description":        b.description,
        "category":           b.category,
        "rarity":             b.rarity,
        "icon_url":           b.icon_url,
        "icon_emoji":         b.icon_emoji,
        "color_hex":          b.color_hex,
        "xp_reward":          b.xp_reward,
        "awarded_at":         ub.awarded_at.isoformat(),
    }


def _serialize_badge_definition(b) -> dict:
    return {
        "badge_key":   b.badge_key,
        "name":        b.name,
        "description": b.description,
        "category":    b.category,
        "rarity":      b.rarity,
        "icon_url":    b.icon_url,
        "icon_emoji":  b.icon_emoji,
        "color_hex":   b.color_hex,
        "xp_reward":   b.xp_reward,
    }


def _serialize_streak(s) -> dict:
    return {
        "streak_type":        s.streak_type,
        "current_streak":     s.current_streak,
        "longest_streak":     s.longest_streak,
        "is_active":          s.is_active,
        "last_activity_date": s.last_activity_date.isoformat() if s.last_activity_date else None,
        "streak_started_at":  s.streak_started_at.isoformat() if s.streak_started_at else None,
    }


def _serialize_user_milestone(um) -> dict:
    m = um.milestone
    return {
        "milestone_key": m.milestone_key,
        "name":          m.name,
        "description":   m.description,
        "reached_at":    um.reached_at.isoformat(),
        "reached_value": um.reached_value,
        "xp_reward":     m.xp_reward,
    }


def _serialize_milestone_definition(m) -> dict:
    return {
        "milestone_key":   m.milestone_key,
        "name":            m.name,
        "description":     m.description,
        "milestone_type":  m.milestone_type,
        "threshold_value": m.threshold_value,
        "xp_reward":       m.xp_reward,
    }