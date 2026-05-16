"""
triage/services/recommendation_engine.py

Generates personalised support recommendations based on triage output.
"""
from __future__ import annotations

import logging
from triage.models import Intervention, RiskLevel

logger = logging.getLogger(__name__)

class RecommendationEngine:

    @staticmethod
    def generate_recommendations(assessment):
        """
        Create Intervention records based on risk, severity, and intake.
        """
        interventions = []
        risk = assessment.effective_risk

        if risk in (RiskLevel.CRITICAL, RiskLevel.HIGH):
            interventions.append(RecommendationEngine._create_intervention(
                assessment, Intervention.InterventionType.CRISIS_LINE,
                "Immediate crisis support recommended."
            ))
            interventions.append(RecommendationEngine._create_intervention(
                assessment, Intervention.InterventionType.SAFETY_PLAN,
                "Review and update safety plan."
            ))

        if risk in (RiskLevel.MODERATE, RiskLevel.HIGH):
            # Determine if professional referral is indicated
            from triage.models import IntakeAssessment
            last_intake = IntakeAssessment.objects.filter(
                user=assessment.user
            ).order_by('-completed_at').first()
            if last_intake and last_intake.wants_professional_support:
                interventions.append(RecommendationEngine._create_intervention(
                    assessment, Intervention.InterventionType.PROFESSIONAL_REFERRAL,
                    "User expressed interest in professional support."
                ))
            else:
                interventions.append(RecommendationEngine._create_intervention(
                    assessment, Intervention.InterventionType.PEER_SESSION,
                    "Peer support session recommended."
                ))

        if risk == RiskLevel.LOW:
            interventions.append(RecommendationEngine._create_intervention(
                assessment, Intervention.InterventionType.JOURNAL_PROMPT,
                "Reflective journalling may help."
            ))

        return interventions

    @staticmethod
    def _create_intervention(assessment, intervention_type, description):
        return Intervention.objects.create(
            user=assessment.user,
            assessment=assessment,
            intervention_type=intervention_type,
            description=description,
        )