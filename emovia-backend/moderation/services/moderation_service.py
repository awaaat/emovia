"""
moderation/services/moderation_service.py

Core service layer for moderation – handles reports, flags, bans, appeals, and content blocking.

Architecture:
    - All moderation writes go through this service.
    - Views call services; services never call views directly.
    - Idempotent operations (duplicate report detection, flag resolution).
    - Integrates with AI services for automated flagging.
    - Triggers notifications and audit logs.

Entry points:
    - submit_report(user, data) -> ContentReport
    - create_flag(flag_data) -> ModerationFlag
    - resolve_report(report_id, moderator, action, note) -> None
    - resolve_flag(flag_id, moderator) -> None
    - issue_warning(user, issued_by, reason, duration_days) -> UserModerationHistory
    - issue_ban(user, issued_by, reason, duration_days) -> UserModerationHistory
    - issue_mute(user, issued_by, reason, duration_days) -> UserModerationHistory
    - process_appeal(history_id, user, reason) -> None
    - resolve_appeal(history_id, moderator, approved, note) -> None
    - block_content(raw_content, content_type, reason, expires_days, added_by) -> BlockedContentHash
    - check_content_blocked(content, content_type) -> bool
    - get_user_active_restrictions(user) -> dict
    - get_moderation_summary() -> dict
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta
from typing import Optional, Dict, Any, List, Tuple
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound

from moderation.models import (
    ContentReport,
    ModerationFlag,
    UserModerationHistory,
    BlockedContentHash,
    ModerationActionLog,
    ModerationRule,
    ReportStatus,
    FlagSeverity,
    ModerationActionType,
    ReportCategory,
)

from users.models import User  # assuming User model exists

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DUPLICATE_REPORT_WINDOW_HOURS = getattr(settings, "MODERATION_DUPLICATE_REPORT_WINDOW_HOURS", 24)
AUTO_HIDE_SEVERITY_THRESHOLD = getattr(settings, "MODERATION_AUTO_HIDE_SEVERITY", "high")
BAN_SALT = getattr(settings, "MODERATION_BAN_SALT", "changeme_in_production")
DEFAULT_BAN_DURATION_DAYS = getattr(settings, "MODERATION_DEFAULT_BAN_DAYS", 7)
DEFAULT_MUTE_DURATION_DAYS = getattr(settings, "MODERATION_DEFAULT_MUTE_DAYS", 3)


# ---------------------------------------------------------------------------
# Helper: generate duplicate hash for reports
# ---------------------------------------------------------------------------
def _generate_report_duplicate_hash(reporter_id: Optional[UUID], reported_user_id: Optional[UUID],
                                     snippet: str) -> str:
    """Generate SHA256 hash to detect duplicate reports within the time window."""
    # Normalise snippet (strip, lowercase)
    normalized = (snippet or "").strip().lower()
    # Include reporter (if any) and reported user
    data = f"{reporter_id}:{reported_user_id}:{normalized}"
    return hashlib.sha256(data.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Content Report submission
# ---------------------------------------------------------------------------
@transaction.atomic
def submit_report(reporter: User, data: Dict[str, Any]) -> ContentReport:
    """
    Submit a new content report. Idempotent – returns existing if duplicate within 24h.
    """
    reported_user_id = data.get("reported_user_id")
    reported_message_id = data.get("reported_message_id")
    reported_session_id = data.get("reported_session_id")
    category = data["category"]
    description = data.get("description", "")
    snippet = data.get("snippet", "")

    # Generate duplicate hash
    dup_hash = _generate_report_duplicate_hash(
        reporter.id if reporter else None,
        reported_user_id,
        snippet
    )

    # Check for duplicate within window
    cutoff = timezone.now() - timedelta(hours=DUPLICATE_REPORT_WINDOW_HOURS)
    existing = ContentReport.objects.filter(
        reporter=reporter,
        duplicate_hash=dup_hash,
        created_at__gte=cutoff,
        status__in=[ReportStatus.PENDING, ReportStatus.IN_REVIEW],
    ).first()

    if existing:
        logger.info(f"Duplicate report detected for reporter {reporter.id}, returning existing {existing.id}")
        return existing

    # Resolve reported user object if UUID provided
    reported_user = None
    if reported_user_id:
        try:
            reported_user = User.objects.get(id=reported_user_id)
        except User.DoesNotExist:
            raise ValidationError({"reported_user_id": "User not found."})

    report = ContentReport.objects.create(
        reporter=reporter,
        reported_user=reported_user,
        reported_message_id=reported_message_id,
        reported_session_id=reported_session_id,
        category=category,
        description=description,
        snippet=snippet,
        duplicate_hash=dup_hash,
    )

    # Log action
    ModerationActionLog.objects.create(
        actor=reporter,
        actor_type="user",
        action=ModerationActionType.ESCALATE,
        target_user=reported_user,
        source=f"report/{report.id}",
        details={"category": category},
    )

    logger.info(f"Report {report.id} submitted by {reporter.id} against {reported_user_id}")
    return report


# ---------------------------------------------------------------------------
# Automated flag creation (called by AI or keyword service)
# ---------------------------------------------------------------------------
@transaction.atomic
def create_flag(
    user: User,
    source: str,
    severity: str,
    message_id: Optional[UUID] = None,
    session_id: Optional[UUID] = None,
    rule_name: str = "",
    confidence: Optional[float] = None,
    matched_terms: Optional[List[str]] = None,
    metadata: Optional[Dict] = None,
) -> ModerationFlag:
    """
    Create an automated moderation flag. May auto-hide content if severity >= threshold.
    """
    if not message_id and not session_id:
        raise ValidationError("Either message_id or session_id must be provided.")

    flag = ModerationFlag.objects.create(
        source=source,
        severity=severity,
        user=user,
        message_id=message_id,
        session_id=session_id,
        rule_name=rule_name,
        confidence=confidence,
        matched_terms=matched_terms or [],
        metadata=metadata or {},
        auto_hidden=False,
    )

    # Auto-hide if severity meets threshold
    if severity in ["high", "critical"]:
        flag.auto_hidden = True
        flag.save(update_fields=["auto_hidden"])
        # In real implementation, call a service to hide the message in the chat system.
        # For now, just log.
        logger.warning(f"Flag {flag.id}: auto-hidden message {message_id} due to severity {severity}")

    # Auto-notify moderators for critical flags
    if severity == "critical":
        flag.auto_notified_moderator = True
        flag.save(update_fields=["auto_notified_moderator"])
        # Trigger notification (e.g., via signals or external service)
        logger.critical(f"Flag {flag.id}: critical severity, admin notified")

    # Log action (system generated)
    ModerationActionLog.objects.create(
        actor=None,
        actor_type="system",
        action=ModerationActionType.ESCALATE if severity in ["high", "critical"] else ModerationActionType.WARN,
        target_user=user,
        source=f"flag/{flag.id}",
        details={
            "source": source,
            "severity": severity,
            "rule_name": rule_name,
            "matched_terms": matched_terms,
        },
    )

    logger.info(f"Flag {flag.id} created for user {user.id} (severity={severity})")
    return flag


# ---------------------------------------------------------------------------
# Resolve report (admin action)
# ---------------------------------------------------------------------------
@transaction.atomic
def resolve_report(
    report_id: UUID,
    moderator: User,
    action: str,  # "dismiss", "warn", "ban", "mute", "escalate"
    note: str = "",
) -> ContentReport:
    """
    Resolve a user-submitted report. May trigger user moderation actions.
    """
    try:
        report = ContentReport.objects.select_for_update().get(id=report_id)
    except ContentReport.DoesNotExist:
        raise NotFound(f"Report {report_id} not found.")

    if report.status not in [ReportStatus.PENDING, ReportStatus.IN_REVIEW]:
        raise ValidationError(f"Report already {report.status}.")

    report.status = ReportStatus.RESOLVED if action != "escalate" else ReportStatus.ESCALATED
    report.reviewed_by = moderator
    report.reviewed_at = timezone.now()
    report.resolution_note = note
    report.save()

    # If action requires user moderation
    target_user = report.reported_user
    if target_user:
        if action == "warn":
            issue_warning(
                user=target_user,
                issued_by=moderator,
                reason_code="harassment",
                reason_text=note or f"Following report {report.id}",
                related_report=report,
            )
        elif action == "ban":
            issue_ban(
                user=target_user,
                issued_by=moderator,
                reason_code="harassment",
                reason_text=note or f"Following report {report.id}",
                duration_days=DEFAULT_BAN_DURATION_DAYS,
                related_report=report,
            )
        elif action == "mute":
            issue_mute(
                user=target_user,
                issued_by=moderator,
                reason_code="harassment",
                reason_text=note or f"Following report {report.id}",
                duration_days=DEFAULT_MUTE_DURATION_DAYS,
                related_report=report,
            )

    # Log admin action
    ModerationActionLog.objects.create(
        actor=moderator,
        actor_type="admin",
        action=ModerationActionType.__members__.get(action.upper(), ModerationActionType.DISMISS),
        target_user=target_user,
        source=f"report/{report.id}",
        details={"action": action, "note": note},
    )

    logger.info(f"Report {report.id} resolved by {moderator.id} with action {action}")
    return report


# ---------------------------------------------------------------------------
# Resolve flag (admin action)
# ---------------------------------------------------------------------------
@transaction.atomic
def resolve_flag(flag_id: UUID, moderator: User) -> ModerationFlag:
    """Mark a moderation flag as resolved."""
    try:
        flag = ModerationFlag.objects.select_for_update().get(id=flag_id)
    except ModerationFlag.DoesNotExist:
        raise NotFound(f"Flag {flag_id} not found.")

    if flag.resolved:
        raise ValidationError("Flag already resolved.")

    flag.resolved = True
    flag.resolved_by = moderator
    flag.resolved_at = timezone.now()
    flag.save()

    ModerationActionLog.objects.create(
        actor=moderator,
        actor_type="admin",
        action=ModerationActionType.DISMISS,
        target_user=flag.user,
        source=f"flag/{flag.id}",
        details={"auto_hidden": flag.auto_hidden},
    )

    return flag


# ---------------------------------------------------------------------------
# User moderation actions (warn, ban, mute)
# ---------------------------------------------------------------------------
@transaction.atomic
def issue_warning(
    user: User,
    issued_by: User,
    reason_code: str,
    reason_text: str,
    duration_days: Optional[int] = None,
    related_report: Optional[ContentReport] = None,
    related_flag: Optional[ModerationFlag] = None,
) -> UserModerationHistory:
    """Issue a warning (does not expire, just record)."""
    history = UserModerationHistory.objects.create(
        user=user,
        action_type=ModerationActionType.WARN,
        reason_code=reason_code,
        reason_text=reason_text,
        duration_days=duration_days,  # warnings may have no expiry
        issued_by=issued_by,
        related_report=related_report,
        related_flag=related_flag,
    )
    ModerationActionLog.objects.create(
        actor=issued_by,
        actor_type="admin",
        action=ModerationActionType.WARN,
        target_user=user,
        source=f"manual/{history.id}",
        details={"reason_code": reason_code, "reason_text": reason_text},
    )
    logger.warning(f"Warning issued to user {user.id} by {issued_by.id}")
    return history


@transaction.atomic
def issue_ban(
    user: User,
    issued_by: User,
    reason_code: str,
    reason_text: str,
    duration_days: int = DEFAULT_BAN_DURATION_DAYS,
    related_report: Optional[ContentReport] = None,
    related_flag: Optional[ModerationFlag] = None,
) -> UserModerationHistory:
    """Ban a user (temporary)."""
    expires_at = timezone.now() + timedelta(days=duration_days)
    history = UserModerationHistory.objects.create(
        user=user,
        action_type=ModerationActionType.BAN,
        reason_code=reason_code,
        reason_text=reason_text,
        duration_days=duration_days,
        expires_at=expires_at,
        issued_by=issued_by,
        related_report=related_report,
        related_flag=related_flag,
    )
    # In production: revoke session tokens, prevent login, notify user
    ModerationActionLog.objects.create(
        actor=issued_by,
        actor_type="admin",
        action=ModerationActionType.BAN,
        target_user=user,
        source=f"manual/{history.id}",
        details={"duration_days": duration_days, "expires_at": expires_at.isoformat()},
    )
    logger.warning(f"User {user.id} banned for {duration_days} days by {issued_by.id}")
    return history


@transaction.atomic
def issue_mute(
    user: User,
    issued_by: User,
    reason_code: str,
    reason_text: str,
    duration_days: int = DEFAULT_MUTE_DURATION_DAYS,
    related_report: Optional[ContentReport] = None,
    related_flag: Optional[ModerationFlag] = None,
) -> UserModerationHistory:
    """Mute a user (cannot send messages but can read)."""
    expires_at = timezone.now() + timedelta(days=duration_days)
    history = UserModerationHistory.objects.create(
        user=user,
        action_type=ModerationActionType.MUTE,
        reason_code=reason_code,
        reason_text=reason_text,
        duration_days=duration_days,
        expires_at=expires_at,
        issued_by=issued_by,
        related_report=related_report,
        related_flag=related_flag,
    )
    ModerationActionLog.objects.create(
        actor=issued_by,
        actor_type="admin",
        action=ModerationActionType.MUTE,
        target_user=user,
        source=f"manual/{history.id}",
        details={"duration_days": duration_days, "expires_at": expires_at.isoformat()},
    )
    logger.info(f"User {user.id} muted for {duration_days} days by {issued_by.id}")
    return history


# ---------------------------------------------------------------------------
# Appeal workflow
# ---------------------------------------------------------------------------
@transaction.atomic
def process_appeal(history_id: UUID, user: User, reason: str) -> None:
    """User requests an appeal against a moderation action."""
    try:
        history = UserModerationHistory.objects.select_for_update().get(id=history_id, user=user)
    except UserModerationHistory.DoesNotExist:
        raise NotFound("Moderation record not found.")

    if history.appeal_requested:
        raise ValidationError("Appeal already requested for this action.")
    if history.action_type not in [ModerationActionType.BAN, ModerationActionType.MUTE, ModerationActionType.WARN]:
        raise ValidationError("This action cannot be appealed.")

    history.appeal_requested = True
    history.appeal_requested_at = timezone.now()
    history.appeal_reason = reason
    history.save()

    logger.info(f"Appeal requested for moderation {history.id} by user {user.id}")


@transaction.atomic
def resolve_appeal(
    history_id: UUID,
    moderator: User,
    approved: bool,
    decision_note: str = "",
) -> UserModerationHistory:
    """Admin resolves an appeal."""
    try:
        history = UserModerationHistory.objects.select_for_update().get(id=history_id)
    except UserModerationHistory.DoesNotExist:
        raise NotFound("Moderation record not found.")

    if not history.appeal_requested:
        raise ValidationError("No appeal pending for this action.")

    history.appeal_resolved = True
    history.appeal_resolved_at = timezone.now()
    history.appeal_resolved_by = moderator
    history.appeal_decision = decision_note

    if approved:
        # Overturn the action: for bans/mutes, clear expiry (set to past)
        if history.action_type in [ModerationActionType.BAN, ModerationActionType.MUTE]:
            history.expires_at = timezone.now()
        # For warnings, we keep record but note overturn in decision note.
        history.save()
        logger.info(f"Appeal approved for {history.id} – moderation action overturned.")
    else:
        history.save()
        logger.info(f"Appeal denied for {history.id} – moderation action upheld.")

    ModerationActionLog.objects.create(
        actor=moderator,
        actor_type="admin",
        action=ModerationActionType.ESCALATE if approved else ModerationActionType.WARN,
        target_user=history.user,
        source=f"appeal/{history.id}",
        details={"approved": approved, "decision_note": decision_note},
    )
    return history


# ---------------------------------------------------------------------------
# Content blocking (hash-based)
# ---------------------------------------------------------------------------
@transaction.atomic
def block_content(
    raw_content: str,
    content_type: str,
    reason: str,
    added_by: User,
    expires_days: Optional[int] = None,
) -> BlockedContentHash:
    """
    Create a blocked content hash from raw content.
    Salt is generated per entry (rotated periodically in production).
    """
    # Generate a random salt for this entry
    salt = secrets.token_hex(16)
    normalized = raw_content.strip().lower()
    hash_input = f"{salt}:{normalized}"
    hash_hex = hashlib.sha256(hash_input.encode()).hexdigest()

    expires_at = None
    if expires_days:
        expires_at = timezone.now() + timedelta(days=expires_days)

    blocked = BlockedContentHash.objects.create(
        hash_hex=hash_hex,
        salt=salt,
        content_type=content_type,
        added_by=added_by,
        expires_at=expires_at,
        reason=reason,
    )
    logger.info(f"Blocked content hash {blocked.id} created for {content_type}")
    return blocked


def check_content_blocked(content: str, content_type: str = "message") -> bool:
    """
    Check if content (normalised) matches any non‑expired blocked hash.
    Returns True if blocked.
    """
    normalized = content.strip().lower()
    # Query all non‑expired hashes for this content type
    qs = BlockedContentHash.objects.filter(
        content_type=content_type,
        expires_at__isnull=True,
    ) | BlockedContentHash.objects.filter(
        content_type=content_type,
        expires_at__gt=timezone.now(),
    )
    for blocked in qs:
        hash_input = f"{blocked.salt}:{normalized}"
        computed = hashlib.sha256(hash_input.encode()).hexdigest()
        if computed == blocked.hash_hex:
            return True
    return False


# ---------------------------------------------------------------------------
# User active restrictions query
# ---------------------------------------------------------------------------
def get_user_active_restrictions(user: User) -> Dict[str, Any]:
    """Return active bans, mutes, and warnings for a user."""
    now = timezone.now()
    active_ban = UserModerationHistory.objects.filter(
        user=user,
        action_type=ModerationActionType.BAN,
        expires_at__gt=now,
    ).first()
    active_mute = UserModerationHistory.objects.filter(
        user=user,
        action_type=ModerationActionType.MUTE,
        expires_at__gt=now,
    ).first()
    warnings = UserModerationHistory.objects.filter(
        user=user,
        action_type=ModerationActionType.WARN,
        issued_at__gt=now - timedelta(days=90),
    ).count()
    return {
        "is_banned": active_ban is not None,
        "ban_expires_at": active_ban.expires_at if active_ban else None,
        "is_muted": active_mute is not None,
        "mute_expires_at": active_mute.expires_at if active_mute else None,
        "recent_warnings_90d": warnings,
    }


# ---------------------------------------------------------------------------
# Moderation dashboard summary (admin)
# ---------------------------------------------------------------------------
def get_moderation_summary() -> Dict[str, Any]:
    """Aggregated counts for admin dashboard."""
    now = timezone.now()
    pending_reports = ContentReport.objects.filter(status=ReportStatus.PENDING).count()
    pending_flags = ModerationFlag.objects.filter(resolved=False).count()
    active_bans = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.BAN,
        expires_at__gt=now,
    ).count()
    active_mutes = UserModerationHistory.objects.filter(
        action_type=ModerationActionType.MUTE,
        expires_at__gt=now,
    ).count()
    pending_appeals = UserModerationHistory.objects.filter(
        appeal_requested=True,
        appeal_resolved=False,
    ).count()
    today = now.date()
    reports_today = ContentReport.objects.filter(created_at__date=today).count()
    flags_today = ModerationFlag.objects.filter(created_at__date=today).count()
    actions_today = ModerationActionLog.objects.filter(created_at__date=today).count()

    return {
        "pending_reports": pending_reports,
        "pending_flags": pending_flags,
        "active_bans": active_bans,
        "active_mutes": active_mutes,
        "pending_appeals": pending_appeals,
        "reports_today": reports_today,
        "flags_today": flags_today,
        "actions_today": actions_today,
    }