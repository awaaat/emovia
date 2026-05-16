"""
triage/tasks.py

Celery tasks for asynchronous triage processing.

These tasks handle:
- Real‑time safety checks on messages
- Daily wellbeing profile sweeps
- Escalation rule evaluation after assessment creation
- Overdue follow‑up reminders
- Periodic cleanup of old safety checks
- Batch intake processing for bulk operations
"""
from __future__ import annotations

import logging
from celery import shared_task
from django.utils import timezone
from django.contrib.auth import get_user_model

logger = logging.getLogger(__name__)
User = get_user_model()


# ---------------------------------------------------------------------------
# 1. Async Safety Check (called from chat consumer after every message)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=5,
    rate_limit="50/s",
    queue="safety_checks",
)
def process_async_safety_check(
    self,
    room_id: str,
    message_id: str,
    user_id: str,
    text: str,
) -> None:
    """
    Run a safety check on a single message.
    If high/critical risk is detected, it automatically creates a TriageAssessment.

    Called by the ChatConsumer (rooms app) after every message.
    """
    try:
        user = User.objects.get(pk=user_id, is_active=True, deleted_at__isnull=True)
    except User.DoesNotExist:
        logger.warning("process_async_safety_check: user %s not found.", user_id)
        return

    try:
        from triage.services.safety_check_service import SafetyCheckService
        if room_id is None:
            return
        check = SafetyCheckService.check_message(
            room_id=room_id,
            message_id=message_id,
            user=user,
            text=text,
        )
        logger.info(
            "Safety check %s created for room=%s, risk=%s",
            check.id, room_id, check.risk_level,
        )
    except Exception as exc:
        logger.exception("process_async_safety_check failed: %s", exc)
        # Retry if the error is transient (e.g., DB connection)
        self.retry(exc=exc)


# ---------------------------------------------------------------------------
# 2. Daily Wellbeing Sweep (Celery Beat – runs at 2am UTC)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=120,
    queue="periodic",
)
def daily_wellbeing_check(self) -> None:
    """
    Checks all active users for reassessment needs.
    If a user's WellbeingProfile.needs_reassessment is True, a new system‑triggered
    TriageAssessment is created.

    Called by Celery Beat (settings.CELERY_BEAT_SCHEDULE).
    """
    try:
        from triage.services.wellbeing_service import WellbeingService
        from triage.services.assessment_engine import AssessmentEngine
        from triage.models import TriggerSource

        # Get all active users (clients only – peers have their own wellbeing
        # via analytics; adapt as needed)
        active_users = User.objects.filter(
            is_active=True,
            deleted_at__isnull=True,
            role='client',        # only clients need wellbeing triage
        ).exclude(
            wellbeing_profile__needs_reassessment=False,
        )

        assessments_created = 0
        for user in active_users:
            try:
                # Check if reassessment is truly needed (may have been handled already)
                needs = WellbeingService.check_reassessment_needs(user)
                if needs:
                    AssessmentEngine.create_assessment(
                        user=user,
                        trigger_source=TriggerSource.SYSTEM,
                        triggered_by=None,
                        text_snippet="automated daily wellbeing reassessment",
                    )
                    assessments_created += 1
            except Exception as inner_exc:
                logger.error(
                    "daily_wellbeing_check: failed for user %s: %s",
                    user.pk, inner_exc,
                )

        logger.info(
            "daily_wellbeing_check completed: %d assessments created for %d candidates.",
            assessments_created, active_users.count(),
        )
    except Exception as exc:
        logger.exception("daily_wellbeing_check task failed: %s", exc)
        self.retry(exc=exc)


# ---------------------------------------------------------------------------
# 3. Process Escalation Rules (after assessment is created)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    queue="escalations",
)
def process_escalation_rules(self, assessment_id: str) -> None:
    """
    After a TriageAssessment is created (automatically), evaluate all active
    EscalationRules against it and execute any that match.

    Called by a signal or directly after assessment creation.
    """
    try:
        from triage.models import TriageAssessment, EscalationRule
        from triage.services.escalation_engine import EscalationEngine

        assessment = TriageAssessment.objects.get(id=assessment_id)
        rule = EscalationEngine.find_matching_rule(assessment)
        if rule:
            EscalationEngine.execute_rule(rule, assessment)
            logger.info(
                "Escalation rule '%s' executed for assessment %s",
                rule.name, assessment_id,
            )
        else:
            logger.debug("No matching escalation rule for assessment %s", assessment_id)
    except TriageAssessment.DoesNotExist:
        logger.warning("process_escalation_rules: assessment %s not found.", assessment_id)
    except Exception as exc:
        logger.exception("process_escalation_rules failed for %s: %s", assessment_id, exc)
        self.retry(exc=exc)


