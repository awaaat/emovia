"""
triage/services/safety_check_service.py

Real‑time safety checks on messages during active sessions.
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import SafetyCheck, RiskLevel
from triage.services.risk_keywords import analyze_text

logger = logging.getLogger(__name__)

class SafetyCheckService:

    @staticmethod
    def check_message(room_id, message_id, user, text):
        """
        Analyze a single message, create a SafetyCheck record,
        and return action recommendation.
        """
        risk_level, score, factors = analyze_text(text)
        action = "none"
        if risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL):
            action = "escalate_moderator"
        elif risk_level == RiskLevel.MODERATE:
            action = "warn_peer"

        check = SafetyCheck.objects.create(
            room_id=room_id,
            message_id=message_id,
            user=user,
            text_checked=text,
            risk_level=risk_level,
            risk_score=score,
            risk_factors=factors,
            action_taken=action,
            escalated=(action == "escalate_moderator"),
        )

        if action == "escalate_moderator":
            # Create an assessment automatically
            from triage.services.assessment_engine import AssessmentEngine
            AssessmentEngine.create_assessment(
                user=user,
                trigger_source="session_flag",
                trigger_event_id=str(message_id),
                text_snippet=text,
            )

        return check