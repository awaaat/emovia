"""
triage/services/routing_engine.py

Decides where to route a user based on risk/severity, escalation rules,
and user preferences from intake.
"""
from __future__ import annotations

import logging
from django.utils import timezone
from triage.models import (
    RoutingDecision, EscalationRule, SupportRoute, RiskLevel, SeverityScale,
)
from triage.services.escalation_engine import EscalationEngine

logger = logging.getLogger(__name__)

class RoutingEngine:
    @staticmethod
    def route_assessment(assessment, force=False):
        """
        Determine the best support route for the given assessment.
        If a routing decision already exists and not forced, skip.
        """
        if not force and RoutingDecision.objects.filter(assessment=assessment).exists():
            return

        risk = assessment.effective_risk
        severity = assessment.effective_severity

        # Apply escalation rules to see if any higher-priority action is needed
        rule = EscalationEngine.find_matching_rule(assessment)
        if rule:
            route = rule.route_to
        else:
            # Default routing based on risk/severity
            if risk in (RiskLevel.CRITICAL, RiskLevel.HIGH):
                route = SupportRoute.CRISIS_LINE
            elif severity == SeverityScale.SEVERE:
                route = SupportRoute.PROFESSIONAL
            elif risk == RiskLevel.MODERATE:
                # Check intake preferences
                user = assessment.user
                if user and hasattr(user, 'intake_assessments'):
                    last_intake = user.intake_assessments.order_by('-completed_at').first()
                    if last_intake and last_intake.wants_professional_support:
                        route = SupportRoute.PROFESSIONAL
                    else:
                        route = SupportRoute.PEER
                else:
                    route = SupportRoute.PEER
            else:
                route = SupportRoute.SELF_HELP

        # Create routing decision
        decision, created = RoutingDecision.objects.update_or_create(
            assessment=assessment,
            defaults={
                "route": route,
                "reason": f"Risk: {risk}, Severity: {severity}. Rule: {rule.name if rule else 'default'}",
                "confidence": assessment.confidence_score or 0.5,
                "is_automatic": True,
            },
        )
        # If crisis line, trigger immediate safety actions
        if route == SupportRoute.CRISIS_LINE:
            from triage.services.safety_engine import SafetyEngine
            SafetyEngine.handle_crisis_routing(assessment)

        return decision