"""
moderation/tasks.py

Celery tasks for automated moderation workflows.

Tasks:
    - expire_restrictions: runs daily to lift expired bans/mutes and log expiry.
    - notify_moderators_critical_flag: sends immediate notification for critical flags.
    - auto_resolve_stale_flags: resolves flags that have been open for too long.
    - send_daily_moderation_summary: sends a daily summary email to admins.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import List, Optional

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone

from moderation.models import (
    UserModerationHistory,
    ModerationFlag,
    ModerationActionLog,
    ModerationActionType,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
EXPIRY_CHECK_INTERVAL_HOURS = getattr(settings, "MODERATION_EXPIRY_CHECK_INTERVAL_HOURS", 24)
STALE_FLAG_DAYS = getattr(settings, "MODERATION_STALE_FLAG_DAYS", 7)
CRITICAL_FLAG_EMAIL_RECIPIENTS = getattr(settings, "MODERATION_CRITICAL_FLAG_EMAILS", [])
DAILY_SUMMARY_EMAIL_RECIPIENTS = getattr(settings, "MODERATION_DAILY_SUMMARY_EMAILS", [])
DEFAULT_FROM_EMAIL = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@emovia.io")


# ---------------------------------------------------------------------------
# Task: Expire bans and mutes
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.expire_restrictions")
def expire_restrictions() -> dict:
    """
    Automatically lift expired bans and mutes.
    Runs daily via Celery Beat.
    """
    now = timezone.now()
    expired_bans = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.BAN,
        expires_at__isnull=False,
        expires_at__lte=now,
    )
    expired_mutes = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.MUTE,
        expires_at__isnull=False,
        expires_at__lte=now,
    )

    ban_count = expired_bans.count()
    mute_count = expired_mutes.count()

    # Set expiry to now (already expired, but we may want to log the auto‑lift)
    expired_bans.update(expires_at=now)
    expired_mutes.update(expires_at=now)

    # Log each auto‑lift (optional, but useful for audit)
    for history in expired_bans:
        ModerationActionLog.objects.create(
            actor=None,
            actor_type="system",
            action=ModerationActionType.BAN,
            target_user=history.user,
            source=f"task/expire_restrictions",
            details={"previous_expiry": history.expires_at.isoformat() if history.expires_at else None},
        )
    for history in expired_mutes:
        ModerationActionLog.objects.create(
            actor=None,
            actor_type="system",
            action=ModerationActionType.MUTE,
            target_user=history.user,
            source=f"task/expire_restrictions",
            details={"previous_expiry": history.expires_at.isoformat() if history.expires_at else None},
        )

    logger.info(f"Expired {ban_count} bans and {mute_count} mutes.")
    return {"bans_expired": ban_count, "mutes_expired": mute_count}


# ---------------------------------------------------------------------------
# Task: Auto‑resolve stale flags
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.auto_resolve_stale_flags")
def auto_resolve_stale_flags() -> dict:
    """
    Automatically resolve moderation flags that have been open for too long.
    Flags older than MODERATION_STALE_FLAG_DAYS and unresolved are auto‑dismissed.
    """
    cutoff = timezone.now() - timedelta(days=STALE_FLAG_DAYS)
    stale_flags = ModerationFlag.objects.filter(
        resolved=False,
        created_at__lte=cutoff,
    )
    count = stale_flags.count()
    if count == 0:
        return {"resolved": 0}

    stale_flags.update(
        resolved=True,
        resolved_at=timezone.now(),
        resolved_by=None,  # system
    )
    # Log each auto‑resolution (efficient to do in bulk, but we can aggregate)
    ModerationActionLog.objects.bulk_create([
        ModerationActionLog(
            actor=None,
            actor_type="system",
            action=ModerationActionType.DISMISS,
            target_user=flag.user,
            source=f"flag/{flag.id}",
            details={"reason": "auto_resolved_stale", "days_old": STALE_FLAG_DAYS},
        ) for flag in stale_flags
    ])
    logger.info(f"Auto‑resolved {count} stale flags.")
    return {"resolved": count}


# ---------------------------------------------------------------------------
# Task: Notify moderators of critical flags
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.notify_moderators_critical_flag")
def notify_moderators_critical_flag(flag_id: str) -> None:
    """
    Send immediate email notification for a critical severity flag.
    Called when a critical flag is created.
    """
    if not CRITICAL_FLAG_EMAIL_RECIPIENTS:
        logger.warning("No MODERATION_CRITICAL_FLAG_EMAILS configured – skipping notification.")
        return

    try:
        flag = ModerationFlag.objects.select_related("user").get(id=flag_id)
    except ModerationFlag.DoesNotExist:
        logger.error(f"Flag {flag_id} not found for critical notification.")
        return

    subject = f"[CRITICAL FLAG] {flag.source.upper()} – {flag.severity.upper()}"
    context = {
        "flag_id": str(flag.id),
        "user_email": flag.user.email if flag.user else "Unknown",
        "user_id": str(flag.user.id) if flag.user else None,
        "source": flag.source,
        "severity": flag.severity,
        "rule_name": flag.rule_name,
        "confidence": flag.confidence,
        "matched_terms": flag.matched_terms,
        "message_id": flag.message_id,
        "session_id": flag.session_id,
        "created_at": flag.created_at.isoformat(),
        "admin_url": f"{getattr(settings, 'SITE_URL', 'https://emovia.io')}/admin/moderation/moderationflag/{flag.id}/change/",
    }
    text_body = render_to_string("moderation/email/critical_flag.txt", context)
    html_body = render_to_string("moderation/email/critical_flag.html", context)

    send_mail(
        subject=subject,
        message=text_body,
        from_email=DEFAULT_FROM_EMAIL,
        recipient_list=CRITICAL_FLAG_EMAIL_RECIPIENTS,
        html_message=html_body,
        fail_silently=False,
    )
    logger.info(f"Critical flag notification sent for flag {flag_id} to {len(CRITICAL_FLAG_EMAIL_RECIPIENTS)} recipients.")


# ---------------------------------------------------------------------------
# Task: Send daily moderation summary
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.send_daily_moderation_summary")
def send_daily_moderation_summary() -> dict:
    """
    Send a daily summary email to admins with key moderation stats.
    """
    if not DAILY_SUMMARY_EMAIL_RECIPIENTS:
        logger.warning("No MODERATION_DAILY_SUMMARY_EMAILS configured – skipping.")
        return {"sent": False}

    today = timezone.now().date()
    yesterday = today - timedelta(days=1)

    # Counts for the past 24 hours
    new_reports = ContentReport.objects.filter(created_at__date=today).count()
    new_flags = ModerationFlag.objects.filter(created_at__date=today).count()
    actions_taken = ModerationActionLog.objects.filter(created_at__date=today).count()
    active_bans = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.BAN,
        expires_at__gt=timezone.now(),
    ).count()
    active_mutes = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.MUTE,
        expires_at__gt=timezone.now(),
    ).count()
    pending_reports = ContentReport.objects.filter(status="pending").count()
    unresolved_flags = ModerationFlag.objects.filter(resolved=False).count()

    context = {
        "date": today.isoformat(),
        "new_reports": new_reports,
        "new_flags": new_flags,
        "actions_taken": actions_taken,
        "active_bans": active_bans,
        "active_mutes": active_mutes,
        "pending_reports": pending_reports,
        "unresolved_flags": unresolved_flags,
        "admin_url": f"{getattr(settings, 'SITE_URL', 'https://emovia.io')}/admin/moderation/",
    }
    subject = f"Moderation Daily Summary – {today}"
    text_body = render_to_string("moderation/email/daily_summary.txt", context)
    html_body = render_to_string("moderation/email/daily_summary.html", context)

    send_mail(
        subject=subject,
        message=text_body,
        from_email=DEFAULT_FROM_EMAIL,
        recipient_list=DAILY_SUMMARY_EMAIL_RECIPIENTS,
        html_message=html_body,
        fail_silently=False,
    )
    logger.info(f"Daily moderation summary sent to {len(DAILY_SUMMARY_EMAIL_RECIPIENTS)} recipients.")
    return {"sent": True}


# ---------------------------------------------------------------------------
# Task: Clean up old action logs (optional)
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.cleanup_old_logs")
def cleanup_old_logs(retention_days: int = 180) -> dict:
    """
    Delete ModerationActionLog entries older than retention_days.
    Optional: keep audit logs for compliance, but may be large.
    """
    cutoff = timezone.now() - timedelta(days=retention_days)
    deleted, _ = ModerationActionLog.objects.filter(created_at__lt=cutoff).delete()
    logger.info(f"Deleted {deleted} old moderation action logs (older than {retention_days} days).")
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Task: Recalculate user restriction statuses (if needed)
# ---------------------------------------------------------------------------
@shared_task(name="moderation.tasks.recompute_active_restrictions")
def recompute_active_restrictions(user_id: str) -> None:
    """
    Recompute active restrictions for a single user (e.g., after appeal or expiry).
    This can be called after an admin action to refresh cached state.
    """
    from moderation.services.moderation_service import get_user_active_restrictions
    from users.models import User

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"User {user_id} not found for restriction recompute.")
        return

    # This caches the result, logs, or triggers webhooks if needed.
    restrictions = get_user_active_restrictions(user)
    logger.info(f"Recomputed restrictions for user {user_id}: {restrictions}")