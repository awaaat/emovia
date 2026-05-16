"""
gamification/tasks.py

Celery tasks for the gamification app.

Task inventory
--------------

  Triggered by platform events (called from other apps' callsites):
    on_session_completed_task(session_id)
        Evaluates XP, badges, and milestones after a session ends.
        Retries 3× with exponential backoff.

    on_feedback_submitted_task(session_id, by_role, rating)
        Awards XP for feedback; evaluates rating-based badges.
        Retries 2×.

    on_peer_availability_changed_task(user_id, is_available)
        Drives daily availability streak for the peer.
        Retries 2×.

    on_onboarding_completed_task(user_id)
        Awards XP and onboarding badge on completion.

    on_training_completed_task(peer_user_id, module_count)
        Awards XP for training completion.

    on_email_verified_task(user_id)
        Awards XP for email verification.

  Periodic (Celery Beat):
    recompute_all_levels_task()
        Runs Sunday 04:00 UTC. Full rebuild of all UserLevel rows
        from the XPEvent ledger. Repair/reconciliation.

    check_stale_streaks_task()
        Runs daily at 02:00 UTC. Marks streaks as broken if
        last_activity_date is past the grace period.
        Prevents stale "active" streaks.

    notify_pending_badges_task()
        Runs every 15 minutes. Pushes notifications for any
        UserBadge/UserMilestone rows where notified=False.
        Handles cases where the notification dispatch failed.

Beat schedule additions (add to core/celery.py)
-----------------------------------------------
    "gamification-recompute-levels": {
        "task":     "gamification.recompute_all_levels_task",
        "schedule": crontab(hour=4, minute=0, day_of_week=0),
        "options":  {"expires": 7200},
    },
    "gamification-check-streaks": {
        "task":     "gamification.check_stale_streaks_task",
        "schedule": crontab(hour=2, minute=0),
        "options":  {"expires": 3600},
    },
    "gamification-notify-pending": {
        "task":     "gamification.notify_pending_badges_task",
        "schedule": 900,   # every 15 minutes
        "options":  {"expires": 800},
    },

Callsite integration (hooks to add in other apps)
--------------------------------------------------
  matching/views.py — after session.complete():
    from gamification.tasks import on_session_completed_task
    on_session_completed_task.delay(str(session.id))

  matching/views.py — after feedback saved:
    from gamification.tasks import on_feedback_submitted_task
    on_feedback_submitted_task.delay(str(session.id), by_role, rating)

  users/views/profile.py — after is_available_now toggled:
    from gamification.tasks import on_peer_availability_changed_task
    on_peer_availability_changed_task.delay(str(user.pk), is_available)

  users/views/auth.py — after email verified:
    from gamification.tasks import on_email_verified_task
    on_email_verified_task.delay(str(user.pk))

  users/views/profile.py — after onboarding_complete = True:
    from gamification.tasks import on_onboarding_completed_task
    on_onboarding_completed_task.delay(str(user.pk))
"""
from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Event-triggered tasks
# ---------------------------------------------------------------------------

@shared_task(
    bind                = True,
    max_retries         = 3,
    default_retry_delay = 30,
    name                = "gamification.on_session_completed_task",
    acks_late           = True,
)
def on_session_completed_task(self, session_id: str) -> None:
    """
    Evaluate XP, badges, and milestones after a MatchSession completes.

    This task runs AFTER analytics.on_session_completed_task so that
    PeerAnalytics / ClientAnalytics counters are already up to date when
    badge thresholds are evaluated.
    """
    try:
        from gamification.services import process_session_completed
        process_session_completed(session_id)
        logger.info("on_session_completed_task: done for session %s", session_id)
    except Exception as exc:
        logger.exception("on_session_completed_task: FAILED for %s: %s", session_id, exc)
        raise self.retry(exc=exc, countdown=30 * (2 ** self.request.retries))


@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 15,
    name                = "gamification.on_feedback_submitted_task",
)
def on_feedback_submitted_task(self, session_id: str, by_role: str, rating: int) -> None:
    """Award XP for submitting feedback; evaluate rating-based peer badges."""
    try:
        from gamification.services import process_feedback_submitted
        process_feedback_submitted(session_id, by_role, rating)
    except Exception as exc:
        logger.exception(
            "on_feedback_submitted_task: FAILED for session %s: %s", session_id, exc
        )
        raise self.retry(exc=exc, countdown=15 * (2 ** self.request.retries))


@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 15,
    name                = "gamification.on_peer_availability_changed_task",
)
def on_peer_availability_changed_task(self, user_id: str, is_available: bool) -> None:
    """Drive peer daily availability streak."""
    try:
        from gamification.services import process_peer_availability_changed
        process_peer_availability_changed(user_id, is_available)
    except Exception as exc:
        logger.exception(
            "on_peer_availability_changed_task: FAILED for user %s: %s", user_id, exc
        )
        raise self.retry(exc=exc, countdown=15 * (2 ** self.request.retries))


