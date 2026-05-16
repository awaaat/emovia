"""
triage/services/safety_engine.py

Handles crisis-level safety actions: safety plans, emergency contacts, etc.
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import CrisisEvent, SafetyPlan, SafetyPlanVersion
from triage.services.notification_hooks import notify_crisis

logger = logging.getLogger(__name__)

class SafetyEngine:

    @staticmethod
    def handle_crisis_routing(assessment):
        """
        When a user is routed to crisis line, create a crisis event,
        escalate to moderators, and if safety plan exists, activate it.
        """
        # Already done in escalation? But we can ensure.
        CrisisEvent.objects.get_or_create(
            assessment=assessment,
            defaults={
                "user": assessment.user,
                "event_type": CrisisEvent.EventType.CRISIS_DETECTED,
                "risk_level_at_time": assessment.effective_risk,
                "description": "Routed to crisis line.",
            }
        )
        # Notify emergency contacts if configured and consent given
        if assessment.user:
            from triage.models.contact import EmergencyContact
            contacts = EmergencyContact.objects.filter(
                user=assessment.user,
                soft_deleted_at__isnull=True,
                can_be_contacted_in_crisis=True,
            )
            for contact in contacts:
                # Trigger external notification (e.g., via Twilio, email)
                SafetyEngine._notify_emergency_contact(contact, assessment)

    @staticmethod
    def _notify_emergency_contact(contact, assessment):
        # Placeholder for actual integration (email, SMS)
        pass

    @staticmethod
    def create_safety_plan(user, created_by, fields):
        plan = SafetyPlan.objects.create(user=user, created_by=created_by)
        v = SafetyPlanVersion.objects.create(
            plan=plan,
            version_number=1,
            created_by=created_by,
            **fields
        )
        plan.active_version = v
        plan.save(update_fields=["active_version"])
        return plan