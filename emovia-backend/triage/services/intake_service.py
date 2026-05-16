"""
triage/services/intake_service.py

Processes intake assessments and feeds into initial triage.
"""
from __future__ import annotations

import logging
from triage.models import IntakeAssessment, TriageAssessment, TriggerSource
from triage.services.assessment_engine import AssessmentEngine

logger = logging.getLogger(__name__)

class IntakeService:

    @staticmethod
    def process_intake(user, data, conducted_by=None):
        """
        Create an IntakeAssessment and then trigger a triage assessment.
        """
        intake = IntakeAssessment.objects.create(
            user=user,
            conducted_by=conducted_by,
            feeling_anxious=data.get("feeling_anxious", False),
            feeling_depressed=data.get("feeling_depressed", False),
            feeling_stressed=data.get("feeling_stressed", False),
            feeling_lonely=data.get("feeling_lonely", False),
            feeling_hopeless=data.get("feeling_hopeless", False),
            feeling_angry=data.get("feeling_angry", False),
            thoughts_self_harm=data.get("thoughts_self_harm", False),
            thoughts_suicide=data.get("thoughts_suicide", False),
            has_plan=data.get("has_plan", False),
            has_means=data.get("has_means", False),
            wants_peer_support=data.get("wants_peer_support", False),
            wants_professional_support=data.get("wants_professional_support", False),
            wants_crisis_resources=data.get("wants_crisis_resources", False),
            has_support_network=data.get("has_support_network", False),
            has_safety_plan=data.get("has_safety_plan", False),
            notes=data.get("notes", ""),
        )

        # Build a text summary for keyword analysis
        summary = IntakeService._build_summary(intake)

        # Trigger triage assessment
        assessment = AssessmentEngine.create_assessment(
            user=user,
            trigger_source=TriggerSource.SELF_CHECK,
            triggered_by=conducted_by,
            text_snippet=summary,
        )
        return intake, assessment

    @staticmethod
    def _build_summary(intake):
        parts = []
        if intake.thoughts_suicide:
            parts.append("I have thoughts of suicide.")
        if intake.thoughts_self_harm:
            parts.append("I want to self‑harm.")
        if intake.has_plan:
            parts.append("I have a plan.")
        if intake.has_means:
            parts.append("I have the means.")
        if intake.feeling_hopeless:
            parts.append("I feel hopeless.")
        return " ".join(parts)