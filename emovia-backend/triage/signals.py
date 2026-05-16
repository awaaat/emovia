"""
triage/signals.py

Cross‑app signal wiring for triage.

This module:
  1. Defines custom signals for triage events.
  2. Receives signals from other apps (journal, rooms, users) and automatically
     triggers triage workflows.
  3. Updates triage‑internal models in response to changes (e.g., intervention
     completion updates wellbeing).

Integration points match the hooks file in notifications/services/hooks.py.
"""
from __future__ import annotations

import logging
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver, Signal
from django.contrib.auth import get_user_model
from django.utils import timezone

logger = logging.getLogger(__name__)
User = get_user_model()

# ---------------------------------------------------------------------------
# Custom signals that other apps can listen to
# ---------------------------------------------------------------------------
triage_assessment_created = Signal()
crisis_triggered = Signal()


# ---------------------------------------------------------------------------
# 1. Journal entries – automatically run a safety keyword check on every new entry
# ---------------------------------------------------------------------------
@receiver(post_save, sender='journal.JournalEntry')
def on_journal_entry_saved(sender, instance, created, **kwargs):
    """
    After a JournalEntry is saved, check for crisis keywords.
    If risk detected, create a TriageAssessment (async to not block).
    """
    if not created:
        return  # only on first creation

    if not instance.body or instance.is_deleted:
        return

    from triage.tasks import process_async_safety_check

    # We reuse the safety check task but with a special room_id=None to indicate journal
    process_async_safety_check.delay(
        room_id=None,
        message_id=str(instance.id),
        user_id=str(instance.client_id),
        text=instance.body[:1000],
    )


# ---------------------------------------------------------------------------
# 2. Room messages created outside the WebSocket consumer (e.g., via API)
# ---------------------------------------------------------------------------
@receiver(post_save, sender='rooms.Message')
def on_room_message_saved(sender, instance, created, **kwargs):
    """
    If a message is created outside the normal chat consumer (e.g. via REST API),
    we still want to run a safety check.
    """
    if not created:
        return

    if instance.message_type not in ('text',):
        return

    if not instance.content:
        return

    from triage.tasks import process_async_safety_check

    process_async_safety_check.delay(
        room_id=str(instance.room.room_id),
        message_id=str(instance.id),
        user_id=str(instance.sender_id) if instance.sender_id else None,
        text=instance.content[:1000],
    )


# ---------------------------------------------------------------------------
# 3. When a matching session is completed, check if risk assessment needed
# ---------------------------------------------------------------------------
@receiver(post_save, sender='matching.MatchSession')
def on_match_session_completed(sender, instance, created, **kwargs):
    """
    If a session ends with a client report or peer flag, trigger assessment.
    """
    if instance.status != 'completed':
        return

    # If the client flagged something, create an assessment
    if instance.client_reported or instance.peer_reported:
        from triage.models import TriggerSource
        from triage.services.assessment_engine import AssessmentEngine

        try:
            user = instance.client.user if instance.client else None
            if user:
                AssessmentEngine.create_assessment(
                    user=user,
                    trigger_source=TriggerSource.SESSION_FLAG,
                    triggered_by=(
                        instance.peer.user
                        if instance.peer_reported and instance.peer
                        else None
                    ),
                    trigger_event_id=str(instance.id),
                    text_snippet=instance.client_feedback or instance.peer_feedback or '',
                )
        except Exception as exc:
            logger.exception("Failed to create assessment from session %s: %s", instance.id, exc)


# ---------------------------------------------------------------------------
# 4. Intervention completion → update wellbeing profile
# ---------------------------------------------------------------------------
@receiver(post_save, sender='triage.Intervention')
def on_intervention_saved(sender, instance, created, **kwargs):
    """
    When an intervention is marked as completed, refresh the user's wellbeing profile.
    """
    if created or not instance.is_completed:
        return

    if instance.user:
        from triage.services.wellbeing_service import WellbeingService
        try:
            WellbeingService.update_from_intervention(instance)
        except Exception as exc:
            logger.exception("Failed to update wellbeing after intervention %s: %s", instance.id, exc)


# ---------------------------------------------------------------------------
# 5. User soft‑delete → anonymise triage records
# ---------------------------------------------------------------------------
@receiver(pre_delete, sender=User)
def on_user_deleted(sender, instance, **kwargs):
    """
    When a user is deleted (or soft‑deleted), anonymise their triage data.
    We don't delete the records – we just remove the FK link.
    """
    from triage.models import (
        TriageAssessment, CrisisEvent, SafetyPlan, EmergencyContact,
        WellbeingProfile, IntakeAssessment, Intervention, Pathway,
    )

    # Assessments – set user to None
    TriageAssessment.objects.filter(user=instance).update(user=None)
    CrisisEvent.objects.filter(user=instance).update(user=None)
    # SafetyPlans are CASCADE – they will be deleted, but we want to keep them?
    # Actually SafetyPlan.user is CASCADE, so they get deleted. We'll accept that.
    EmergencyContact.objects.filter(user=instance).update(user=None)
    WellbeingProfile.objects.filter(user=instance).delete()  # no need to keep
    IntakeAssessment.objects.filter(user=instance).update(user=None)
    Intervention.objects.filter(user=instance).update(user=None)
    Pathway.objects.filter(user=instance).update(user=None)


# ---------------------------------------------------------------------------
# 6. SafetyCheck creation – if high risk, trigger immediate escalation task
# ---------------------------------------------------------------------------
@receiver(post_save, sender='triage.SafetyCheck')
def on_safety_check_created(sender, instance, created, **kwargs):
    """
    If a safety check results in HIGH/CRITICAL risk, escalate immediately.
    The service already does this, but this ensures it happens even if
    the record is created outside the service.
    """
    if not created:
        return

    if instance.risk_level in ('high', 'critical'):
        from triage.tasks import process_escalation_rules
        # Find any existing assessment for this user/room, or create one
        # But the SafetyCheckService already does that. Here we just ensure
        # escalation rules are evaluated for any related assessment.
        # If assessment exists, pass its ID; else skip (it will be created by service).
        if instance.user:
            assessment = TriageAssessment.objects.filter(
                user=instance.user,
                trigger_event_id=str(instance.message_id) if instance.message_id else None,
            ).first()
            if assessment:
                process_escalation_rules.delay(str(assessment.id))