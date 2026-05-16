"""
triage/services/assessment_engine.py

Core assessment engine: combines keyword analysis, mood scores,
and historical context to produce a risk level and severity.
"""
from __future__ import annotations

import logging
from typing import Tuple, List, Optional
from django.utils import timezone
from triage.models import (
    RiskLevel, SeverityScale, TriageAssessment, CrisisEvent,
    WellbeingProfile, IntakeAssessment,
)
from triage.services.risk_keywords import analyze_text

logger = logging.getLogger(__name__)

class AssessmentEngine:
    """Stateless service for creating and processing triage assessments."""

    @staticmethod
    def create_assessment(
        *,
        user,
        trigger_source,
        triggered_by=None,
        trigger_event_id="",
        text_snippet="",
        mood_score=None,
        energy_level=None,
    ) -> TriageAssessment:
        """
        Full assessment pipeline:
        1. Keyword analysis → risk level + risk factors
        2. Combine with mood/energy if available
        3. Look at recent history (past assessments, intake)
        4. Determine severity
        5. Create TriageAssessment record
        6. Run escalation rules (handled by escalation engine)
        7. Update wellbeing profile
        """
        # 1. Keyword analysis
        risk_level, risk_score, risk_factors = analyze_text(text_snippet)

        # 2. Adjust with mood/energy
        if mood_score is not None:
            # low mood increases risk
            if mood_score <= 3:
                risk_level = max(risk_level, RiskLevel.HIGH, key=lambda x: RiskLevel.values.index(x))
            elif mood_score <= 5:
                risk_level = max(risk_level, RiskLevel.MODERATE, key=lambda x: RiskLevel.values.index(x))

        # 3. Historical context: if user has had a recent crisis, raise risk
        try:
            recent_crisis = CrisisEvent.objects.filter(
                user=user,
                occurred_at__gte=timezone.now() - timezone.timedelta(days=7),
            ).exists()
            if recent_crisis and risk_level not in (RiskLevel.HIGH, RiskLevel.CRITICAL):
                risk_level = RiskLevel.HIGH
        except Exception:
            pass

        # 4. Determine severity
        severity = AssessmentEngine._map_risk_to_severity(risk_level, mood_score)

        # 5. Create assessment
        assessment = TriageAssessment.objects.create(
            user=user,
            trigger_source=trigger_source,
            triggered_by=triggered_by,
            trigger_event_id=trigger_event_id,
            text_snippet=text_snippet[:1000],
            mood_score=mood_score,
            energy_level=energy_level,
            algorithmic_risk=risk_level,
            algorithmic_severity=severity,
            confidence_score=risk_score,
            risk_factors=risk_factors,
        )

        # 6. Update wellbeing profile (delegated)
        from triage.services.wellbeing_service import WellbeingService
        WellbeingService.update_from_assessment(assessment)

        # 7. Run routing engine (optional – can be async)
        from triage.services.routing_engine import RoutingEngine
        RoutingEngine.route_assessment(assessment)

        return assessment

    @staticmethod
    def _map_risk_to_severity(risk: str, mood_score: Optional[int]) -> str:
        if risk == RiskLevel.CRITICAL:
            return SeverityScale.EXTREME
        if risk == RiskLevel.HIGH:
            return SeverityScale.SEVERE
        if risk == RiskLevel.MODERATE:
            return SeverityScale.MODERATE
        if risk == RiskLevel.LOW:
            return SeverityScale.MILD
        return SeverityScale.MILD

    @staticmethod
    def apply_override(assessment_id, moderator, new_risk, new_severity=None, reason=""):
        assessment = TriageAssessment.objects.select_for_update().get(id=assessment_id)
        assessment.override_risk = new_risk
        assessment.override_severity = new_severity
        assessment.override_reason = reason
        assessment.overridden_by = moderator
        assessment.overridden_at = timezone.now()
        assessment.save(update_fields=[
            "override_risk", "override_severity", "override_reason",
            "overridden_by", "overridden_at", "updated_at",
        ])
        # Re-run routing with new risk level
        from triage.services.routing_engine import RoutingEngine
        RoutingEngine.route_assessment(assessment, force=True)
        return assessment