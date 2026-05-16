"""
gamification/services/award_service.py

Core award engine — the ONLY layer that writes to gamification models.

Architecture
------------
All functions are:
  - Non-blocking: called from Celery tasks, never inline in request/response.
  - Non-fatal: wrapped in try/except; award failures never break platform flows.
  - Idempotent: safe to call twice for the same event (unique_together guards).
  - Role-aware: peer XP awards != client XP awards.

Entry points (called by gamification.tasks)
-------------------------------------------
  process_session_completed(session_id)
      Called after every MatchSession transitions to COMPLETED.
      Awards XP to both peer and client.
      Evaluates session-triggered badges and milestones.

  process_peer_availability_changed(user_id, is_available)
      Called when a peer flips their is_available_now flag.
      Drives the daily availability streak.

  process_feedback_submitted(session_id, by_role, rating)
      Called when a participant submits session feedback.
      Awards XP for feedback; triggers rating-based badges.

  process_onboarding_completed(user_id)
      Called when a user completes their onboarding flow.

  process_training_completed(peer_user_id, module_count)
      Called when a peer completes a training module.

  process_email_verified(user_id)
      Called when a user verifies their email.

  recompute_user_level(user_id)
      Rebuilds UserLevel from the XPEvent ledger.
      Called by weekly maintenance task.

Internal helpers
----------------
  _grant_xp(user, event_type, delta, description, reference_id)
  _award_badge(user, badge_key, session_id, awarded_by)
  _reach_milestone(user, milestone_key, current_value)
  _evaluate_peer_session_badges(user, peer_analytics)
  _evaluate_client_session_badges(user, client_analytics)
  _evaluate_milestones(user, milestone_type, current_value)
  _notify_badge_awarded(user_badge)
  _notify_milestone_reached(user_milestone)
  _notify_level_up(user, new_level_name)
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# XP point values (single source of truth — never hard-code elsewhere)
# ---------------------------------------------------------------------------

XP_VALUES: dict[str, int] = {
    # Peer
    "session_completed":     30,
    "session_highly_rated":  20,   # additional bonus for 5★ rating
    "first_session":         100,  # one-time bonus
    "training_completed":    50,
    "availability_streak_7":  50,
    "availability_streak_30": 200,

    # Client
    "session_attended":      20,
    "feedback_given":        10,
    "first_session_client":  50,
    "weekly_streak_4":       40,   # 4-week session streak
    "weekly_streak_12":      150,  # 12-week session streak

    # Shared
    "email_verified":        25,
    "onboarding_completed":  50,
    "profile_completed":     30,
    "badge_bonus":           0,    # XP from badge is on BadgeDefinition.xp_reward
    "milestone_bonus":       0,    # XP from milestone is on MilestoneDefinition.xp_reward
}


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def process_session_completed(session_id: str) -> None:
    """
    Award XP and evaluate badges/milestones after a MatchSession completes.

    Called by: gamification.tasks.on_session_completed_task
    """
    try:
        from matching.models import MatchSession
        from analytics.models import PeerAnalytics, ClientAnalytics

        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id)
        except MatchSession.DoesNotExist:
            logger.warning("process_session_completed: session %s not found.", session_id)
            return

        client_user = session.client.user
        peer_user   = session.peer.user if session.peer else None

        # ── Peer XP ──────────────────────────────────────────────────

        if peer_user:
            peer_analytics = _get_peer_analytics(peer_user)
            total_peer_sessions = peer_analytics.total_sessions if peer_analytics else 1

            # Base XP for completing a session
            is_first = total_peer_sessions == 1
            _grant_xp(
                user        = peer_user,
                event_type  = "first_session" if is_first else "session_completed",
                delta       = XP_VALUES["first_session"] if is_first else XP_VALUES["session_completed"],
                description = f"Session completed (total: {total_peer_sessions})",
                reference_id = session_id,
            )

            # Evaluate session-based badges and milestones for peer
            if peer_analytics:
                _evaluate_peer_session_badges(peer_user, peer_analytics, session_id)
                _evaluate_milestones(
                    peer_user,
                    milestone_type="peer_session_count",
                    current_value=float(total_peer_sessions),
                )
                _evaluate_milestones(
                    peer_user,
                    milestone_type="peer_hour_count",
                    current_value=peer_analytics.total_duration_hours,
                )

        # ── Client XP ────────────────────────────────────────────────

        client_analytics = _get_client_analytics(client_user)
        total_client_sessions = client_analytics.total_sessions if client_analytics else 1

        is_client_first = total_client_sessions == 1
        _grant_xp(
            user        = client_user,
            event_type  = "first_session_client" if is_client_first else "session_attended",
            delta       = XP_VALUES["first_session_client"] if is_client_first else XP_VALUES["session_attended"],
            description = f"Session attended (total: {total_client_sessions})",
            reference_id = session_id,
        )

        if client_analytics:
            _evaluate_client_session_badges(client_user, client_analytics, session_id)
            _evaluate_milestones(
                client_user,
                milestone_type="client_session_count",
                current_value=float(total_client_sessions),
            )

            # Weekly streak check
            _evaluate_client_weekly_streak(client_user, client_analytics, session_id)

    except Exception as exc:
        logger.exception("process_session_completed: FAILED for session %s: %s", session_id, exc)


def process_peer_availability_changed(user_id: str, is_available: bool) -> None:
    """
    Record a peer availability event and update the daily streak.

    Called by: gamification.tasks.on_peer_availability_changed_task
    Only the is_available=True transition is meaningful for the streak —
    going unavailable doesn't count as activity.
    """
    if not is_available:
        return  # Unavailability events don't contribute to streaks

    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()

        try:
            user = User.objects.get(pk=user_id, is_active=True, deleted_at__isnull=True)
        except User.DoesNotExist:
            logger.warning("process_peer_availability_changed: user %s not found.", user_id)
            return

        today = timezone.now().date()
        incremented = _record_streak(user, "peer_daily_availability", today)

        if not incremented:
            return  # Already counted today

        # Check for streak milestone XP bonuses
        streak = _get_streak(user, "peer_daily_availability")
        if streak is None:
            return

        if streak.current_streak == 7:
            _grant_xp(
                user        = user,
                event_type  = "availability_streak",
                delta       = XP_VALUES["availability_streak_7"],
                description = "7-day availability streak bonus",
            )
            _award_badge(user, "peer_availability_7_days")

        elif streak.current_streak == 30:
            _grant_xp(
                user        = user,
                event_type  = "availability_streak",
                delta       = XP_VALUES["availability_streak_30"],
                description = "30-day availability streak bonus",
            )
            _award_badge(user, "peer_availability_30_days")

        _evaluate_milestones(
            user,
            milestone_type="peer_streak_days",
            current_value=float(streak.longest_streak),
        )

    except Exception as exc:
        logger.exception(
            "process_peer_availability_changed: FAILED for user %s: %s", user_id, exc
        )


def process_feedback_submitted(session_id: str, by_role: str, rating: int) -> None:
    """
    Award XP for submitting feedback.
    If the rating is 5★ and the rater is the client (rating the peer),
    the peer also receives a quality XP bonus.

    Called by: gamification.tasks.on_feedback_submitted_task
    """
    try:
        from matching.models import MatchSession

        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id)
        except MatchSession.DoesNotExist:
            return

        # XP for the person who gave feedback
        if by_role == "client":
            rater = session.client.user
        elif by_role == "peer" and session.peer:
            rater = session.peer.user
        else:
            return

        _grant_xp(
            user        = rater,
            event_type  = "feedback_given",
            delta       = XP_VALUES["feedback_given"],
            description = "Session feedback submitted",
            reference_id = session_id,
        )

        # Bonus for the PEER if client gave 5★
        if by_role == "client" and rating == 5 and session.peer:
            peer_user = session.peer.user
            _grant_xp(
                user        = peer_user,
                event_type  = "session_highly_rated",
                delta       = XP_VALUES["session_highly_rated"],
                description = "Session rated 5★ by client",
                reference_id = session_id,
            )
            _evaluate_peer_rating_badges(peer_user, session_id)

    except Exception as exc:
        logger.exception(
            "process_feedback_submitted: FAILED for session %s: %s", session_id, exc
        )


def process_onboarding_completed(user_id: str) -> None:
    """
    Award XP when a user completes onboarding.

    Called by: gamification.tasks.on_onboarding_completed_task
    """
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()

        try:
            user = User.objects.get(pk=user_id, is_active=True, deleted_at__isnull=True)
        except User.DoesNotExist:
            return

        _grant_xp(
            user        = user,
            event_type  = "onboarding_completed",
            delta       = XP_VALUES["onboarding_completed"],
            description = "Onboarding flow completed",
        )
        _award_badge(user, "onboarding_complete")

    except Exception as exc:
        logger.exception("process_onboarding_completed: FAILED for user %s: %s", user_id, exc)


def process_training_completed(peer_user_id: str, module_count: int) -> None:
    """
    Award XP when a peer completes a training module.

    Called by: gamification.tasks.on_training_completed_task
    """
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()

        try:
            user = User.objects.get(pk=peer_user_id, role="peer", is_active=True)
        except User.DoesNotExist:
            return

        _grant_xp(
            user        = user,
            event_type  = "training_completed",
            delta       = XP_VALUES["training_completed"],
            description = f"Training module {module_count} completed",
        )

        if module_count == 1:
            _award_badge(user, "peer_first_training")

    except Exception as exc:
        logger.exception(
            "process_training_completed: FAILED for peer %s: %s", peer_user_id, exc
        )


def process_email_verified(user_id: str) -> None:
    """
    Award XP when a user verifies their email.

    Called by: gamification.tasks.on_email_verified_task
    """
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()

        try:
            user = User.objects.get(pk=user_id, is_active=True)
        except User.DoesNotExist:
            return

        _grant_xp(
            user        = user,
            event_type  = "email_verified",
            delta       = XP_VALUES["email_verified"],
            description = "Email address verified",
        )

    except Exception as exc:
        logger.exception("process_email_verified: FAILED for user %s: %s", user_id, exc)


def recompute_user_level(user_id: str) -> Optional["gamification.models.UserLevel"]:
    """
    Rebuild UserLevel from the XPEvent ledger.

    Used by: weekly maintenance task (recompute_all_levels_task).
    Safe to call at any time — uses atomic replace.

    Returns the updated UserLevel or None on failure.
    """
    try:
        from django.contrib.auth import get_user_model
        from django.db.models import Sum
        from gamification.models import XPEvent, UserLevel, level_for_xp, xp_for_next_level, LEVEL_NAMES

        User = get_user_model()

        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None

        total = XPEvent.objects.filter(user=user).aggregate(
            total=Sum("xp_delta")
        )["total"] or 0

        total = max(0, total)  # Guard against negative totals
        level = level_for_xp(total)

        ul, _ = UserLevel.objects.get_or_create(user=user)
        ul.recalculate(total)

        logger.info("recompute_user_level: user %s → level %d (%d XP)", user_id, level, total)
        return ul

    except Exception as exc:
        logger.exception("recompute_user_level: FAILED for user %s: %s", user_id, exc)
        return None


# ---------------------------------------------------------------------------
# Internal badge evaluation helpers
# ---------------------------------------------------------------------------

def _evaluate_peer_session_badges(user, peer_analytics, session_id: str) -> None:
    """Evaluate and award session-count badges for a peer."""
    total = peer_analytics.total_sessions

    badge_thresholds = {
        1:    "peer_first_session",
        5:    "peer_5_sessions",
        10:   "peer_10_sessions",
        25:   "peer_25_sessions",
        50:   "peer_50_sessions",
        100:  "peer_100_sessions",
        250:  "peer_250_sessions",
        500:  "peer_500_sessions",
    }

    for threshold, badge_key in badge_thresholds.items():
        if total >= threshold:
            _award_badge(user, badge_key, session_id=session_id)

    # Hours-based badges
    hours = peer_analytics.total_duration_hours
    hour_thresholds = {
        1:    "peer_1_hour",
        10:   "peer_10_hours",
        50:   "peer_50_hours",
        100:  "peer_100_hours",
        250:  "peer_250_hours",
        500:  "peer_500_hours",
    }
    for threshold, badge_key in hour_thresholds.items():
        if hours >= threshold:
            _award_badge(user, badge_key, session_id=session_id)


def _evaluate_peer_rating_badges(user, session_id: str) -> None:
    """Evaluate rating-based badges for a peer."""
    try:
        from analytics.models import PeerAnalytics
        pa = PeerAnalytics.objects.filter(peer=user).first()
        if not pa:
            return

        # Quality badges require minimum session count to avoid noise
        if pa.total_sessions < 5:
            return

        avg = pa.average_rating
        if avg >= 4.5 and pa.total_ratings >= 10:
            _award_badge(user, "peer_high_quality", session_id=session_id)
        if avg >= 4.9 and pa.total_ratings >= 20:
            _award_badge(user, "peer_excellence", session_id=session_id)

        _evaluate_milestones(user, "peer_rating_average", float(avg))

    except Exception as exc:
        logger.debug("_evaluate_peer_rating_badges: %s", exc)


def _evaluate_client_session_badges(user, client_analytics, session_id: str) -> None:
    """Evaluate session-count badges for a client."""
    total = client_analytics.total_sessions

    badge_thresholds = {
        1:  "client_first_session",
        5:  "client_5_sessions",
        10: "client_10_sessions",
        25: "client_25_sessions",
        50: "client_50_sessions",
    }
    for threshold, badge_key in badge_thresholds.items():
        if total >= threshold:
            _award_badge(user, badge_key, session_id=session_id)


def _evaluate_client_weekly_streak(user, client_analytics, session_id: str) -> None:
    """Drive the client weekly session streak and award streak bonuses."""
    try:
        today = timezone.now().date()
        # Use Monday of the current week as the activity date for weekly streaks
        monday = today - __import__("datetime").timedelta(days=today.weekday())
        incremented = _record_streak(user, "client_weekly_session", monday)

        if not incremented:
            return

        streak = _get_streak(user, "client_weekly_session")
        if streak is None:
            return

        # XP bonuses at streak milestones
        if streak.current_streak == 4:
            _grant_xp(
                user        = user,
                event_type  = "weekly_streak",
                delta       = XP_VALUES["weekly_streak_4"],
                description = "4-week session streak",
                reference_id = session_id,
            )
            _award_badge(user, "client_4_week_streak", session_id=session_id)

        elif streak.current_streak == 12:
            _grant_xp(
                user        = user,
                event_type  = "weekly_streak",
                delta       = XP_VALUES["weekly_streak_12"],
                description = "12-week session streak",
                reference_id = session_id,
            )
            _award_badge(user, "client_12_week_streak", session_id=session_id)

        _evaluate_milestones(
            user,
            "client_week_streak",
            float(streak.longest_streak),
        )

    except Exception as exc:
        logger.debug("_evaluate_client_weekly_streak: %s", exc)


def _evaluate_milestones(user, milestone_type: str, current_value: float) -> None:
    """
    Check all active milestones of the given type against current_value.
    Awards any newly-reached milestones idempotently.
    """
    try:
        from gamification.models import MilestoneDefinition

        candidates = MilestoneDefinition.objects.filter(
            milestone_type = milestone_type,
            is_active      = True,
            threshold_value__lte = current_value,
        )

        for milestone_def in candidates:
            _reach_milestone(user, milestone_def.milestone_key, current_value)

    except Exception as exc:
        logger.debug("_evaluate_milestones (%s): %s", milestone_type, exc)


# ---------------------------------------------------------------------------
# Atomic write helpers
# ---------------------------------------------------------------------------

def _grant_xp(
    user,
    event_type: str,
    delta: int,
    description: str = "",
    reference_id=None,
) -> None:
    """
    Append an XPEvent row and update the UserLevel cache.
    Fires a level-up notification if the user crossed a level threshold.
    """
    try:
        from gamification.models import XPEvent, UserLevel
        from django.db.models import Sum

        with transaction.atomic():
            XPEvent.objects.create(
                user         = user,
                event_type   = event_type,
                xp_delta     = delta,
                description  = description,
                reference_id = reference_id,
                occurred_at  = timezone.now(),
            )

            # Recompute total from ledger (safe: runs inside atomic)
            total = XPEvent.objects.filter(user=user).aggregate(
                t=Sum("xp_delta")
            )["t"] or 0
            total = max(0, total)

            ul, _ = UserLevel.objects.select_for_update().get_or_create(user=user)
            leveled_up = ul.recalculate(total)

        if leveled_up:
            _notify_level_up(user, ul.level_name)

        logger.debug("_grant_xp: user=%s +%d XP (%s)", user.pk, delta, event_type)

    except Exception as exc:
        logger.exception("_grant_xp: FAILED for user %s: %s", user.pk, exc)


def _award_badge(
    user,
    badge_key: str,
    session_id=None,
    awarded_by=None,
) -> Optional["gamification.models.UserBadge"]:
    """
    Award a badge to a user idempotently.

    Returns the UserBadge instance if newly awarded, None if already
    awarded or if the badge_key doesn't exist.
    """
    try:
        from gamification.models import BadgeDefinition, UserBadge

        try:
            badge = BadgeDefinition.objects.get(badge_key=badge_key, is_active=True)
        except BadgeDefinition.DoesNotExist:
            logger.debug("_award_badge: badge_key '%s' not found — skipping.", badge_key)
            return None

        # Idempotency: get_or_create on (user, badge)
        ub, created = UserBadge.objects.get_or_create(
            user  = user,
            badge = badge,
            defaults = {
                "awarded_for_session": session_id,
                "awarded_by":          awarded_by,
                "awarded_at":          timezone.now(),
            },
        )

        if not created:
            return None  # Already earned

        # Award the badge's XP bonus
        if badge.xp_reward > 0:
            _grant_xp(
                user        = user,
                event_type  = "badge_awarded",
                delta       = badge.xp_reward,
                description = f"Badge earned: {badge.name}",
                reference_id = ub.id,
            )

        _notify_badge_awarded(ub)
        logger.info("_award_badge: '%s' awarded to user %s.", badge_key, user.pk)
        return ub

    except Exception as exc:
        logger.exception("_award_badge: FAILED ('%s' → user %s): %s", badge_key, user.pk, exc)
        return None


def _reach_milestone(
    user,
    milestone_key: str,
    current_value: float,
) -> Optional["gamification.models.UserMilestone"]:
    """
    Record a milestone as reached idempotently.

    Returns the UserMilestone instance if newly reached, None otherwise.
    """
    try:
        from gamification.models import MilestoneDefinition, UserMilestone

        try:
            milestone = MilestoneDefinition.objects.get(milestone_key=milestone_key, is_active=True)
        except MilestoneDefinition.DoesNotExist:
            return None

        um, created = UserMilestone.objects.get_or_create(
            user      = user,
            milestone = milestone,
            defaults  = {
                "reached_at":    timezone.now(),
                "reached_value": current_value,
            },
        )

        if not created:
            return None

        # Award milestone XP
        if milestone.xp_reward > 0:
            _grant_xp(
                user        = user,
                event_type  = "peer_milestone_bonus" if user.role == "peer" else "client_milestone_bonus",
                delta       = milestone.xp_reward,
                description = f"Milestone reached: {milestone.name}",
                reference_id = um.id,
            )

        # Award linked badge if configured
        if milestone.linked_badge:
            _award_badge(user, milestone.linked_badge.badge_key)

        _notify_milestone_reached(um)
        logger.info("_reach_milestone: '%s' reached by user %s.", milestone_key, user.pk)
        return um

    except Exception as exc:
        logger.exception("_reach_milestone: FAILED ('%s' → user %s): %s", milestone_key, user.pk, exc)
        return None


def _record_streak(user, streak_type: str, activity_date: date) -> bool:
    """
    Record an activity on the user's streak and return True if incremented.
    Uses select_for_update to prevent concurrent streak corruption.
    """
    try:
        from gamification.models import UserStreak

        with transaction.atomic():
            streak, _ = UserStreak.objects.select_for_update().get_or_create(
                user        = user,
                streak_type = streak_type,
            )
            # Check and break stale streak before recording new activity
            streak.check_and_break(as_of_date=activity_date)
            return streak.record_activity(activity_date)

    except Exception as exc:
        logger.exception("_record_streak: FAILED (user=%s type=%s): %s", user.pk, streak_type, exc)
        return False


def _get_streak(user, streak_type: str) -> Optional["gamification.models.UserStreak"]:
    try:
        from gamification.models import UserStreak
        return UserStreak.objects.get(user=user, streak_type=streak_type)
    except Exception:
        return None


def _get_peer_analytics(user) -> Optional[object]:
    try:
        from analytics.models import PeerAnalytics
        return PeerAnalytics.objects.filter(peer=user).first()
    except Exception:
        return None


def _get_client_analytics(user) -> Optional[object]:
    try:
        from analytics.models import ClientAnalytics
        return ClientAnalytics.objects.filter(client=user).first()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Notification dispatchers
# ---------------------------------------------------------------------------

def _notify_badge_awarded(user_badge) -> None:
    """Push badge-earned notification via the notifications app."""
    try:
        from notifications.services.notification_service import notify
        from notifications.models import NotificationPriority, NotificationType

        badge = user_badge.badge
        notify(
            recipient         = user_badge.user,
            notification_type = NotificationType.FEEDBACK_RECEIVED,  # closest available
            priority          = NotificationPriority.NORMAL,
            title             = f"Badge earned: {badge.name}",
            body              = badge.description,
            channel_data      = {
                "badge_key":   badge.badge_key,
                "badge_name":  badge.name,
                "badge_rarity": badge.rarity,
                "icon_emoji":  badge.icon_emoji,
                "xp_reward":   badge.xp_reward,
            },
        )

        # Mark as notified
        user_badge.notified = True
        user_badge.save(update_fields=["notified"])

    except Exception as exc:
        logger.debug("_notify_badge_awarded: failed to notify: %s", exc)


def _notify_milestone_reached(user_milestone) -> None:
    """Push milestone-reached notification via the notifications app."""
    try:
        from notifications.services.notification_service import notify
        from notifications.models import NotificationPriority, NotificationType

        milestone = user_milestone.milestone
        notify(
            recipient         = user_milestone.user,
            notification_type = NotificationType.FEEDBACK_RECEIVED,
            priority          = NotificationPriority.NORMAL,
            title             = f"Milestone: {milestone.name}",
            body              = milestone.description,
            channel_data      = {
                "milestone_key":    milestone.milestone_key,
                "milestone_name":   milestone.name,
                "reached_value":    user_milestone.reached_value,
                "xp_reward":        milestone.xp_reward,
            },
        )

        user_milestone.notified = True
        user_milestone.save(update_fields=["notified"])

    except Exception as exc:
        logger.debug("_notify_milestone_reached: failed to notify: %s", exc)


def _notify_level_up(user, new_level_name: str) -> None:
    """Push level-up notification."""
    try:
        from notifications.services.notification_service import notify
        from notifications.models import NotificationPriority, NotificationType

        notify(
            recipient         = user,
            notification_type = NotificationType.FEEDBACK_RECEIVED,
            priority          = NotificationPriority.NORMAL,
            title             = f"Level up! You're now a {new_level_name}",
            body              = (
                f"Your dedication has earned you a new title: {new_level_name}. "
                "Keep supporting and growing."
            ),
            channel_data      = {"new_level_name": new_level_name},
        )

    except Exception as exc:
        logger.debug("_notify_level_up: failed to notify: %s", exc)