# ---------------------------------------------------------------------------
# 4. Follow‑up Reminders (Celery Beat – every 15 minutes)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    queue="periodic",
)
def send_follow_up_reminders(self) -> None:
    """
    Find overdue FollowUpTask records and send reminders to assigned moderators.
    Uses the notification service to push an alert.

    Called by Celery Beat.
    """
    try:
        from triage.models import FollowUpTask
        from notifications.services.notification_service import notify
        from notifications.models import NotificationType, NotificationPriority

        overdue = FollowUpTask.objects.select_related('assigned_to', 'user').filter(
            status=FollowUpTask.FollowUpStatus.PENDING,
            due_at__lt=timezone.now() + timezone.timedelta(minutes=15),   # about to be overdue
        )

        reminders_sent = 0
        for task in overdue:
            if task.assigned_to:
                try:
                    notify(
                        recipient=task.assigned_to,
                        notification_type=NotificationType.SYSTEM_ALERT,
                        priority=NotificationPriority.HIGH,
                        title="Overdue Follow‑Up",
                        body=(
                            f"Follow‑up task for user {task.user_id} "
                            f"(Assessment {task.assessment_id}) is overdue."
                        ),
                        channel_data={
                            "task_id": str(task.id),
                            "assessment_id": str(task.assessment_id),
                        },
                    )
                    reminders_sent += 1
                except Exception as e:
                    logger.error("Failed to send reminder for task %s: %s", task.id, e)
            # If not assigned, skip – no one to notify.

        logger.info("send_follow_up_reminders: sent %d reminders.", reminders_sent)
    except Exception as exc:
        logger.exception("send_follow_up_reminders failed: %s", exc)
        self.retry(exc=exc)


# ---------------------------------------------------------------------------
# 5. Cleanup Old Safety Checks (Celery Beat – weekly)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=1,
    queue="maintenance",
)
def cleanup_old_safety_checks(self, retention_days: int = 90) -> None:
    """
    Purge SafetyCheck records older than `retention_days`.
    Safety checks are not needed for long‑term audit; we keep only for debugging.
    """
    try:
        from triage.models import SafetyCheck
        cutoff = timezone.now() - timezone.timedelta(days=retention_days)
        deleted, _ = SafetyCheck.objects.filter(created_at__lt=cutoff).delete()
        logger.info("cleanup_old_safety_checks: removed %d records.", deleted)
    except Exception as exc:
        logger.exception("cleanup_old_safety_checks failed: %s", exc)


# ---------------------------------------------------------------------------
# 6. Batch Intake Processing (useful if you bulk‑import historical data)
# ---------------------------------------------------------------------------
@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    queue="batch",
)
def process_batch_intakes(self, user_id_list: list[str], data_dict_list: list[dict]) -> None:
    """
    Process multiple intake assessments in bulk.
    Used during migration or admin‑initiated re‑evaluation of a cohort.

    Each item in `data_dict_list` corresponds to a user in `user_id_list`.
    """
    if len(user_id_list) != len(data_dict_list):
        raise ValueError("user_id_list and data_dict_list must have the same length.")

    from triage.services.intake_service import IntakeService

    results = []
    for user_id, data in zip(user_id_list, data_dict_list):
        try:
            user = User.objects.get(pk=user_id, is_active=True)
            intake, assessment = IntakeService.process_intake(
                user=user,
                data=data,
                conducted_by=None,   # system
            )
            results.append({"user_id": user_id, "intake_id": intake.id, "assessment_id": assessment.id})
        except User.DoesNotExist:
            results.append({"user_id": user_id, "error": "User not found"})
        except Exception as exc:
            logger.exception("Batch intake failed for user %s: %s", user_id, exc)
            results.append({"user_id": user_id, "error": str(exc)})

    logger.info("process_batch_intakes completed: %d successes.", len(results))
    return results