@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 10,
    name                = "gamification.on_onboarding_completed_task",
)
def on_onboarding_completed_task(self, user_id: str) -> None:
    """Award onboarding XP and badge."""
    try:
        from gamification.services import process_onboarding_completed
        process_onboarding_completed(user_id)
    except Exception as exc:
        logger.exception(
            "on_onboarding_completed_task: FAILED for user %s: %s", user_id, exc
        )
        raise self.retry(exc=exc, countdown=10 * (2 ** self.request.retries))


@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 10,
    name                = "gamification.on_training_completed_task",
)
def on_training_completed_task(self, peer_user_id: str, module_count: int) -> None:
    """Award training XP and evaluate training badges."""
    try:
        from gamification.services import process_training_completed
        process_training_completed(peer_user_id, module_count)
    except Exception as exc:
        logger.exception(
            "on_training_completed_task: FAILED for peer %s: %s", peer_user_id, exc
        )
        raise self.retry(exc=exc, countdown=10 * (2 ** self.request.retries))


@shared_task(
    bind                = True,
    max_retries         = 2,
    default_retry_delay = 10,
    name                = "gamification.on_email_verified_task",
)
def on_email_verified_task(self, user_id: str) -> None:
    """Award XP for email verification."""
    try:
        from gamification.services import process_email_verified
        process_email_verified(user_id)
    except Exception as exc:
        logger.exception(
            "on_email_verified_task: FAILED for user %s: %s", user_id, exc
        )
        raise self.retry(exc=exc, countdown=10 * (2 ** self.request.retries))


# ---------------------------------------------------------------------------
# Periodic maintenance tasks
# ---------------------------------------------------------------------------

@shared_task(name="gamification.recompute_all_levels_task")
def recompute_all_levels_task() -> None:
    """
    Full rebuild of all UserLevel rows from the XPEvent ledger.
    Runs Sunday 04:00 UTC. Repairs any drift from failed XP events.

    Processes users in chunks of 50 to avoid long-running transactions.
    """
    from django.contrib.auth import get_user_model
    from gamification.services import recompute_user_level

    User = get_user_model()
    user_pks = (
        User.objects
        .filter(is_active=True, deleted_at__isnull=True)
        .values_list("pk", flat=True)
        .iterator(chunk_size=50)
    )

    ok = fail = 0
    for pk in user_pks:
        result = recompute_user_level(str(pk))
        if result:
            ok += 1
        else:
            fail += 1

    logger.info("recompute_all_levels_task: OK=%d FAILED=%d", ok, fail)


@shared_task(name="gamification.check_stale_streaks_task")
def check_stale_streaks_task() -> None:
    """
    Break stale streaks where last_activity_date is past the grace period.
    Runs daily at 02:00 UTC.

    Without this, a streak would remain "active" indefinitely if the user
    never triggers another event (no lazy check fires).
    """
    from gamification.models import UserStreak

    today = timezone.now().date()
    active_streaks = UserStreak.objects.filter(is_active=True, last_activity_date__isnull=False)

    broken = 0
    for streak in active_streaks.iterator(chunk_size=100):
        if streak.check_and_break(as_of_date=today):
            broken += 1

    if broken:
        logger.info("check_stale_streaks_task: broke %d stale streak(s).", broken)
    else:
        logger.debug("check_stale_streaks_task: no stale streaks found.")


@shared_task(name="gamification.notify_pending_badges_task")
def notify_pending_badges_task() -> None:
    """
    Push notifications for UserBadge and UserMilestone rows where notified=False.

    This handles cases where the notification dispatch in _notify_badge_awarded()
    or _notify_milestone_reached() failed silently (e.g. channels layer down).

    Runs every 15 minutes via Celery Beat.
    Max 50 per run to stay fast.
    """
    from gamification.models import UserBadge, UserMilestone
    from gamification.services.award_service import _notify_badge_awarded, _notify_milestone_reached

    pending_badges = UserBadge.objects.filter(notified=False).select_related(
        "user", "badge"
    )[:50]

    for ub in pending_badges:
        try:
            _notify_badge_awarded(ub)
        except Exception as exc:
            logger.warning("notify_pending_badges_task: badge %s failed: %s", ub.id, exc)

    pending_milestones = UserMilestone.objects.filter(notified=False).select_related(
        "user", "milestone"
    )[:50]

    for um in pending_milestones:
        try:
            _notify_milestone_reached(um)
        except Exception as exc:
            logger.warning("notify_pending_badges_task: milestone %s failed: %s", um.id, exc)