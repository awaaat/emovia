"""
triage/services/wellbeing_service.py

Maintains the WellbeingProfile for each user.
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import WellbeingProfile, RiskLevel

logger = logging.getLogger(__name__)

class WellbeingService:

    @staticmethod
    def get_or_create_profile(user):
        profile, _ = WellbeingProfile.objects.get_or_create(user=user)
        return profile

    @staticmethod
    def update_from_assessment(assessment):
        user = assessment.user
        if not user:
            return
        profile = WellbeingService.get_or_create_profile(user)
        profile.last_assessment_at = timezone.now()
        profile.risk_level = assessment.effective_risk
        profile.current_mood_score = assessment.mood_score or profile.current_mood_score
        profile.energy_level = assessment.energy_level or profile.energy_level

        # Update trend based on last few mood scores (simplistic)
        # (In production you'd query recent journal mood logs)
        profile.save(update_fields=[
            "last_assessment_at", "risk_level",
            "current_mood_score", "energy_level", "updated_at",
        ])

        # Update crisis counts
        from triage.models import CrisisEvent
        recent_7d = CrisisEvent.objects.filter(
            user=user,
            occurred_at__gte=timezone.now() - timezone.timedelta(days=7)
        ).count()
        recent_30d = CrisisEvent.objects.filter(
            user=user,
            occurred_at__gte=timezone.now() - timezone.timedelta(days=30)
        ).count()
        profile.crisis_count_7d = recent_7d
        profile.crisis_count_30d = recent_30d
        profile.save(update_fields=["crisis_count_7d", "crisis_count_30d", "updated_at"])

    @staticmethod
    def update_from_intervention(intervention):
        """Update wellbeing profile after an intervention is completed."""
        if not intervention.is_completed:
            return
        
        profile = WellbeingService.get_or_create_profile(intervention.user)
        
        # Update based on intervention type
        if intervention.intervention_type == 'wellbeing_check':
            profile.last_assessment_at = timezone.now()
        elif intervention.intervention_type == 'journal_prompt':
            profile.last_journal_entry_at = timezone.now()
        elif intervention.intervention_type == 'peer_session':
            profile.last_session_at = timezone.now()
        
        profile.save(update_fields=[
            'last_assessment_at', 'last_journal_entry_at', 'last_session_at', 'updated_at'
        ])

    @staticmethod
    def check_reassessment_needs(user):
        profile = WellbeingService.get_or_create_profile(user)
        # If risk high/critical or no assessment in 24h, mark for reassessment
        needs = (
            profile.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL) or
            (profile.last_assessment_at and
             timezone.now() - profile.last_assessment_at > timezone.timedelta(hours=24))
        )
        if needs != profile.needs_reassessment:
            profile.needs_reassessment = needs
            profile.save(update_fields=["needs_reassessment", "updated_at"])
        return needs